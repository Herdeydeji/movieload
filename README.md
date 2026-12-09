# MovieLoad

Two independent deployment units live side by side at the repository root.

## Layout
```
Movie_Agent/
  frontend/   React + Vite PWA (manifest, service worker, icons, .stitch design system)
  backend/    FastAPI service, scrapers, device ticket relay, tests, .env, legacy downloads/
  AGENTS.md   engineering invariants and source-development standard
```

## Run locally
```bash
cd frontend && npm run build
cd ../backend && python movie.py web
```
The API serves `../frontend/dist`, so the two folders ship together. The server
binds `0.0.0.0:8000`.

## Deploy
- **frontend/**: deploy `frontend/dist` to any static host. Use **HTTPS** —
  service workers and the install prompt require a secure context.
- **backend/**: deploy the whole folder with Python 3.11+, `httpx`, `playwright`,
  `beautifulsoup4`, FastAPI/uvicorn and `aria2c`. Keep `.env` private. Rebuild
  assets into `frontend/dist` alongside it.

## Tests
```bash
cd backend && python -m pytest -q
```

No movie files are written to `backend/downloads/` by the web app — downloads
are relayed to the user's device through short-lived in-memory tickets.
