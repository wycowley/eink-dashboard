# Layout

The display is an 800×480 e-ink panel with four shades: black, dark gray, light gray, white. A **screen** is that canvas. A **widget** is a small HTML template that turns dashboard state into something to look at. A **placement** puts one widget in a pixel box on one screen.

Screens only show what is in dashboard state. If the data isn't there yet, it needs an automation first (the `automations` skill).

## Widgets

- `name`: short, e.g. "Weather". `description`: one sentence.
- `default_w`, `default_h`: the size it is designed for.
- `template`: HTML with inline CSS, filled in with Jinja2. Variables:
    - `state`: dashboard state by key: `{{ state["weather.provo"].temperature }}`
    - `width`, `height`: the box size in pixels
    - `now`: the current local time: `{{ now.strftime("%H:%M") }}`

Template rules:

- No JavaScript, no external CSS or fonts. Pictures only as `<img src="https://...">` or inline SVG.
- Text is Plus Jakarta Sans by default. For titles and large display text, use `font-family: var(--font-title)` (EB Garamond).
- Put CSS in a `<style>` block. It only affects this widget, so short class names are fine.
- Make the outer element fill its box: `height: 100%`. Content that doesn't fit is cut off.
- Missing state renders as nothing. Guard with `{% if w %} ... {% else %}No data yet{% endif %}` so the widget never looks broken.
- Round numbers: `{{ w.temperature | round | int }}`.
- For icons, draw simple inline SVG with thick black strokes (`stroke-width` 3 or more on a 64-unit viewBox).

```html
{% set w = state["weather.provo"] %}
<style>
    .box {
        height: 100%;
        padding: 16px;
        display: flex;
        flex-direction: column;
        justify-content: center;
    }
    .big {
        font-size: 72px;
        font-weight: 700;
        line-height: 1;
    }
    .small {
        font-size: 22px;
        margin-top: 8px;
    }
</style>
<div class="box">
    {% if w %}
    <div class="big">{{ w.temperature | round | int }}°</div>
    <div class="small">{{ w.description }}</div>
    {% else %}
    <div class="small">No weather yet</div>
    {% endif %}
</div>
```

## Designing for e-ink

- Black on white. Use the grays (`#555`, `#aaa`) only for large shapes and dividers, never for text.
- Text at least 18px; the main number or headline 48px or more. Bold reads better than thin.
- No shadows, gradients or thin hairlines. Borders 2px or more.
- Leave space: 20px between widgets and from the panel edge.
- Fewer, larger things beat many small ones. The display is read from across a room.

## Placing

- `x`, `y`, `w`, `h` are pixels from the top-left corner and must stay inside 800×480.
- Keep positions and sizes to multiples of 20.
- Widgets shouldn't overlap. `z` only matters if they do on purpose.
- `when` shows a placement only while a state condition holds, e.g. `{"key": "weather.rain", "op": "truthy"}`. Ops: `exists`, `truthy`, `eq`, `ne`, `gt`, `lt`. A hidden placement leaves its space empty.

## Screens

- The highest-`priority` screen is home: what the display shows normally (time, weather, the day at a glance).
- Other screens are often for one purpose each (upcoming calendar, an email summary). People flip through them with a knob or the web app, in `priority` order, highest first.
- `rules.when` (a state condition) makes a screen take over the display while it holds, e.g. a "leave now" screen. Most screens have no trigger. If several are triggered, the highest `priority` wins.

## How to work

1. Look first: `list_screens`, then `view_screen` on the one you'll change, and `read_state` for the data you'll show. Reuse an existing widget (`list_widgets`) when one fits.
2. Read the real state value before writing a template, so you use field names that exist.
3. Create the widget, then `place_widget` it where there is free space.
4. Read the summary every change returns. Fix every line marked PROBLEM before you finish:
    - cut-off content: make the box bigger, the text smaller, or show less
    - overlaps: move or resize (unless it should overlap)
    - template error or missing state key: fix the template, or build the automation that supplies the data
5. For a small fix use `edit_widget_template`; rewrite the whole template with `update_widget` only when most of it changes.
6. If an approach isn't working, `undo_changes` and start again. Never leave a broken widget on a screen.
7. Finish by telling the user in plain words what the screen now shows and where.
