import asyncio
import json
from contextlib import asynccontextmanager
import mimetypes
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool, StrictInt

from mixdown.archive import safe_zip_name, stream_named_zip, stream_zip
from mixdown.config import Settings
from mixdown.demo import DemoAudio, DemoSearch, DemoSource
from mixdown.errors import Blocked, SourceError
from mixdown.folders import FolderProblem, NoNativePicker, SavedFolder, list_folder, native_folder_picker, save_files
from mixdown.jobs import JobRunner, NotFailed
from mixdown.lifetime import Pages, presence
from mixdown.links import InvalidLink, looks_like_link, parse_link
from mixdown.search import InvalidSearch, Searcher
from mixdown.sources import Sources
from mixdown.spotify import SpotifySource
from mixdown.youtube import YouTubeAudio, YouTubeSearch, YouTubeSource

WEB_FOLDER = Path(__file__).parent / "web"
EVENT_INTERVAL = 0.2
LIST_ZIP = "Mixdown.zip"
SETTINGS_FILE = ".settings.json"
MAX_TEXT = 2000
MAX_PATH = 4096
MAX_ID = 64
READ_ONLY = {"GET", "HEAD"}
TRUSTED_SITES = {"same-origin", "none"}  # the page itself, or an address typed, bookmarked or opened by Mixdown
PAGE_RULES = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' https: data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])
SAFETY_HEADERS = {
    "Content-Security-Policy": PAGE_RULES,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class PageFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


class NewJob(BaseModel):
    url: str = Field(max_length=MAX_TEXT)


class BoxText(BaseModel):
    text: str = Field(max_length=MAX_TEXT)


class SearchRequest(BaseModel):
    query: str = Field(max_length=MAX_TEXT)


class ChosenResult(BaseModel):
    key: str = Field(max_length=MAX_TEXT)


class FolderRequest(BaseModel):
    path: str = Field(max_length=MAX_PATH)


class Selection(BaseModel):
    selected: StrictBool
    number: StrictInt | None = None


class SaveRequest(BaseModel):
    job: str | None = Field(default=None, max_length=MAX_ID)
    number: int | None = None


def _result_json(track):
    return {"key": track.key, "title": track.title, "artist": track.artist, "seconds": track.seconds}


def create_app(settings=None, source=None, audio=None, searcher=None, pick_folder=native_folder_picker):
    settings = settings or Settings.from_env()
    mimetypes.add_type("text/javascript", ".js")  # Windows' registry can say otherwise
    mimetypes.add_type("text/css", ".css")
    saved_folder = SavedFolder(settings.downloads / SETTINGS_FILE)
    if settings.demo:
        source = source or DemoSource()
        audio = audio or DemoAudio(fail_once={3}, block_once={5}, doubtful={7})
        searcher = searcher or Searcher(DemoSearch())
    source = source or Sources({"youtube": YouTubeSource(), "spotify": SpotifySource()})
    audio = audio or YouTubeAudio()
    searcher = searcher or Searcher(YouTubeSearch())

    runner = JobRunner(audio, settings.downloads)

    @asynccontextmanager
    async def until_stopped(app):
        yield
        runner.stop()

    app = FastAPI(title="Mixdown", lifespan=until_stopped, docs_url=None, redoc_url=None, openapi_url=None)
    pages = Pages()
    app.state.runner = runner
    app.state.pages = pages
    app.state.in_use = lambda: pages.open > 0 or runner.is_working()
    app.state.stop = None  # set by cli.serve

    def find_job(job_id):
        try:
            return runner.get(job_id)
        except KeyError:
            raise HTTPException(404, "Job not found")

    @app.middleware("http")
    async def check_request(request: Request, call_next):
        refusal = _refusal(request, settings)
        if refusal:
            response = JSONResponse({"detail": refusal}, status_code=403)
        else:
            response = await call_next(request)
        response.headers.update(SAFETY_HEADERS)
        return response

    @app.get("/api/config")
    def config():
        return {"demo": settings.demo, "save_folder": saved_folder.get(),
                "native_picker": settings.native_picker, "address": settings.address}

    @app.get("/api/alive")
    def page_is_open():
        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(presence(pages), media_type="text/event-stream", headers=headers)

    @app.post("/api/quit", status_code=204)
    def quit_mixdown():
        if app.state.stop:
            app.state.stop()
        return Response(status_code=204)

    @app.post("/api/jobs", status_code=201)
    def create_job(body: NewJob):
        try:
            link = parse_link(body.url)
        except InvalidLink as error:
            raise HTTPException(400, str(error))
        if existing := runner.find_key(link.url):
            return _already_added(existing)
        try:
            collection = source.resolve(link)
        except Blocked as error:
            raise HTTPException(503, str(error))
        except SourceError as error:
            raise HTTPException(502, str(error))
        return runner.create(collection, key=link.url).snapshot()

    @app.post("/api/folders")
    def browse_folders(body: FolderRequest):
        try:
            return list_folder(body.path)
        except FolderProblem as problem:
            raise HTTPException(400, str(problem))

    @app.post("/api/save-folder")
    def choose_folder(body: FolderRequest):
        try:
            return {"path": saved_folder.set(body.path)}
        except FolderProblem as problem:
            raise HTTPException(400, str(problem))

    @app.post("/api/pick-folder")
    def pick_folder_natively():
        unavailable = {"path": "", "unavailable": True}
        if not settings.native_picker:
            return unavailable
        try:
            chosen = pick_folder(saved_folder.get())
            path = saved_folder.set(chosen) if chosen else ""
        except (NoNativePicker, FolderProblem):
            return unavailable
        return {"path": path, "unavailable": False}

    @app.post("/api/save")
    def save_to_folder(body: SaveRequest):
        folder = saved_folder.get()
        if not folder:
            raise HTTPException(409, "Choose a folder first")
        try:
            files = runner.files_to_save(body.job, body.number)
        except KeyError:
            raise HTTPException(404, "Track not found")
        if not files:
            raise HTTPException(404, "No tracks are ready")
        try:
            return save_files(files, folder) | {"folder": folder}
        except FolderProblem as problem:
            raise HTTPException(400, str(problem))

    @app.post("/api/classify")
    def classify(body: BoxText):
        is_search = body.text.strip() and not looks_like_link(body.text)
        return {"kind": "search" if is_search else "link"}

    @app.post("/api/search")
    def search(body: SearchRequest):
        try:
            tracks = searcher.search(body.query)
        except InvalidSearch as error:
            raise HTTPException(400, str(error))
        except Blocked as error:
            raise HTTPException(503, str(error))
        except SourceError as error:
            raise HTTPException(502, str(error))
        return {"results": [_result_json(track) for track in tracks]}

    @app.post("/api/list/results", status_code=201)
    def add_result(body: ChosenResult):
        if existing := runner.find_key(body.key):
            return _already_added(existing)
        collection = searcher.collection_for(body.key)
        if collection is None:
            raise HTTPException(404, "Search again to add this song")
        return runner.create(collection, key=body.key).snapshot()

    @app.get("/api/list")
    def get_list():
        return runner.list_snapshot()

    @app.delete("/api/list", status_code=204)
    def clear_list():
        runner.clear()

    @app.post("/api/list/start", status_code=202)
    def start_list():
        runner.start_all()
        return runner.list_snapshot()

    @app.post("/api/list/resume", status_code=202)
    def resume_list():
        runner.resume_all()
        return runner.list_snapshot()

    @app.get("/api/list/events")
    def list_events():
        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(_list_stream(runner), media_type="text/event-stream", headers=headers)

    @app.get("/api/list/zip")
    def list_zip():
        files = runner.list_files()
        if not files:
            raise HTTPException(404, "No tracks are ready")
        headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{LIST_ZIP}"}
        return StreamingResponse(stream_named_zip(files), media_type="application/zip", headers=headers)

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        return find_job(job_id).snapshot()

    @app.delete("/api/jobs/{job_id}", status_code=204)
    def remove_job(job_id: str):
        find_job(job_id)
        runner.remove(job_id)

    @app.post("/api/jobs/{job_id}/select")
    def select_tracks(job_id: str, body: Selection):
        job = find_job(job_id)
        try:
            job.select(body.selected, body.number)
        except KeyError:
            raise HTTPException(404, "Track not found")
        return job.snapshot()

    @app.post("/api/jobs/{job_id}/retry-failed", status_code=202)
    def retry_failed(job_id: str):
        job = find_job(job_id)
        runner.retry_failed(job_id)
        return job.snapshot()

    @app.post("/api/jobs/{job_id}/tracks/{number}/retry", status_code=202)
    def retry_track(job_id: str, number: int):
        job = find_job(job_id)
        try:
            runner.retry(job_id, number)
        except KeyError:
            raise HTTPException(404, "Track not found")
        except NotFailed:
            raise HTTPException(409, "Only failed tracks can be retried")
        return job.snapshot()

    @app.get("/api/jobs/{job_id}/tracks/{number}/file")
    def track_file(job_id: str, number: int):
        state = find_job(job_id).states.get(number)
        if state is None or state.status != "ready":
            raise HTTPException(404, "Track not ready")
        path = runner.file_for(job_id, number)
        if not path.exists():
            raise HTTPException(404, "File was removed")
        return FileResponse(path, media_type="audio/mpeg", filename=path.name)

    @app.get("/api/jobs/{job_id}/zip")
    def job_zip(job_id: str):
        job = find_job(job_id)
        files = runner.ready_files(job_id)
        if not files:
            raise HTTPException(404, "No tracks are ready")
        name = quote(safe_zip_name(job.collection.title))
        headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{name}"}
        return StreamingResponse(stream_zip(files), media_type="application/zip", headers=headers)

    app.mount("/", PageFiles(directory=WEB_FOLDER, html=True))
    return app


def _refusal(request, settings):
    if request.headers.get("host", "").lower() not in settings.hosts:
        return "Host not allowed"  # DNS rebinding
    if request.method not in READ_ONLY and request.headers.get("origin") not in settings.origins:
        return "Origin not allowed"
    if request.headers.get("sec-fetch-site", "none") not in TRUSTED_SITES and not _follows_a_link(request):
        return "Only the Mixdown page can use this"
    return ""


def _follows_a_link(request):
    headers = request.headers
    is_page_visit = headers.get("sec-fetch-mode") == "navigate" and headers.get("sec-fetch-dest") == "document"
    return request.method == "GET" and request.url.path == "/" and is_page_visit


def _already_added(job):
    return JSONResponse(job.snapshot() | {"duplicate": True}, status_code=200)


async def _list_stream(runner):
    seen = None
    while True:
        snapshot = runner.list_snapshot()
        if runner.list_version() != seen:
            seen = runner.list_version()
            yield f"data: {json.dumps(snapshot)}\n\n"
        if not snapshot["busy"] and not snapshot["paused"]:
            return
        await asyncio.sleep(EVENT_INTERVAL)
