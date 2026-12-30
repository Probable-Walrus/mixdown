import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from mixdown.errors import Blocked
from mixdown.filenames import FALLBACK, WINDOWS_PATH_LIMIT, clean, fit_name, shorten, track_filename
from mixdown.models import Collection, Track

MAX_DOWNLOADS = 4
FOLDER_BYTES = 80
UNKNOWN_ERROR = "Something went wrong"
HOURLY_TRACK_LIMIT = 300  # YouTube's approximate limit, from the yt-dlp wiki
LONG_PLAYLIST_WARNING = (
    "YouTube allows about 300 videos an hour, so this list may hit that limit before it finishes."
)


@dataclass
class TrackState:
    track: Track
    status: str = "new"
    percent: int = 0
    error: str = ""
    match_url: str = ""
    doubtful: bool = False
    selected: bool = True

    @property
    def is_settled(self):
        return self.status in {"ready", "failed"} or (self.status == "new" and not self.selected)


class NotFailed(Exception):
    pass


class Removed(Exception):
    pass


class Job:
    def __init__(self, collection: Collection, root: Path, key=""):
        self.id = uuid.uuid4().hex
        self.key = key
        self.removed = False
        self.collection = collection
        self.folder = root / self.id
        self.states = {t.number: TrackState(t) for t in collection.tracks}
        self.started = False
        self.paused = False
        self.pause_reason = ""
        self.finished = threading.Event()
        self.version = 0
        self._lock = threading.Lock()

    def update(self, number, **changes):
        with self._lock:
            state = self.states[number]
            for name, value in changes.items():
                setattr(state, name, value)
            self._changed()

    def _changed(self):
        self.version += 1
        if all(state.is_settled for state in self.states.values()):
            self.finished.set()
        else:
            self.finished.clear()

    def select(self, selected, number=None):
        with self._lock:
            for state in self.states.values() if number is None else [self.states[number]]:
                state.selected = selected
                if not selected and state.status == "waiting":
                    state.status = "new"
            self._changed()

    def begin(self):
        with self._lock:
            fresh = [n for n, s in self.states.items() if s.status == "new" and s.selected]
            for number in fresh:
                self.states[number].status = "waiting"
            self.started = self.started or bool(fresh)
            self._changed()
            return fresh

    def claim(self, number):
        with self._lock:
            state = self.states[number]
            if self.paused or self.removed or state.status != "waiting":
                return False
            state.status = "active"
            state.percent = 0
            self.version += 1
            return True

    def pause(self, reason):
        with self._lock:
            self.paused = True
            self.pause_reason = reason
            self.version += 1

    def resume(self):
        with self._lock:
            self.paused = False
            self.pause_reason = ""
            self.version += 1

    def numbers_with_status(self, status, selected_only=False):
        with self._lock:
            return [n for n, s in self.states.items() if s.status == status and (s.selected or not selected_only)]

    def snapshot(self):
        with self._lock:
            return {
                "id": self.id,
                "key": self.key,
                "title": self.collection.title,
                "kind": self.collection.kind,
                "source": self.collection.source,
                "cover": self.collection.cover,
                "warning": self.collection.notice,
                "started": self.started,
                "paused": self.paused,
                "pause_reason": self.pause_reason,
                "finished": self.finished.is_set(),
                "tracks": [_track_json(s) for s in self.states.values()],
            }


def _track_json(state):
    return {
        "number": state.track.number,
        "title": state.track.title,
        "artist": state.track.artist,
        "seconds": state.track.seconds,
        "link": state.track.url or state.track.key,
        "status": state.status,
        "percent": state.percent,
        "error": state.error,
        "match_url": state.match_url,
        "doubtful": state.doubtful,
        "selected": state.selected,
    }


def _name_in_zip(job, path):
    if job.collection.kind == "track":
        return path.name
    folder = shorten(clean(job.collection.title), FOLDER_BYTES) or FALLBACK
    return f"{folder}/{path.name}"


def _unique_name(name, used):
    used[name.casefold()] += 1
    count = used[name.casefold()]
    if count == 1:
        return name
    stem, dot, extension = name.rpartition(".")
    return f"{stem} ({count}){dot}{extension}"


