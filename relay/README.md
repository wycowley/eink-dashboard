# OAuth relay

A static page on Firebase Hosting that is the registered `redirect_uri` for every OAuth provider and MCP server. It forwards the browser back to the Pi on the local network and does nothing else. Design and rules: [docs/AUTHENTICATION.md](../docs/AUTHENTICATION.md#oauth-relay).

- `public/relay.js`: the checks, as pure functions
- `public/main.js`: runs them on page load
- `firebase.json`: security headers

## Commands

```bash
npm test
```

One-time setup, with the Firebase CLI (`npm i -g firebase-tools`):

```bash
firebase login
firebase use --add
```

```bash
npm run serve
```

```bash
npm run deploy
```

`npm run serve` runs the Hosting emulator, which applies the headers in `firebase.json`.
