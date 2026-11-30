import asyncio
import sys
from types import SimpleNamespace

from app.config import Settings
from app.inputs.knob import Knob, open_knob

SETTLE = 0.05


def recorder():
    moves = []

    async def on_settle(clicks):
        moves.append(clicks)

    return moves, on_settle


async def test_clicks_add_up_until_still():
    moves, on_settle = recorder()
    knob = Knob(on_settle, SETTLE)
    for clicks in (1, 1, -1, 1):
        knob.turn(clicks)
        await asyncio.sleep(SETTLE / 5)
    assert moves == []
    await asyncio.sleep(SETTLE * 2)
    assert moves == [2]
    knob.turn(-1)
    await asyncio.sleep(SETTLE * 2)
    assert moves == [2, -1]


async def test_back_where_it_started_does_nothing():
    moves, on_settle = recorder()
    knob = Knob(on_settle, SETTLE)
    knob.turn(1)
    knob.turn(-1)
    await asyncio.sleep(SETTLE * 2)
    assert moves == []


async def test_survives_errors_and_close_drops_pending():
    calls = []

    async def failing(clicks):
        calls.append(clicks)
        raise RuntimeError("boom")

    knob = Knob(failing, SETTLE)
    for _ in range(2):
        knob.turn(1)
        await asyncio.sleep(SETTLE * 2)
    assert calls == [1, 1]
    knob.turn(1)
    await knob.close()
    await asyncio.sleep(SETTLE * 2)
    assert calls == [1, 1]


async def test_encoder_callbacks_cross_threads(monkeypatch):
    encoder = SimpleNamespace(close=lambda: None)
    fake = SimpleNamespace(RotaryEncoder=lambda clk, dt, max_steps: encoder)
    monkeypatch.setitem(sys.modules, "gpiozero", fake)
    moves, on_settle = recorder()
    knob = open_knob(Settings(knob="gpio", knob_settle_seconds=SETTLE), on_settle)
    for _ in range(2):
        await asyncio.to_thread(encoder.when_rotated_clockwise)
    await asyncio.sleep(SETTLE * 2)
    await asyncio.to_thread(encoder.when_rotated_counter_clockwise)
    await asyncio.sleep(SETTLE * 2)
    assert moves == [2, -1]
    await knob.close()


def test_off_the_pi():
    assert open_knob(Settings(), recorder()[1]) is None
    assert open_knob(Settings(knob="none"), recorder()[1]) is None
