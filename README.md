<p align="center">
  <img src="docs/assets/banner.svg" alt="Colecta: recolección de voz para lenguas con pocos recursos" width="100%">
</p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="https://fastapi.tiangolo.com/"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white"></a>
  <a href="https://htmx.org/"><img alt="HTMX" src="https://img.shields.io/badge/HTMX-3366CC?logo=htmx&logoColor=white"></a>
  <a href="https://www.sqlite.org/"><img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white"></a>
  <a href="https://docs.astral.sh/uv/"><img alt="uv" src="https://img.shields.io/badge/uv-managed-DE5FE9?logo=uv&logoColor=white"></a>
  <a href="https://docs.astral.sh/ruff/"><img alt="Ruff" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json"></a>
  <a href="LICENSE"><img alt="License: GPL v3" src="https://img.shields.io/badge/license-GPLv3-blue"></a>
</p>

**Colecta** is a web app for collecting read-speech recordings to build voice corpora for low-resource languages, such as Indigenous and other under-represented languages of Mexico.

*Webapp para recolectar datos de voz.*

## Features

- **Project-based**: managers create projects, upload texts (TXT, CSV or pasted) and choose who records and who reviews.
- **Record anywhere**: recorders read one text at a time from a laptop or phone, right in the browser.
- **Consent first**: recorders agree to take part before they can record in a project.
- **Human review**: every recording is approved or rejected, with comments; rejected texts get re-recorded.
- **Stable keys**: each text keeps an id from the CSV or a generated one, ready for export.
- **Accessible**: Spanish UI, large tap targets, plain language; targets WCAG 2.2 AA.

## Quick start

```bash
uv sync
cp .env.example .env
uv run python -m colecta.main create-admin
uv run python -m colecta.main server
```

Open <http://localhost:9000>. Admin panel at `/admin`, API docs at `/docs` (local only).

With Docker: `docker compose up --build`.

## Documentation

| Guide | Contents |
|-------|----------|
| [Usage](docs/usage.md) | Roles, the recording workflow, text formats |
| [Configuration](docs/configuration.md) | `.env`, `config.toml` and CLI commands |
| [Deployment](docs/deployment.md) | Docker Compose, production checklist, migrations |
| [Development](docs/development.md) | Stack, code layout, tests, migrations |
| [Product](PRODUCT.md) | Users, principles and accessibility goals |

## Acknowledgements

Built on the same base as [chatvoice](https://github.com/ivanvladimir/chatvoice): users, JWT login, profile, admin panel, health checks, markdown pages and the CLI.

## License

[GNU GPL v3](LICENSE).
