import io
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.display.conditions import holds
from app.display.selection import choose
from app.display.screenshot import BrowserUnavailable, measure, to_panel_image
from app.main import create_app
from app.models import Screen, StateCondition
from app.models.screen import ScreenRules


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
    assert "default-src 'none'" in resp.text and "img-src https: data:" in resp.text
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


def test_condition_path():
    state = {"inbox": {"messages": [{"unread": True}, {"unread": False}]}}
    assert holds(StateCondition(key="inbox", path="messages.0.unread"), state)
    assert not holds(StateCondition(key="inbox", path="messages.1.unread"), state)
    assert holds(StateCondition(key="inbox", path="messages.-1.unread", op="eq", value=False), state)
    assert not holds(StateCondition(key="inbox", path="messages.5.unread", op="exists"), state)
    assert holds(StateCondition(key="inbox", path="messages.x", op="ne", value=1), state)


def test_time_conditions():
    now = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
    fresh = {"at": "2026-11-27T11:57:00Z"}
    old = {"at": int((now - timedelta(minutes=10)).timestamp())}
    within = StateCondition(key="at", op="within", value="5m")
    older = StateCondition(key="at", op="older_than", value="5m")
    assert holds(within, fresh, now) and not holds(older, fresh, now)
    assert holds(older, old, now) and not holds(within, old, now)
    assert not holds(within, {"at": "not a time"}, now)
    assert not holds(within, {}, now)


def test_time_condition_needs_a_duration():
    with pytest.raises(ValueError):
        StateCondition(key="at", op="within", value="soon")


def test_time_trigger_selects_screen():
    now = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
    home = Screen(id="home", name="Home", rules=ScreenRules(), created_at=now, updated_at=now)
    mail = Screen(
        id="mail",
        name="Mail",
        rules=ScreenRules(when=StateCondition(key="gmail", path="messages.0.date", op="within", value="5m")),
        created_at=now,
        updated_at=now,
    )
    state = {"gmail": {"messages": [{"date": "2026-11-27T11:58:00Z"}]}}
    assert choose([home, mail], state, None, now).screen.id == "mail"
    assert choose([home, mail], state, None, now + timedelta(minutes=5)).screen.id == "home"


def _values(image):
    return {value for _, value in image.getcolors()}


def test_panel_image_is_one_bit():
    from PIL import Image

    source = io.BytesIO()
    Image.linear_gradient("L").convert("RGB").save(source, format="PNG")
    png = to_panel_image(source.getvalue(), image_boxes=[(0, 96, 128, 160)])
    image = Image.open(io.BytesIO(png))

    assert image.mode == "1" and image.size == (256, 256)
    # Inside an image box mid-grays are dithered; elsewhere each pixel is thresholded.
    assert _values(image.crop((0, 112, 128, 120))) == {0, 255}
    assert _values(image.crop((128, 112, 256, 120))) == {0}
    assert _values(image.crop((128, 200, 256, 208))) == {255}


def test_panel_image_with_four_grays():
    from PIL import Image

    source = io.BytesIO()
    Image.linear_gradient("L").save(source, format="PNG")
    png = to_panel_image(source.getvalue(), image_boxes=[(0, 96, 128, 104)], levels=4)
    image = Image.open(io.BytesIO(png))

    assert _values(image) == {0, 85, 170, 255}
    # Outside image boxes a row of one gray stays one gray.
    assert _values(image.crop((128, 100, 256, 101))) == {85}
    assert len(_values(image.crop((0, 96, 128, 104)))) > 1


def test_screenshot_png_and_overflow(client):
    from PIL import Image

    fits = _widget(client, "fits", "<p>hello</p>")
    spills = _widget(client, "spills", '<div style="height: 500px">tall</div>')
    screen = client.post(
        "/api/screens",
        json={"name": "home", "placements": [_box(fits), _box(spills, y=200)]},
    ).json()
    try:
        resp = client.get(f"/render/{screen['id']}.png")
    except BrowserUnavailable:
        pytest.skip("Chromium isn't installed")
    if resp.status_code == 503:
        pytest.skip("Chromium isn't installed")

    assert resp.status_code == 200 and resp.headers["content-type"] == "image/png"
    image = Image.open(io.BytesIO(resp.content))
    assert image.size == (800, 480)
    assert 0 in _values(image) and _values(image) <= {0, 85, 170, 255}


async def test_measure_reads_text_and_content_size():
    html = (
        '<body style="margin:0">'
        '<div class="placement" data-placement="a" style="position:absolute;overflow:hidden;width:100px;height:50px">'
        '<template shadowrootmode="open"><style>p { margin: 0 }</style>'
        '<div style="height:500px"><p>tall</p> <b>one</b></div></template></div>'
        '<div class="placement" data-placement="b" style="position:absolute;overflow:hidden;top:60px;width:100px;height:50px">'
        '<template shadowrootmode="open">ok</template></div></body>'
    )
    try:
        measured = await measure(html)
    except BrowserUnavailable:
        pytest.skip("Chromium isn't installed")
    assert (measured["a"].text, measured["a"].width, measured["a"].height) == ("tall one", 100, 500)
    assert (measured["b"].text, measured["b"].height) == ("ok", 50)


