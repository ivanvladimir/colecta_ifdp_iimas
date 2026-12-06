# Deployment

## Docker Compose

```bash
cp .env.example .env    # set ENVIRONMENT=production and a SECRET_KEY
docker compose up --build -d
docker compose exec colecta python -m colecta.main create-admin
```

The app listens on port 9000. Compose keeps:

- the database and recordings in the `colecta-data` volume (`/app/data`),
- logs in `./logs`,
- `config.toml` mounted read-only.

## Checklist

- `ENVIRONMENT=production` and a strong `SECRET_KEY` (the app refuses to start otherwise).
- Serve behind an HTTPS reverse proxy and set `FORCE_HTTPS=true`. Recording in the browser needs HTTPS (or `localhost`).
- Back up the data volume: it holds both the SQLite database and the audio files.
- Health checks: `GET /api/v1/health` (liveness) and `GET /api/v1/ready` (database reachable).

## Migrations

A fresh database is created and stamped at the newest migration on start. After upgrading to a version with new migrations:

```bash
uv run alembic upgrade head
```
