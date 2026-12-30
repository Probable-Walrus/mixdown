import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from mixdown.config import Settings
from mixdown.demo import DemoSource
from mixdown.jobs import JobRunner
from mixdown.main import create_app
from mixdown.models import Collection

PLAYLIST = "https://open.spotify.com/playlist/6UeSakyzhiEt4NWPsb2vAr"
ORIGIN = "http://mixdown.localhost:8000"


@pytest.fixture
def runner(fake_audio, tmp_path):
    return JobRunner(fake_audio, tmp_path)


@pytest.fixture
def job(runner, tracks):
    return runner.create(Collection(title="Long Drive Home", kind="playlist", source="spotify", tracks=tracks))


def statuses(job):
    return [track["status"] for track in job.snapshot()["tracks"]]


def selected(job):
    return [track["selected"] for track in job.snapshot()["tracks"]]


def convert(runner, job):
    runner.start(job.id)
    assert job.finished.wait(timeout=5)


class TestSelect:
    def test_selected_by_default(self, job):
        assert selected(job) == [True, True, True]

    def test_deselect_one(self, job):
        job.select(False, 2)
        assert selected(job) == [True, False, True]

    def test_deselect_and_reselect_all(self, job):
        job.select(False)
        assert selected(job) == [False, False, False]
        job.select(True)
        assert selected(job) == [True, True, True]

    def test_unknown_track(self, job):
        with pytest.raises(KeyError):
            job.select(False, 99)

    def test_bumps_list_version(self, runner, job):
        before = runner.list_version()
        job.select(False, 1)
        assert runner.list_version() != before


class TestConvert:
    def test_only_selected(self, runner, job, fake_audio):
        job.select(False, 2)
        convert(runner, job)
        assert sorted(fake_audio.calls) == [1, 3]
        assert statuses(job) == ["ready", "new", "ready"]

    def test_selected_later(self, runner, job, fake_audio):
        job.select(False, 2)
        convert(runner, job)
        job.select(True, 2)
        assert not job.finished.is_set()
        convert(runner, job)
        assert sorted(fake_audio.calls) == [1, 2, 3]
        assert statuses(job) == ["ready", "ready", "ready"]

    def test_no_redo(self, runner, job, fake_audio):
        convert(runner, job)
        runner.start(job.id)
        assert job.finished.wait(timeout=5)
        assert sorted(fake_audio.calls) == [1, 2, 3]

    def test_deselect_while_waiting(self, runner, job, fake_audio):
        runner.pause_reason = "YouTube is limiting requests"
        runner.start(job.id)
        assert statuses(job) == ["waiting", "waiting", "waiting"]
        job.select(False, 2)
        assert statuses(job) == ["waiting", "new", "waiting"]
        runner.resume_all()
        assert job.finished.wait(timeout=5)
        assert sorted(fake_audio.calls) == [1, 3]

    def test_retry_skips_deselected(self, runner, job, fake_audio):
        fake_audio.failing = {1, 2}
        convert(runner, job)
        fake_audio.failing = set()
        job.select(False, 2)
        runner.retry_failed(job.id)
        assert job.finished.wait(timeout=5)
        assert statuses(job) == ["ready", "failed", "ready"]

    def test_deselect_keeps_file(self, runner, job):
        convert(runner, job)
        job.select(False, 2)
        assert statuses(job) == ["ready", "ready", "ready"]
        assert runner.file_for(job.id, 2).exists()

    def test_nothing_selected(self, runner, job, fake_audio):
        job.select(False)
        runner.start(job.id)
        assert job.finished.wait(timeout=5)
        assert fake_audio.calls == []
        assert runner.list_snapshot()["busy"] is False


