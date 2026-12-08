# Frontend

Angular 22 (standalone components, signals, zoneless, no SSR). Needs Node `^22.22.3 || ^24.15.0 || >=26`.

```bash
npm install
npm start          # ng serve → http://localhost:5173 (proxies /api, see below)
npm test           # unit tests (Vitest)
npm run build      # static files in dist/frontend/browser
```

In dev, `ng serve` proxies `/api` and `/render` to the backend using [proxy.conf.json](proxy.conf.json) (currently `http://localhost:8000`; change it there).

## Routes

- `/`: the user-facing app: the display preview, the prompt, and a panel per navbar section (agent, screens, widgets, state, automations, tools, connections). "Edit layout" (on the preview or a screen row) swaps the preview for the layout editor and opens the widget catalog beside it. At 720px and below (`MOBILE_QUERY` in home.ts) it shows one view at a time, picked from a bottom tab bar (Agent, Display, Connections, More), opens on the agent, and hides layout editing.
- `/admin`: a developer debug page, lazy-loaded. Live tables of state, automations, tools, connections and namespaces (click a row for its raw JSON, auto-refreshes every 3s), plus a request console for sending any request to `/api`.

## Layout

```
src/
  styles.css             app-wide design tokens (light/dark) and a small reset; nothing admin-specific
  app/
    app.config.ts        router + HttpClient with the error interceptor
    app.routes.ts        '' → features/home, 'admin' → features/admin (lazy)
    core/                app-wide, no UI
      api/               ApiClient (the only code that uses HttpClient), ApiError, error interceptor
      models/            TypeScript mirrors of backend/app/models/
      services/          one per backend resource: AutomationsApi, ToolsApi, StateApi, ...
    shared/              dumb, reusable UI (Badge, JsonView, screen-preview/, widget-frame/) + Clock and time/name formatters
    features/
      home/              home.ts/.html/.css: layout shell (navbar, open panel, preview, prompt)
        display-store.ts what the display shows (status, poll, pin); provided by Home, shared by every section
        navbar/
        panel.css        styles shared by the list panels
        screens-panel/   the panel + screens-store.ts, provided by the panel so it lives while it's open
        state-panel/, automations-panel/, tools-panel/   one panel + its store each, like screens-panel
        widgets-panel/   the widget catalog; drag a widget onto the preview or the editor
        screen-editor/   the layout editor in the stage + layout-store.ts (catalog and the screen being edited), provided by Home
        agent-panel/     the streamed conversation + agent-store.ts, provided by Home since the prompt is always there
        settings/        full-screen page behind the profile button: quiet hours, usage & cost, activity (run log); one folder + store per section, section.css shared
      admin/
        admin.ts         page shell (header, tabs, console)
        admin-theme.css  admin's own palette + primitives (tables, buttons, badges, inputs), scoped to app-admin
        admin-store.ts   page state as signals; provided by the Admin component, so it's per-visit
        tabs/            one component per tab, plus format.ts helpers
        console/         RequestConsole + RawRequest
```

## Layering rules

- Stores are per domain, not per page. A section's store lives in its folder and is provided by its component; it calls `DisplayStore.refresh()` when it changes what's showing. The exception is a store the page itself needs while the panel is closed (the agent's, behind the prompt; the layout store, since the editor sits in the stage), which Home provides. Don't grow one store for the whole page.
- Dependencies point one way: **components → feature store → `core/services` → `ApiClient` → `HttpClient`**. `ApiClient.stream()` uses `fetch` for server-sent events, which HttpClient can't read as they arrive. `core/models` can be imported anywhere.
- Components never inject `HttpClient` or `ApiClient`, and never build `/api/...` URLs. Add a method to the resource's service in `core/services` instead.
- Services return `Observable`s (RxJS stays in the HTTP layer). What templates read is held in **signals**, usually in a feature store.
- Templates only display values. Anything derived for display (formatted times, labels, tones) is computed in a `computed()` view model in the component, not with pipes or method calls in the template. Time-relative text reads `Clock.now()` inside that computed so it updates every second.
- Typed calls fail with an `ApiError` (status + FastAPI `detail`), mapped once in `error-interceptor.ts`.
- `features/` don't import from each other. Anything two features need moves to `shared/` (UI) or `core/` (data).
- Exception: `features/admin/console/raw-request.ts` uses `ApiClient.raw()`. Keep it inside the admin feature.
- New components get their own folder holding `name.ts`, `name.html` and `name.css` (`templateUrl` / `styleUrl`), not inline templates or styles. Older admin and shared components are still inline.
- File naming follows the current Angular style guide: no type suffix for components (`admin.ts`, class `Admin`), a hyphenated type for everything else (`admin-store.ts`, `error-interceptor.ts`). Services in `core/services` are named for the API they wrap (`automations-api.ts`, class `AutomationsApi`).
- Models are hand-written to match the Pydantic models. If they start drifting, generate them from FastAPI's OpenAPI schema (`/openapi.json`) instead.
