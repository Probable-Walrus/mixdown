import ssl

import certifi

from mixdown import http


def test_verifies_certificates(monkeypatch):
    seen = {}

    class Handler(http.urllib.request.HTTPSHandler):
        def __init__(self, context):
            seen["context"] = context
            super().__init__(context=context)

    monkeypatch.setattr(http.urllib.request, "HTTPSHandler", Handler)
    http._opener()
    assert isinstance(seen["context"], ssl.SSLContext)
    assert seen["context"].verify_mode == ssl.CERT_REQUIRED
    assert seen["context"].check_hostname is True


def test_uses_certifi():
    only_certifi = ssl.create_default_context(cafile=certifi.where()).cert_store_stats()["x509_ca"]
    assert http.make_context().cert_store_stats()["x509_ca"] >= only_certifi


def test_missing_certifi_file(monkeypatch):
    monkeypatch.setattr(http.certifi, "where", lambda: "/does/not/exist.pem")
    assert http.make_context().verify_mode == ssl.CERT_REQUIRED