class TestFiles:
    def test_item_files(self, runner, job):
        convert(runner, job)
        job.select(False, 2)
        assert [path.name[:3] for path in runner.ready_files(job.id)] == ["001", "003"]

    def test_list_files(self, runner, job):
        convert(runner, job)
        job.select(False, 1)
        assert [name.split("/")[1][:3] for _, name in runner.list_files()] == ["002", "003"]
        assert [name.split("/")[1][:3] for _, name in runner.files_to_save()] == ["002", "003"]
        assert [name.split("/")[1][:3] for _, name in runner.files_to_save(job.id)] == ["002", "003"]

    def test_reselect(self, runner, job):
        convert(runner, job)
        job.select(False, 2)
        job.select(True, 2)
        assert len(runner.ready_files(job.id)) == 3

    def test_single_track_ignores_selection(self, runner, job):
        convert(runner, job)
        job.select(False, 2)
        assert [name[:3] for _, name in runner.files_to_save(job.id, 2)] == ["002"]


@pytest.fixture
def app(tmp_path, fake_audio):
    return create_app(Settings(demo=True, downloads=tmp_path / "work"), source=DemoSource(), audio=fake_audio)


@pytest.fixture
def client(app):
    return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})


@pytest.fixture
def playlist(client):
    return client.post("/api/jobs", json={"url": PLAYLIST}).json()


def finish(client, app, playlist):
    client.post("/api/list/start")
    assert app.state.runner.get(playlist["id"]).finished.wait(timeout=5)


def names_in(response):
    return [name.split("/")[-1][:3] for name in zipfile.ZipFile(io.BytesIO(response.content)).namelist()]


class TestApi:
    def test_new_item(self, playlist):
        assert all(track["selected"] for track in playlist["tracks"])

    def test_deselect_track(self, client, playlist):
        response = client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False, "number": 2})
        assert response.status_code == 200
        assert [track["selected"] for track in response.json()["tracks"]][:3] == [True, False, True]

    def test_deselect_item(self, client, playlist):
        response = client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False})
        assert not any(track["selected"] for track in response.json()["tracks"])

    def test_not_found(self, client, playlist):
        assert client.post("/api/jobs/nope/select", json={"selected": False}).status_code == 404
        unknown = client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False, "number": 999})
        assert unknown.status_code == 404

    @pytest.mark.parametrize("body", [{}, {"selected": "maybe"}, {"selected": True, "number": "two"}])
    def test_bad_body(self, client, playlist, body):
        assert client.post(f"/api/jobs/{playlist['id']}/select", json=body).status_code == 422

    def test_cross_origin(self, client, playlist):
        response = client.post(
            f"/api/jobs/{playlist['id']}/select", json={"selected": False}, headers={"Origin": "https://evil.example"}
        )
        assert response.status_code == 403

    def test_start(self, client, app, playlist, fake_audio):
        client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False})
        client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": True, "number": 4})
        finish(client, app, playlist)
        assert fake_audio.calls == [4]

    def test_item_zip(self, client, app, playlist):
        finish(client, app, playlist)
        client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False, "number": 1})
        names = names_in(client.get(f"/api/jobs/{playlist['id']}/zip"))
        assert "001" not in names and "002" in names
        assert len(names) == len(playlist["tracks"]) - 1

    def test_list_zip(self, client, app, playlist):
        finish(client, app, playlist)
        client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False, "number": 1})
        names = names_in(client.get("/api/list/zip"))
        assert "001" not in names and len(names) == len(playlist["tracks"]) - 1

    def test_empty_zip(self, client, app, playlist):
        finish(client, app, playlist)
        client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False})
        assert client.get(f"/api/jobs/{playlist['id']}/zip").status_code == 404
        assert client.get("/api/list/zip").status_code == 404

    def test_single_download(self, client, app, playlist):
        finish(client, app, playlist)
        client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False, "number": 1})
        assert client.get(f"/api/jobs/{playlist['id']}/tracks/1/file").status_code == 200

    def test_save(self, client, app, playlist, tmp_path):
        target = tmp_path / "usb"
        target.mkdir()
        assert client.post("/api/save-folder", json={"path": str(target)}).status_code == 200
        finish(client, app, playlist)
        client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": False})
        client.post(f"/api/jobs/{playlist['id']}/select", json={"selected": True, "number": 3})
        saved = client.post("/api/save", json={}).json()
        assert saved["saved"] == 1
        assert [path.name[:3] for path in target.rglob("*.mp3")] == ["003"]
