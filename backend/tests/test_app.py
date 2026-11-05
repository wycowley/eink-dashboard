from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import _migrations
from app.main import create_app


def test_health(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "schema_version": _migrations()[-1][0]}
    assert (tmp_path / "dashboard.db").exists()
