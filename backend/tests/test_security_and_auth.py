import hashlib
import hmac
import io
import tempfile
import zipfile
import pytest

from app.services.analysis_service import extract_zip, validate_github_url
from app.routers.github import verify_github_signature


def test_zip_slip_blocked():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../evil.py", "print('pwned')")
    with tempfile.TemporaryDirectory() as tmp:
        zp = f"{tmp}/bad.zip"
        with open(zp, "wb") as f:
            f.write(buf.getvalue())
        with pytest.raises(ValueError, match="unsafe archive path traversal"):
            extract_zip(zp, f"{tmp}/out")


def test_ssrf_github_url_validation():
    assert validate_github_url("https://github.com/itzzpriyal/LegacyLens")
    for bad in [
        "http://169.254.169.254/latest/meta-data",
        "https://evil.com/owner/repo",
        "https://user:pass@github.com/owner/repo",
        "file:///etc/passwd",
    ]:
        with pytest.raises(ValueError):
            validate_github_url(bad)


def test_github_webhook_hmac_verification():
    payload = b'{"repository":{"html_url":"https://github.com/a/b"}}'
    secret = "top-secret"
    sig = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    assert verify_github_signature(payload, sig, secret) is True
    assert verify_github_signature(payload, "sha256=deadbeef", secret) is False
    assert verify_github_signature(payload, None, secret) is False


def test_auth_refresh_and_idor_protection(client):
    # Register User A
    r1 = client.post("/api/auth/register", json={"email": "usera@example.com", "password": "password123"})
    assert r1.status_code == 200
    tok_a = r1.json()["access_token"]
    ref_a = r1.json()["refresh_token"]

    # Refresh token rotation
    r_ref = client.post("/api/auth/refresh", json={"refresh_token": ref_a})
    assert r_ref.status_code == 200
    assert r_ref.json()["refresh_token"] != ref_a
    # Reusing old refresh token must fail
    r_reuse = client.post("/api/auth/refresh", json={"refresh_token": ref_a})
    assert r_reuse.status_code == 401

    # Register User B
    r2 = client.post("/api/auth/register", json={"email": "userb@example.com", "password": "password123"})
    assert r2.status_code == 200
    tok_b = r2.json()["access_token"]

    # User A uploads a project
    from tests.conftest import make_fixture_zip
    up = client.post(
        "/api/projects/upload",
        headers={"Authorization": f"Bearer {tok_a}"},
        files={"file": ("sample.zip", make_fixture_zip(), "application/zip")},
    )
    assert up.status_code == 200
    pid = up.json()["id"]

    # User B must be forbidden from accessing User A's project
    idor = client.get(f"/api/projects/{pid}", headers={"Authorization": f"Bearer {tok_b}"})
    assert idor.status_code == 403

    # Cancel background job cleanly before session teardown
    client.post(f"/api/projects/{pid}/cancel", headers={"Authorization": f"Bearer {tok_a}"})
