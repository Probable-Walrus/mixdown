import pytest
from fastapi.testclient import TestClient

from mixdown.config import Settings
from mixdown.demo import DemoSource
from mixdown.main import create_app

VIDEO = "https://youtu.be/dQw4w9WgXcQ"
ORIGIN = "http://mixdown.localhost:8000"


@pytest.fixture
def app(tmp_path, fake_audio):
    return create_app(Settings(demo=True, downloads=tmp_path), source=DemoSource(), audio=fake_audio)


@pytest.fixture
def client(app):
    return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})


@pytest.fixture
def finished_job(client, app):
    job = client.post("/api/jobs", json={"url": VIDEO}).json()
    client.post("/api/list/start")
    assert app.state.runner.get(job["id"]).finished.wait(timeout=5)
    return job


class TestHost:
    @pytest.mark.parametrize("path", ["/api/config", "/api/list", "/", "/app.js"])
    def test_wrong_host_refused(self, client, path):
        response = client.get(path, headers={"Host": "evil.example:8000"})
        assert response.status_code == 403
        assert response.json() == {"detail": "Host not allowed"}

    def test_wrong_host_cannot_download(self, client, finished_job):
        address = f"/api/jobs/{finished_job['id']}/tracks/1/file"
        assert client.get(address, headers={"Host": "evil.example:8000"}).status_code == 403
        assert client.get(address).status_code == 200

    def test_missing_host_refused(self, client):
        assert client.get("/api/config", headers={"Host": ""}).status_code == 403

    @pytest.mark.parametrize("host", ["mixdown.localhost:8000", "127.0.0.1:8000", "localhost:8000", "MIXDOWN.localhost:8000"])
    def test_local_names_allowed(self, client, host):
        assert client.get("/api/config", headers={"Host": host}).status_code == 200

    def test_wrong_port_refused(self, client):
        assert client.get("/api/config", headers={"Host": "mixdown.localhost:9000"}).status_code == 403


class TestOrigin:
    def test_other_origin_cannot_post(self, client):
        response = client.post("/api/jobs", json={"url": VIDEO}, headers={"Origin": "https://evil.com"})
        assert response.status_code == 403

    def test_own_origin_can_post(self, client):
        response = client.post("/api/jobs", json={"url": VIDEO}, headers={"Origin": ORIGIN})
        assert response.status_code == 201
