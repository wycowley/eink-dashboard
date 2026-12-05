# Layout

The display is an 800×480 1-bit black-and-white e-ink panel (no grays; photos are dithered). A **screen** is that canvas. A **widget** is a small HTML template that turns dashboard state into something to look at. A **placement** puts one widget in a pixel box on one screen.

Screens only show what is in dashboard state. If the data isn't there yet, it needs an automation first (the `automations` skill).

## Widgets

- `name` (short, e.g. "Weather"), `description` (one sentence), `default_w` / `default_h` (the size it is designed for).
- `template`: HTML with inline CSS, filled in with Jinja2. Variables: `state` (by key: `{{ state["weather.provo"].temperature }}`), `width`, `height` (the box, in pixels), `now` (local time: `{{ now.strftime("%H:%M") }}`).

Template rules:

- No JavaScript, no external CSS or fonts. Pictures only as `<img src="https://...">`, an image from state, or inline SVG. Text is Plus Jakarta Sans.
- CSS goes in a `<style>` block; it only affects this widget.
- The outer element fills its box (`height: 100%`). Content that doesn't fit is cut off.
- Missing state renders as nothing: guard with `{% if w %} ... {% else %}No data yet{% endif %}`.
- Never leave a card blank: keep the label and say what's missing, both when there's no state and when it's empty (`{% if w and w.messages %}` … `{% else %}No new email{% endif %}`). To hide the box instead, give the placement a `when`.
- Round numbers: `{{ w.temperature | round | int }}`.
- Icons: simple inline SVG, strokes at least 3 on a 64-unit viewBox.

## House style: outlined cards

Every widget uses the same card so screens feel like one design.

- The outer element is the card: `border: 3px solid #000; border-radius: 16px; padding: 16px 20px; height: 100%`, white. No other borders, fills or radii on it; nothing touches the border.
- A label at the top: 18px, bold, uppercase, `letter-spacing: 1.5px`, one or two words ("Calendar", "Provo"). Widgets under ~120px tall may skip it. The content fills the rest.
- Separate list rows with `2px solid #000` (or `2px dashed #000`) lines, never boxes in boxes. Small square markers get `border-radius: 4px`.

```html
{% set w = state["weather.provo"] %}
<style>
    .card {
        height: 100%;
        border: 3px solid #000;
        border-radius: 16px;
        padding: 16px 20px;
        display: flex;
        flex-direction: column;
    }
    .label {
        font-size: 18px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 1.5px;
    }
    .body {
        flex: 1;
        display: flex;
        flex-direction: column;
        justify-content: center;
    }
    .big {
        font-size: 84px;
        font-weight: 800;
        line-height: 1;
    }
</style>
<div class="card">
    <div class="label">Provo</div>
    <div class="body">
        {% if w %}
        <div class="big">{{ w.temperature | round | int }}°</div>
        {% else %}No weather yet{% endif %}
    </div>
</div>
```

## Pictures from state

A picture in state is a `data:` URL made by `panel_image` at the exact size it is shown. Show it at that size, never stretched:

```html
{% set p = state["lucid.board_image"] %} {% if p %}<img src="{{ p.image }}" width="{{ p.width }}" height="{{ p.height }}" style="display:block" />{% else %}No picture yet{% endif %}
```

A full-screen picture may skip the card: a placement at `0, 0, 800, 480` with just the `<img>`. Inside a card, make it as big as the content area.

## Designing for e-ink

- Pure `#000` and `#fff` only — no grays or colors (non-`<img>` pixels threshold to solid black or white, so light grays vanish). Use size, weight, spacing, or solid/dashed `#000` lines for hierarchy.
- Text at least 18px; the main number or headline 48px or more; bold over thin.
- No shadows, gradients or hairlines; borders 2px or more.
- 20px between widgets and from the panel edge. Fewer, larger things beat many small ones: it is read from across a room.

## Placing

- `x`, `y`, `w`, `h` are pixels from the top-left, inside 800×480, in multiples of 20. Widgets shouldn't overlap (`z` only matters if they do on purpose).
- `when` shows a placement only while a condition holds, e.g. `{"key": "weather.rain", "op": "truthy"}`. A hidden placement leaves its space empty.
    - State ops: `exists`, `truthy`, `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in` (takes a list, e.g. `{"key": "time.weekday", "op": "in", "value": [0, 1, 2, 3, 4]}` where `0` = Monday), `within`, `older_than`. `path` reaches into the value (dot-separated, numbers index lists): `{"key": "gmail.inbox", "path": "messages.0.unread", "op": "truthy"}`.
    - Time window: `{"op": "time_between", "value": ["07:00", "09:00"]}` (24-hour local time, supports overnight ranges like `["22:00", "06:00"]`).
    - Compound logic: `{"all": [...]}`, `{"any": [...]}`, `{"not": {...}}`. Example for weekday mornings: `{"all": [{"key": "time.weekday", "op": "in", "value": [0, 1, 2, 3, 4]}, {"op": "time_between", "value": ["07:00", "09:00"]}]}`.
- `within` / `older_than` read the value as a time (ISO 8601 or unix seconds) and take a duration (`5m`, `2h`, `1d`, `1w`) back from now, e.g. an email in the last 5 minutes: `{"key": "gmail.inbox", "path": "messages.0.date", "op": "within", "value": "5m"}`. Rechecked every minute, but the value only changes when its automation runs, so poll often enough.

## Screens

- The highest-`priority` screen is home: what the display shows normally.
- Other screens are usually one purpose each (calendar, email summary), flipped through with the knob or web app, highest priority first.
- `rules.when` (any condition above: state check, `time_between`, or `all`/`any`/`not`) makes a screen take over while it holds, e.g. a "leave now" screen or a weekday-morning commute screen. Most screens have none. If several are triggered, the highest priority wins.

## How to work

1. Look only at what you need: `list_screens` + `view_screen` on screens you'll edit, and `list_widgets` if reusing one. Skip them for a brand-new dedicated screen, and never call `get_widget` just for styling.
2. Read the state shape before writing a template (skip `read_state` if `create_automation`/`run_automation` just returned it).
3. Create the widget, then `place_widget` (or pass `placements` to `create_screen`).
4. Every layout change returns the screen summary — don't call `view_screen` right after. Fix most lines marked PROBLEM (cut-off content: bigger box, smaller text or less; overlaps: move or resize; template error or missing state key: fix the template or build the automation that supplies the data).
5. Use `edit_widget_template` for small fixes; `update_widget` only when most of the template changes.
6. If an approach isn't working, `undo_changes` and start again. Never leave a broken widget on a screen.
7. Finish by saying in plain words what the screen now shows and where.
