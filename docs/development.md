# Development

## Setup

```bash
uv sync
cp .env.example .env
uv run python -m colecta.main create-admin
uv run python -m colecta.main server --reload
```

Open <http://localhost:9000>. API docs are at `/docs` when `ENVIRONMENT=local`.

## Stack

- **Backend**: FastAPI, SQLAlchemy (async, SQLite via aiosqlite), Alembic, PyJWT.
- **Frontend**: server-rendered Jinja templates with HTMX and Alpine.js.
- **Styles**: Tailwind + DaisyUI, compiled on start by `fastapi-tailwind` from `colecta/resources/input.css` into `colecta/static/output.css`. Hand-written components go in `colecta/static/app.css`.
- **Admin**: starlette-admin at `/admin`.
- **CLI**: cyclopts (`colecta/main.py`).

## Layout

```
colecta/
├── core/        # config, DB, security (JWT), logging, app setup
├── api/v1/      # auth, profile, home, health, projects (HTMX endpoints)
├── front/       # page routes and Jinja templates
├── admin/       # starlette-admin panel
├── models/      # User, Project, ProjectMember, ProjectText, Recording
├── schemas/     # pydantic schemas
├── utils/       # text parsing, markdown pages, user management
├── content/     # markdown pages (main_notlogged: the public home)
├── resources/   # Tailwind input and theme
├── static/      # compiled CSS, fonts, icons, vendored JS
└── main.py      # CLI entry point
alembic/         # migrations
tests/
```

## Checks

```bash
uv run pytest
uv run ruff check colecta tests
uv run ruff format colecta tests
```

## Changing models

```bash
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

Review the generated migration before committing: SQLite can't alter most columns in place, so those changes need `op.batch_alter_table`.

## Product and design notes

See [`PRODUCT.md`](../PRODUCT.md) for users, principles and accessibility targets (WCAG 2.2 AA, Spanish UI, phones on weak connections).
