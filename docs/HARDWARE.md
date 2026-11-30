# Hardware

Status: the e-ink panel and the knob (turning only) are built. The knob's push button and the mic are **planned**.

## Parts

| Part | What it's for | Connection |
| --- | --- | --- |
| Raspberry Pi (2GB) | Runs the FastAPI server, scheduler and renderer | n/a |
| Waveshare 7.5" e-Paper HAT (800x480, monochrome) | The display | SPI + 4 GPIO |
| Rotary encoder with push button | Switch screens without opening the web app | GPIO or USB (see below) |
| Microphone | Wake word, then ask a question and get the answer on the display | USB |

## E-ink panel

The HAT sits on the whole 40-pin header but only uses these pins:

| Signal | BCM GPIO | Physical pin |
| --- | --- | --- |
| 3.3V / GND | n/a | 1 / 6 |
| DIN (MOSI) / CLK (SCLK) / CS (CE0) | 10 / 11 / 8 | 19 / 23 / 24 |
| DC / RST / BUSY / PWR | 25 / 17 / 24 / 18 | 22 / 11 / 18 / 12 |

The panel is the **V2** (800x480). Driver: `backend/app/display/epd7in5_v2.py`, which needs SPI enabled (`deploy/setup-pi.sh` does this). Waveshare's refresh times:

| Mode | Time | Notes |
| --- | --- | --- |
| Full | ~4 s | Flashes. Clears ghosting. |
| Partial | ~0.4 s | No flash; only changed pixels move. Ghosting builds up, so a full refresh runs on the hour (`EINK_DISPLAY_FULL_REFRESH_HOURS`) when there were partials since the last one. |
| 4-gray | ~2.1 s | Full refresh only. Panels sold after Oct 2023. |

**Black and white only.** A partial refresh needs both of the controller's 1-bit frame buffers, one for the old frame and one for the new. 4-gray mode uses both for the gray value, so it can't do partials ([V2 specification](https://files.waveshare.com/upload/6/60/7.5inch_e-Paper_V2_Specification.pdf), DTM1/DTM2 and the CDI LUT tables). Photos are dithered to black and white.

**Future: 4-gray screens.** Let a screen opt into 4 gray levels for photos. It would render with 4 levels and refresh with Waveshare's `init_4Gray` sequence, always as a full refresh. A 4-gray refresh limited to a partial window (`0x90`) might flash only the changed area; it's untested. Going back to a black-and-white screen then needs a full refresh before partials resume.

## Knob

A KY-040 rotary encoder. Clockwise moves to the next screen, counter-clockwise to the previous one, wrapping around. Code: `backend/app/inputs/knob.py`. **Planned:** pressing it is an action (refresh now, or push-to-talk).

**Prototype: GPIO encoder through the HAT's cable.** Unplug the HAT from the header, connect it with its 9-wire cable to the pins above, and the rest of the header is free.

| Signal | BCM GPIO | Physical pin |
| --- | --- | --- |
| CLK / DT | 5 / 6 | 29 / 31 |
| SW (push button, not read yet) | 13 | 33 |
| + | 3.3V, never 5V | 17 |
| GND | n/a | 30 |

Keep GPIO 19, 20 and 21 free so an I2S mic stays possible.

**Final build: undecided.**

- **Encoder soldered to the underside of the header.** Compact and mounts through the case like a stereo knob. The wiring is permanent.
- **USB volume knob.** No wiring: it shows up as a keyboard (volume up, down and mute), read with `evdev`. It's a separate puck unless you take it apart and mount its encoder in the case.

**Behavior.** Don't redraw on every click of the knob. Clicks add up until it has been still for `EINK_KNOB_SETTLE_SECONDS` (default 0.3), then one move shows the screen it landed on. That screen's image is usually ready already (see `frames.py` in [BACKEND.md](BACKEND.md#responsibilities)). If the screen changes again while that is being rendered, the old one is never sent to the panel. The pick is pinned for 15 minutes, like one from the web app. This is an explicit user action, so it may refresh more often than the once-a-minute limit. The usual "skip if unchanged" rule still applies.

**Dots.** With more than one enabled screen, the panel shows a dot per screen at the bottom, filled for the active one. They fit in the 20px bottom margin. Only the panel's page has them; the web preview draws its own.

On by default on a Pi with a panel; `EINK_KNOB=none` turns it off.

## Microphone

**USB mic.** It uses no GPIO and needs no driver setup beyond ALSA.

An I2S MEMS mic (INMP441, SPH0645) is not planned. It needs GPIO 18, which is the panel's PWR pin. It would only work if PWR were moved to another pin in `epdconfig.py`, and it needs a device-tree overlay.

**Pipeline.** Local wake word (openWakeWord or Porcupine, small CPU and RAM cost) → record the clip → OpenAI transcription → agent turn → `show_on_display`. Don't run Whisper locally, because RAM is tight.

A status LED on a free GPIO (e.g. 16, pin 36) can show "listening". The panel is too slow for that.

## Software shape

The knob and mic are **input sources**. They only report what the user did: clicks turned, and later `pressed` and `utterance(text)`.

- Inputs run as background tasks in the FastAPI process, like the scheduler.
- gpiozero and evdev callbacks run on their own threads. Pass events to the event loop with `loop.call_soon_threadsafe`.
- Screen switching goes through the same services the web app uses. A voice question becomes an ordinary agent turn.
- Inputs never render or call tools directly.
