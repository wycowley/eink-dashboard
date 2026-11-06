import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as c:
        yield c


def test_namespaces_and_tools(client):
    ns = client.post("/api/namespaces", json={"name": "weather", "description": "Forecasts"})
    assert ns.status_code == 201
    ns_id = ns.json()["id"]
    assert client.post("/api/namespaces", json={"name": "weather", "description": "x"}).status_code == 409

    tool = {
        "name": "forecast",
        "description": "Get the forecast",
        "kind": "http",
        "namespace_id": ns_id,
        "config": {"url": "https://example.com/{city}"},
    }
    created = client.post("/api/tools", json=tool)
    assert created.status_code == 201
    tool_id = created.json()["id"]

    assert client.post("/api/tools", json=tool | {"name": "x", "namespace_id": "nope"}).status_code == 422
    assert client.get("/api/tools", params={"namespace_id": ns_id}).json()[0]["id"] == tool_id
    assert client.post(f"/api/tools/{tool_id}/test", json={}).status_code == 501

    # Can't delete a namespace that still has tools.
    resp = client.delete(f"/api/namespaces/{ns_id}")
    assert resp.status_code == 409
    assert resp.json()["detail"]["tools"] == ["forecast"]

    assert client.delete(f"/api/tools/{tool_id}").status_code == 204
    assert client.delete(f"/api/namespaces/{ns_id}").status_code == 204
    assert client.get(f"/api/namespaces/{ns_id}").status_code == 404


def test_automations(client):
    body = {
        "name": "weather",
        "schedule": {"kind": "interval", "every_seconds": 600},
        "steps": [{"tool": "forecast", "output_key": "weather.today"}],
    }
    a = client.post("/api/automations", json=body).json()
    assert a["status"] == "active"

    updated = client.put(f"/api/automations/{a['id']}", json=body | {"enabled": False}).json()
    assert updated["enabled"] is False
    assert client.get("/api/automations", params={"enabled_only": True}).json() == []
    assert client.post(f"/api/automations/{a['id']}/run").status_code == 501
    assert client.delete(f"/api/automations/{a['id']}").status_code == 204
    assert client.get(f"/api/automations/{a['id']}").status_code == 404


def test_screens_widgets_and_placements(client):
    widget = client.post("/api/widgets", json={"name": "clock", "template": "<p>hi</p>"}).json()
    screen = client.post(
        "/api/screens",
        json={"name": "home", "placements": [{"widget_id": widget["id"], "x": 0, "y": 0, "w": 100, "h": 100}]},
    ).json()
    sid = screen["id"]
    pid = screen["placements"][0]["id"]

    # Patching the screen leaves placements alone.
    patched = client.patch(f"/api/screens/{sid}", json={"priority": 5}).json()
    assert patched["priority"] == 5 and len(patched["placements"]) == 1

    # Drag.
    moved = client.patch(f"/api/screens/{sid}/placements/{pid}", json={"x": 50, "y": 60})
    assert moved.status_code == 200 and moved.json()["x"] == 50

    # Resize past the panel edge is rejected.
    assert client.patch(f"/api/screens/{sid}/placements/{pid}", json={"w": 800}).status_code == 422

    # Unknown widget.
    bad = {"widget_id": "nope", "x": 0, "y": 0, "w": 10, "h": 10}
    assert client.post(f"/api/screens/{sid}/placements", json=bad).status_code == 422

    # Widget in use can't be deleted.
    resp = client.delete(f"/api/widgets/{widget['id']}")
    assert resp.status_code == 409 and resp.json()["detail"]["screens"] == ["home"]

    # Replace the whole layout, then delete the now-unused widget.
    assert client.put(f"/api/screens/{sid}/placements", json=[]).json() == []
    assert client.delete(f"/api/widgets/{widget['id']}").status_code == 204

    assert client.post("/api/screens/nope/placements", json=bad).status_code == 404
    assert client.delete(f"/api/screens/{sid}").status_code == 204


def test_state(client):
    entry = client.put("/api/state/note.today", json={"value": {"text": "hi"}}).json()
    assert entry["value"] == {"text": "hi"} and entry["source"] == "user"
    assert [e["key"] for e in client.get("/api/state", params={"prefix": "note."}).json()] == ["note.today"]
    assert client.get("/api/state/note.today").json()["value"] == {"text": "hi"}
    assert client.delete("/api/state/note.today").status_code == 204
    assert client.get("/api/state/note.today").status_code == 404


def test_connection_secrets_are_write_only(client):
    conn = client.post(
        "/api/connections",
        json={"type": "api_key", "provider": "openweather", "display_name": "Weather"},
    ).json()
    cid = conn["id"]

    resp = client.put(f"/api/connections/{cid}/secrets/api_key", json={"value": "sk-secret"})
    assert resp.status_code == 200
    assert resp.json()["secret_names"] == ["api_key"]
    assert "sk-secret" not in resp.text

    replaced = client.put(f"/api/connections/{cid}/secrets", json={"a": "1", "b": "2"}).json()
    assert replaced["secret_names"] == ["a", "b"]

    for path in ("/api/connections", f"/api/connections/{cid}"):
        body = client.get(path).text
        assert "sk-secret" not in body and '"1"' not in body

    assert client.delete(f"/api/connections/{cid}/secrets/a").json()["secret_names"] == ["b"]
    assert client.delete(f"/api/connections/{cid}/secrets/a").status_code == 404
    assert client.put("/api/connections/nope/secrets/x", json={"value": "v"}).status_code == 404
    assert client.delete(f"/api/connections/{cid}").status_code == 204
