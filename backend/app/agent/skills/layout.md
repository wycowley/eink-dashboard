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
- Text is Plus Jakarta Sans.
- Put CSS in a `<style>` block. It only affects this widget, so short class names are fine.
- Make the outer element fill its box: `height: 100%`. Content that doesn't fit is cut off.
- Missing state renders as nothing. Guard with `{% if w %} ... {% else %}No data yet{% endif %}` so the widget never looks broken.
- Round numbers: `{{ w.temperature | round | int }}`.
- For icons, draw simple inline SVG with thick black strokes (`stroke-width` 3 or more on a 64-unit viewBox).

## House style: outlined cards

Every widget uses the same card look so screens feel like one design. Don't invent another style.

- The card is the outer element: `border: 3px solid #000; border-radius: 16px; padding: 16px 20px; height: 100%`, white background. No other borders, fills or radii on the card.
- A label at the top names the widget: 18px, bold, uppercase, `letter-spacing: 1.5px`. Keep it to one or two words ("Calendar", "Provo"). Very small widgets (under ~120px tall) may skip it.
- Below the label, the content fills the rest of the card.
- Text is Plus Jakarta Sans. Don't use the title font in widgets.
- Inside a card, separate list rows with `2px solid #aaa` lines, never boxes inside boxes. Small square markers (checkboxes, bullets) get `border-radius: 4px`.
- Nothing ever touches the card border; the padding is the only margin.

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
    .small {
        font-size: 22px;
        margin-top: 8px;
    }
</style>
<div class="card">
    <div class="label">Provo</div>
    <div class="body">
        {% if w %}
        <div class="big">{{ w.temperature | round | int }}°</div>
        <div class="small">{{ w.description }}</div>
        {% else %}
        <div class="small">No weather yet</div>
        {% endif %}
    </div>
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
- `when` shows a placement only while a state condition holds, e.g. `{"key": "weather.rain", "op": "truthy"}`. Ops: `exists`, `truthy`, `eq`, `ne`, `gt`, `lt`, `within`, `older_than`. A hidden placement leaves its space empty.
- `path` reaches into the value, dot-separated, numbers index lists: `{"key": "gmail.inbox", "path": "messages.0.unread", "op": "truthy"}`.
- `within` / `older_than` read the value as a time (ISO 8601 or unix seconds) and take a duration (`5m`, `2h`, `1d`, `1w`) measured back from now, e.g. "an email arrived in the last 5 minutes": `{"key": "gmail.inbox", "path": "messages.0.date", "op": "within", "value": "5m"}`. Conditions are rechecked every minute, so these turn off on their own. The value only updates when its automation runs, so poll often enough for the window.

## Screens

- The highest-`priority` screen is home: what the display shows normally (time, weather, the day at a glance).
- Other screens are often for one purpose each (upcoming calendar, an email summary). People flip through them with a knob or the web app, in `priority` order, highest first.
- `rules.when` (a state condition) makes a screen take over the display while it holds, e.g. a "leave now" screen or a new-email screen with `within`. Most screens have no trigger. If several are triggered, the highest `priority` wins.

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
