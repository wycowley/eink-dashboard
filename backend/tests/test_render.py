import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.display.conditions import holds
from app.main import create_app
from app.models import StateCondition


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, scheduler_enabled=False))) as c:
        yield c


def _widget(client, name, template):
    return client.post("/api/widgets", json={"name": name, "template": template}).json()["id"]


def _screen(client, placements):
    return client.post("/api/screens", json={"name": "home", "placements": placements}).json()["id"]


def _box(widget_id, **extra):
    return {"widget_id": widget_id, "x": 10, "y": 20, "w": 300, "h": 100, **extra}


def test_renders_state_into_a_placed_widget(client):
    client.put("/api/state/weather.now", json={"value": {"temperature": 61, "note": "<b>mild</b>"}})
    widget = _widget(
        client,
        "weather",
        '<p>{{ state["weather.now"].temperature }}° {{ state["weather.now"].note }} {{ width }}x{{ height }}</p>',
    )
    resp = client.get(f"/render/{_screen(client, [_box(widget)])}")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    csp = resp.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "img-src https: data:" in csp
    assert "left:10px;top:20px;width:300px;height:100px" in resp.text
    # State values are escaped.
    assert "<p>61° &lt;b&gt;mild&lt;/b&gt; 300x100</p>" in resp.text


def test_missing_state_renders_empty(client):
    widget = _widget(client, "weather", '<p>[{{ state["weather.now"].temperature }}]</p>')
    assert "<p>[]</p>" in client.get(f"/render/{_screen(client, [_box(widget)])}").text


def test_broken_template_becomes_an_error_box(client):
    broken = _widget(client, "broken", "{% for %}")
    failing = _widget(client, "failing", "{{ 1 / 0 }}")
    unsafe = _widget(client, "unsafe", "<p>[{{ ''.__class__.__mro__ }}]</p>")
    fine = _widget(client, "fine", "<p>still here</p>")
    text = client.get(f"/render/{_screen(client, [_box(broken), _box(failing), _box(unsafe), _box(fine)])}").text

    assert "broken: TemplateSyntaxError" in text
    assert "failing: ZeroDivisionError" in text
    # The sandbox blanks unsafe attribute access.
    assert "<p>[]</p>" in text
    assert "<p>still here</p>" in text


def test_placement_condition_hides_the_widget(client):
    widget = _widget(client, "alert", "<p>rain coming</p>")
    screen = _screen(client, [_box(widget, when={"key": "weather.rain", "op": "truthy"})])

    assert "rain coming" not in client.get(f"/render/{screen}").text
    client.put("/api/state/weather.rain", json={"value": True})
    assert "rain coming" in client.get(f"/render/{screen}").text


def test_unknown_screen_is_404(client):
    assert client.get("/render/nope").status_code == 404


@pytest.mark.parametrize(
    "op, value, expected",
    [
        ("exists", None, True),
        ("truthy", None, True),
        ("eq", 5, True),
        ("eq", 6, False),
        ("ne", 6, True),
        ("gt", 4, True),
        ("gt", 5, False),
        ("lt", 6, True),
        ("gt", "text", False),
    ],
)
def test_conditions(op, value, expected):
    assert holds(StateCondition(key="n", op=op, value=value), {"n": 5}) is expected


def test_conditions_on_a_missing_key():
    state = {}
    assert holds(None, state)
    assert not holds(StateCondition(key="n", op="exists"), state)
    assert not holds(StateCondition(key="n", op="eq", value=None), state)
    assert holds(StateCondition(key="n", op="ne", value=5), state)
    assert not holds(StateCondition(key="n", op="gt", value=5), state)
