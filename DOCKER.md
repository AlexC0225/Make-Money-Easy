# Docker Usage

## Start frontend and backend

```bash
docker compose up --build
```

After startup:

- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000`
- Backend health check: `http://localhost:8000/health`

### Local research schedule

The scheduler archives three public Taiwan market reports at 21:30 Taipei time. In local personal mode it checks the feeds again at 21:40 and builds the [daily selection and validation](docs/selection.md). The API and scheduler share the mounted `data/research_archive/` directory. The local Google Sheets task at 22:00 is separate. None of these jobs calls ChatGPT.

Check `docker compose logs --tail=100 scheduler` and run `python -m scripts.selection CCC` from the project directory. Use `--refresh` to update public sources or `--validate` to rerun using saved reports. Keep the local database, private snapshots, archives and credential volumes when recreating services.

## Run in background

```bash
docker compose up --build -d
```

## Stop services

```bash
docker compose down
```

## Notes

- The frontend runs with Vite dev server inside Docker.
- The backend runs with FastAPI + Uvicorn inside Docker.
- Published ports bind to the local computer only. Open the app through the frontend at `http://127.0.0.1:5173`. See [personal mode](docs/local-mode.md) before changing deployment settings.
- Source code is mounted for hot reload. The frontend only mounts its own directory. Backend and frontend share the server-side proxy credential in the `local_proxy` volume.
- Local development can keep using SQLite through `.env` with `MME_DATABASE_URL=sqlite:///./data/app.db`.
- Docker uses a dedicated PostgreSQL container with `MME_DATABASE_URL=postgresql+psycopg://mme:mme@postgres:5432/mme`.
- Docker mounts local `./data` to `/app/data` for job logs and the private personal snapshot. The build context excludes local data. The database volume and its backups do not include `data/private`.
- PostgreSQL data is stored in the named Docker volume `postgres_data`.