def test_renders_one_widget_at_a_size(client):
    widget = _widget(client, "w", "<p>{{ width }}x{{ height }}</p>")
    resp = client.get(f"/render/widgets/{widget}?w=300&h=90")
    assert resp.status_code == 200
    assert "<p>300x90</p>" in resp.text
    assert "width: 300px; height: 90px" in resp.text
    assert client.get(f"/render/widgets/{widget}?w=900").status_code == 422
    assert client.get("/render/widgets/nope").status_code == 404


@pytest.mark.parametrize(
    "op, value, expected",
    [
        ("gte", 5, True),
        ("gte", 6, False),
        ("lte", 5, True),
        ("lte", 4, False),
        ("in", [1, 5, 9], True),
        ("in", [1, 2], False),
        ("gte", "text", False),
    ],
)
def test_extended_leaf_conditions(op, value, expected):
    assert holds(StateCondition(key="n", op=op, value=value), {"n": 5}) is expected


def test_extended_leaf_conditions_missing_key():
    for op, value in [("gte", 5), ("lte", 5), ("in", [5, None])]:
        assert not holds(StateCondition(key="n", op=op, value=value), {})


def test_time_between_daytime_and_overnight():
    morning = StateCondition.model_validate({"op": "time_between", "value": ["07:00", "09:00"]})
    night = StateCondition.model_validate({"op": "time_between", "value": ["22:00", "06:00"]})

    # Uses time.hour / time.minute from state when present.
    assert holds(morning, {"time.hour": 7, "time.minute": 0})
    assert holds(morning, {"time.hour": 8, "time.minute": 59})
    assert not holds(morning, {"time.hour": 9, "time.minute": 0})
    assert not holds(morning, {"time.hour": 6, "time.minute": 59})

    assert holds(night, {"time.hour": 22, "time.minute": 0})
    assert holds(night, {"time.hour": 1, "time.minute": 30})
    assert holds(night, {"time.hour": 5, "time.minute": 59})
    assert not holds(night, {"time.hour": 6, "time.minute": 0})
    assert not holds(night, {"time.hour": 14, "time.minute": 0})

    # Falls back to `now` when time.* state isn't present.
    assert holds(morning, {}, datetime(2026, 12, 2, 7, 30))
    assert not holds(morning, {}, datetime(2026, 12, 2, 10, 0))


def test_compound_conditions_and_roundtrip():
    commute = StateCondition.model_validate(
        {
            "all": [
                {"key": "time.weekday", "op": "in", "value": [0, 1, 2, 3, 4]},
                {"op": "time_between", "value": ["07:00", "09:00"]},
                {
                    "any": [
                        {"key": "weather.rain", "op": "truthy"},
                        {"not": {"key": "vacation", "op": "truthy"}},
                    ]
                },
            ]
        }
    )

    state = {"time.weekday": 2, "time.hour": 8, "time.minute": 15, "vacation": False}
    assert holds(commute, state)
    assert not holds(commute, {**state, "time.weekday": 5})  # Saturday
    assert not holds(commute, {**state, "time.hour": 9, "time.minute": 0})
    assert not holds(commute, {**state, "vacation": True, "weather.rain": False})
    assert holds(commute, {**state, "vacation": True, "weather.rain": True})

    # Serialization keeps "not" (not "not_") and cleanly round-trips.
    dumped = commute.model_dump(mode="json")
    assert "not" in dumped["all"][2]["any"][1]
    assert "not_" not in dumped["all"][2]["any"][1]
    assert StateCondition.model_validate(dumped) == commute


@pytest.mark.parametrize(
    "bad",
    [
        {"key": "a", "all": [{"key": "b"}]},
        {"key": "a", "op": "time_between", "value": ["07:00", "09:00"]},
        {"all": []},
        {"any": []},
        {"all": [{"key": "a"}], "op": "eq"},
        {"op": "time_between", "value": ["07:00"]},
        {"op": "time_between", "value": ["25:00", "09:00"]},
        {"op": "time_between", "value": ["07:00", "07:00"]},
        {"key": "a", "op": "in", "value": "not-a-list"},
    ],
)
def test_invalid_conditions_rejected(bad):
    with pytest.raises(ValueError):
        StateCondition.model_validate(bad)


def test_condition_depth_limit():
    cond: dict = {"key": "a"}
    for _ in range(8):
        cond = {"not": cond}
    with pytest.raises(ValueError, match="depth"):
        StateCondition.model_validate(cond)


async def test_describe_screen_formats_compound_condition(db):
    from app.db import screens
    from app.display.summary import describe_screen
    from app.models import ScreenCreate

    screen = await screens.create(
        db,
        ScreenCreate.model_validate(
            {
                "name": "Commute",
                "rules": {
                    "when": {
                        "all": [
                            {"key": "time.weekday", "op": "in", "value": [0, 1, 2, 3, 4]},
                            {"op": "time_between", "value": ["07:00", "09:00"]},
                            {"not": {"key": "holiday", "op": "truthy"}},
                        ]
                    }
                },
            }
        ),
    )
    summary = await describe_screen(db, screen)
    assert "time.weekday in [0, 1, 2, 3, 4]" in summary
    assert "time is between 07:00 and 09:00" in summary
    assert "not (holiday is truthy)" in summary
