# E-Ink Dashboard

_Final project for CS-301R — Agent Engineering._

A self-hosted, agent-driven e-ink dashboard running on a Raspberry Pi with a 7.5" (800×480) monochrome display. Users open the local web app and describe what they want in plain English; an LLM agent builds the integrations, automations, and screen layouts automatically.

## How it works

- **Pipeline:** A FastAPI + SQLite backend serves an Angular web app on the LAN, built around `Tools → Automations → Dashboard state → Screens → E-ink` with `interval` and `on_change` triggers.
- **Agent:** A streaming conversational loop with loadable skills (`integrations`, `automations`, `layout`), per-turn change journaling/undo, and human-in-the-loop approval cards.
- **Integrations & security:** Built-in tools (weather, RSS, Gmail, LLM summaries, image dithering), remote MCP servers, and agent-written Python code tools run in a Monty sandbox with host allowlists, blind secret injection, and approvals. OAuth and MCP sign-in use PKCE through a static Firebase Hosting relay (`relay/`).
- **Display & hardware:** HTML/CSS + Jinja2 widgets render to 1-bit frames with Playwright/Chromium, pre-render in the background for fast screen switching via the rotary encoder or web app, and push over SPI using bounding-box partial refreshes.

To run your own, see [docs/SETUP.md](docs/SETUP.md).

## Repo layout

- [`backend/`](backend/README.md) — FastAPI server, agent, scheduler, sandbox, and SPI display driver
- [`frontend/`](frontend/README.md) — Angular web app and drag-and-drop screen editor
- [`relay/`](relay/README.md) — Static Firebase Hosting OAuth/MCP callback relay