class JobRunner:
    def __init__(self, audio, folder, workers=MAX_DOWNLOADS):
        self.on_failure = None
        self.audio = audio
        self.folder = Path(folder)
        self.jobs = {}
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.pause_reason = ""
        self.changes = 0

    def create(self, collection, key=""):
        job = Job(collection, self.folder, key)
        job.folder.mkdir(parents=True)
        self.jobs[job.id] = job
        self.changes += 1
        return job

    def get(self, job_id):
        return self.jobs[job_id]

    def find_key(self, key):
        return next((job for job in self._items() if key and job.key == key), None)

    def remove(self, job_id):
        job = self.jobs.pop(job_id)
        job.removed = True
        self.changes += 1

    def clear(self):
        for job_id in list(self.jobs):
            self.remove(job_id)

    def stop(self):
        self.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)

    def list_version(self):
        return (self.changes, sum(job.version for job in self._items()))

    def list_snapshot(self):
        items = [job.snapshot() for job in self._items()]
        tracks = [track for item in items for track in item["tracks"]]
        return {
            "items": items,
            "paused": bool(self.pause_reason),
            "pause_reason": self.pause_reason,
            "warning": LONG_PLAYLIST_WARNING if len(tracks) > HOURLY_TRACK_LIMIT else "",
            "busy": any(track["status"] in {"waiting", "active"} for track in tracks),
        }

    def list_files(self, jobs=None):
        used = Counter()
        return [
            (path, _unique_name(_name_in_zip(job, path), used))
            for job in (self._items() if jobs is None else jobs)
            for path in self.ready_files(job.id)
        ]

    def files_to_save(self, job_id=None, number=None):
        if job_id is None:
            return self.list_files()
        job = self.get(job_id)
        if number is None:
            return self.list_files([job])
        path = self.file_for(job_id, number)
        is_ready = job.states[number].status == "ready" and path.exists()
        return [(path, path.name)] if is_ready else []

    def start_all(self):
        for job in self._items():
            self.start(job.id)

    def resume_all(self):
        self.pause_reason = ""
        for job in self._items():
            self.resume(job.id)

    def retry_failed(self, job_id):
        for number in self.get(job_id).numbers_with_status("failed", selected_only=True):
            self.retry(job_id, number)

    def retry_all_failed(self):
        for job in self._items():
            self.retry_failed(job.id)

    def is_working(self):
        going = ("waiting", "active")
        return any(not job.paused and job.numbers_with_status(status) for job in self._items() for status in going)

    def _items(self):
        return list(self.jobs.values())

    def _pause_all(self, reason):
        self.pause_reason = reason
        for job in self._items():
            job.pause(reason)

    def start(self, job_id):
        job = self.get(job_id)
        if self.pause_reason:
            job.pause(self.pause_reason)
        for number in job.begin():
            self.pool.submit(self._run_track, job, number)

    def resume(self, job_id):
        job = self.get(job_id)
        job.resume()
        self._queue_waiting(job)

    def retry(self, job_id, number):
        job = self.get(job_id)
        if job.states[number].status != "failed":
            raise NotFailed(number)
        job.update(number, status="waiting", percent=0, error="")
        self.pool.submit(self._run_track, job, number)

    def file_for(self, job_id, number):
        job = self.get(job_id)
        numbered = job.collection.kind != "track"
        name = track_filename(job.states[number].track, numbered)
        return job.folder / fit_name(name, WINDOWS_PATH_LIMIT - len(str(job.folder)) - 1)

    def ready_files(self, job_id):
        job = self.get(job_id)
        paths = [self.file_for(job_id, n) for n in job.numbers_with_status("ready", selected_only=True)]
        return [path for path in paths if path.exists()]

    def _queue_waiting(self, job):
        for number in job.numbers_with_status("waiting"):
            self.pool.submit(self._run_track, job, number)

    def _run_track(self, job, number):
        if not job.claim(number):
            return
        path = self.file_for(job.id, number)

        def report(percent):
            if job.removed:
                raise Removed()  # the only way to stop a download that is already running
            job.update(number, percent=percent)

        try:
            match = self.audio.fetch(job.states[number].track, path, report)
        except Removed:
            return
        except Blocked as error:
            self._pause_all(str(error))
            job.update(number, status="waiting", percent=0)
        except Exception as error:  # a bad track must never stop the rest of the job
            job.update(number, status="failed", error=str(error) or UNKNOWN_ERROR)
            if self.on_failure:
                self.on_failure()
        else:
            job.update(
                number,
                status="ready",
                percent=100,
                match_url=match.url if match else "",
                doubtful=match.doubtful if match else False,
            )
