import time
from tests.conftest import make_fixture_zip


def test_end_to_end_analysis_rag_and_exports(client):
    reg = client.post("/api/auth/register", json={"email": "e2e@example.com", "password": "password123"})
    assert reg.status_code == 200
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Health & readiness
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/ready").status_code == 200

    # Upload ZIP
    up = client.post(
        "/api/projects/upload",
        headers=headers,
        files={"file": ("fixture.zip", make_fixture_zip(), "application/zip")},
    )
    assert up.status_code == 200
    pid = up.json()["id"]

    # Poll until complete
    status = None
    for _ in range(40):
        proj = client.get(f"/api/projects/{pid}", headers=headers).json()
        status = proj["status"]
        if status in ("complete", "failed"):
            break
        time.sleep(0.25)
    assert status == "complete"
    assert proj["total_files"] == 5

    # Dashboard, files, source preview
    dash = client.get(f"/api/projects/{pid}/dashboard", headers=headers)
    assert dash.status_code == 200
    files_res = client.get(f"/api/projects/{pid}/files", headers=headers).json()
    assert files_res["total"] == 5
    first_fid = files_res["files"][0]["id"]
    src_res = client.get(f"/api/projects/{pid}/files/{first_fid}/source", headers=headers)
    assert src_res.status_code == 200
    assert len(src_res.json()["content"]) > 0

    # Dependency & Call graphs
    assert client.get(f"/api/projects/{pid}/graph", headers=headers).status_code == 200
    cg = client.get(f"/api/projects/{pid}/call-graph", headers=headers)
    assert cg.status_code == 200
    assert len(cg.json()["limitations"]) >= 1

    # RAG Chat Assistant
    chat = client.post(
        f"/api/projects/{pid}/chat",
        headers=headers,
        json={"question": "Which files have security findings?", "history": []},
    )
    assert chat.status_code == 200
    assert len(chat.json()["answer"]) > 20
    assert len(chat.json()["tools_used"]) >= 1

    # SARIF, JSON & PDF exports
    sarif = client.get(f"/api/projects/{pid}/export?format=sarif", headers=headers)
    assert sarif.status_code == 200
    assert sarif.json()["version"] == "2.1.0"

    js = client.get(f"/api/projects/{pid}/export?format=json", headers=headers)
    assert js.status_code == 200
    assert js.json()["project"]["total_files"] == 5

    pdf = client.get(f"/api/projects/{pid}/export?format=pdf", headers=headers)
    assert pdf.status_code == 200
    assert pdf.content[:4] == b"%PDF"

    # Metrics endpoint
    metrics = client.get("/api/metrics")
    assert metrics.status_code == 200
    assert b"legacylens_http_requests_total" in metrics.content
