# Configuration

Colecta reads settings from two independent places.

## `.env` (app settings)

Copy `.env.example` to `.env`. Read by `colecta/core/config.py` (pydantic-settings).

| Variable | Default | Notes |
|----------|---------|-------|
| `ENVIRONMENT` | `local` | `local`, `staging` or `production`. Anything but `local` requires a real `SECRET_KEY`. |
| `SECRET_KEY` | dev default | JWT signing key. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `SQLITE_URI` | `./sql_app.db` | SQLite database file. |
| `FORCE_HTTPS` | `false` | Set to `true` behind an HTTPS proxy. |
| `CONTACT_EMAIL` | unset | Help and data-rights (ARCO) contact shown in the footer. The privacy notices point to it, so set it in production. |
| `CONTACT_NAME` | unset | Optional name shown next to the contact email. |

Other settings (token lifetimes, admin mount path, recording size limit, ...) live in `colecta/core/config.py` and can be overridden by environment variables of the same name.

## `config.toml` (CLI options)

Options for the CLI commands: logging and server host/port.

```toml
[colecta]
logging_json = "False"
logging_level = "info"   # debug, info, warning, error, critical
logging_file = "logs/colecta.log"

[colecta.server]
logging_file = "logs/colecta.server.log"
port = 9000
host = "0.0.0.0"
```

Each option can also be given as a flag or a `COLECTA_*` environment variable.

## CLI

```bash
uv run python -m colecta.main <command> [--help]
```

| Command | What it does |
|---------|--------------|
| `server` | Run the web server (`--host`, `--port`, `--reload`, `--workers`). |
| `create-user` | Create a user interactively. |
| `create-admin` | Promote an existing user to admin, or create a new admin. |
| `create-batch-users PREFIX COUNT` | Create `PREFIX1..PREFIXCOUNT` anonymous recorders with random passwords; credentials go to `batch_users.csv` (`--output` to change). |
| `audit-admin-users` | List users with admin access. |
