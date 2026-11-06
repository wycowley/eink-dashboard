# Frontend

Angular 22 (standalone components, signals, zoneless, no SSR). Needs Node `^22.22.3 || ^24.15.0 || >=26`.

```bash
npm install
npm start          # ng serve → http://localhost:5173 (proxies /api, see below)
npm test           # unit tests (Vitest)
npm run build      # static files in dist/frontend/browser
```

In dev, `ng serve` proxies `/api` to the backend using [proxy.conf.json](proxy.conf.json) (currently `http://localhost:8001`; change it there). In production the backend serves the built files itself, so the app always calls same-origin `/api`.

## Routes

- `/`: the user-facing app (empty for now).
- `/admin`: a developer debug page, lazy-loaded. Live tables of state, automations, tools, connections and namespaces (click a row for its raw JSON, auto-refreshes every 3s), plus a request console for sending any request to `/api`. Table buttons such as "Run now", "Test…" and "Edit" fill the console in for you. The page keeps nothing between reloads.

## Layout

```
src/
  styles.css             design tokens (light/dark) + shared primitives: tables, buttons, badges, inputs
  app/
    app.config.ts        router + HttpClient with the error interceptor
    app.routes.ts        '' → features/home, 'admin' → features/admin (lazy)
    core/                app-wide, no UI
      api/               ApiClient (the only code that uses HttpClient), ApiError, error interceptor
      models/            TypeScript mirrors of backend/app/models/
      services/          one per backend resource: AutomationsApi, ToolsApi, StateApi, ...
    shared/              dumb, reusable UI (Badge, JsonView) + Clock and the ago() formatter
    features/
      home/
      admin/
        admin.ts         page shell (header, tabs, console)
        admin-store.ts   page state as signals; provided by the Admin component, so it's per-visit
        tabs/            one component per tab, plus format.ts helpers
        console/         RequestConsole + RawRequest
```

## Layering rules

- Dependencies point one way: **components → feature store → `core/services` → `ApiClient` → `HttpClient`**. `core/models` can be imported anywhere.
- Components never inject `HttpClient` or `ApiClient`, and never build `/api/...` URLs. Add a method to the resource's service in `core/services` instead.
- Services return `Observable`s (RxJS stays in the HTTP layer). What templates read is held in **signals**, usually in a feature store.
- Templates only display values. Anything derived for display (formatted times, labels, tones) is computed in a `computed()` view model in the component, not with pipes or method calls in the template. Time-relative text reads `Clock.now()` inside that computed so it updates every second.
- Typed calls fail with an `ApiError` (status + FastAPI `detail`), mapped once in `error-interceptor.ts`.
- `features/` don't import from each other. Anything two features need moves to `shared/` (UI) or `core/` (data).
- The one exception is `features/admin/console/raw-request.ts`: a debugging tool that needs untyped requests and error responses as data, so it uses `ApiClient.raw()`. Keep it inside the admin feature.
- File naming follows the current Angular style guide: no type suffix for components (`admin.ts`, class `Admin`), a hyphenated type for everything else (`admin-store.ts`, `error-interceptor.ts`). Services in `core/services` are named for the API they wrap (`automations-api.ts`, class `AutomationsApi`).
- Models are hand-written to match the Pydantic models. If they start drifting, generate them from FastAPI's OpenAPI schema (`/openapi.json`) instead.
