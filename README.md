# colecta_ifdp_iimas

Webapp para recolectar datos de voz.

FastAPI + SQLite (SQLAlchemy/Alembic) + Jinja/HTMX/Alpine + Tailwind/DaisyUI, managed with [uv](https://docs.astral.sh/uv/).
It uses the same base setup as [chatvoice](https://github.com/ivanvladimir/chatvoice): users, JWT login, profile, admin panel, health checks, markdown pages and the CLI.

## Quick start

```bash
uv sync
cp .env.example .env
uv run python -m colecta.main create-admin
uv run python -m colecta.main server
```

Open <http://localhost:9000>. Admin panel at `/admin`, API docs at `/docs` (local only).

With Docker: `docker compose up --build`.

## CLI

`uv run python -m colecta.main <command>`: `server`, `create-user`, `create-admin`,
`create-batch-users PREFIX COUNT`, `audit-admin-users`.
Options come from flags, `COLECTA_*` env vars or `config.toml`.

## Layout

```
colecta/
├── core/        # config, DB, security (JWT), logging, app setup
├── api/         # /api/v1: auth, profile, home, health
├── front/       # page routes and Jinja templates
├── admin/       # starlette-admin panel
├── models/ schemas/ crud/   # User, Project, ProjectText, Recording
├── content/     # markdown pages (main_notlogged: the public home)
└── main.py      # CLI entry point
alembic/         # migrations
tests/
```

## Development

```bash
uv run pytest
uv run ruff check colecta tests
uv run alembic revision --autogenerate -m "..."   # after changing models
```

## License

[GNU GPL v3](LICENSE).
