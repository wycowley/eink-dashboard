# Backend

See [docs/BACKEND.md](../docs/BACKEND.md) for layout and import rules.

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/uvicorn app.main:app --reload   # API at http://localhost:8000/api/health
.venv/bin/pytest
```

Data lives in `./data/dashboard.db` (override with `EINK_DATA_DIR`).
Schema changes: add the next numbered file to `app/db/migrations/`; never edit a shipped one.
