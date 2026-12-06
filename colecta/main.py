from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import cyclopts
from rich import print

from .core.logger import get_logger, setup_logging

# Default configuration values
COLECTA_CONFIG_PATH = Path("config.toml")
COLECTA_LOG_FILE = "logs/colecta.log"
COLECTA_LOG_LEVEL: Literal["error"] = "error"
COLECTA_HOST = "0.0.0.0"
COLECTA_PORT = 9000
COLECTA_RELOAD = False
COLECTA_WORKERS = 1

LogLevel = Literal["critical", "error", "warning", "info", "debug", "trace"]


@cyclopts.Parameter(name="*")
@dataclass
class Logging:
    """Logging options every command shares (flags and config keys stay flat)."""

    logging_json: bool = False
    logging_level: LogLevel = COLECTA_LOG_LEVEL
    logging_file: str = COLECTA_LOG_FILE

    def setup(self) -> None:
        setup_logging(
            json_output=self.logging_json,
            log_file=self.logging_file,
            log_level=self.logging_level,
        )


cli = cyclopts.App(
    name="colecta",
    help="CLI for the colecta web app.",
)


@cli.command
def server(
    host: str = COLECTA_HOST,
    port: int = COLECTA_PORT,
    reload: bool = COLECTA_RELOAD,
    workers: int = COLECTA_WORKERS,
    *,
    log_opts: Logging = Logging(),
) -> None:
    """Run the web server."""
    log_opts.setup()
    log = get_logger(__name__)

    import uvicorn

    log.info("Starting server")
    print("Running the [yellow]server[/].")
    uvicorn.run(
        "colecta.asgi:create_app",
        host=host,
        port=port,
        reload=reload,
        workers=workers,
        reload_dirs=["colecta/"],
        #                log_level=logging_level,
        factory=True,
    )
    log.info("Ending server")


@cli.command
def create_user(
    *,
    log_opts: Logging = Logging(),
) -> None:
    """Create user."""
    log_opts.setup()
    log = get_logger(__name__)
    from .utils.user import create_user

    print("About to create a [yellow]user[/].")
    username, role = create_user()
    if role:
        log.info(f"User '{username}' created successfully with role '{role}'.")
        print(f"[green]User '{username}' created successfully with role '{role}'.[/]")
    else:
        log.info(f"User '{username}' was not created.")
        print(f"[red]User '{username}' was not created.[/]")


@cli.command
def create_admin(
    *,
    log_opts: Logging = Logging(),
) -> None:
    """Give a user admin access: promote an existing user or create a new one."""
    log_opts.setup()
    log = get_logger(__name__)
    from .utils.user import create_admin_user

    print("About to create [yellow]admin user[/].")
    username, status = create_admin_user()
    if status:
        log.info(f"Admin '{username}' created successfully.")
        print(f"[green]Admin '{username}' created successfully.[/]")
    else:
        log.info(f"Admin '{username}' was not created.")
        print(f"[red]Admin '{username}' was not created.[/]")


@cli.command
def create_batch_users(
    prefix: str,
    count: int,
    output: Path = Path("batch_users.csv"),
    *,
    log_opts: Logging = Logging(),
) -> None:
    """Create a batch of anonymous users.

    Creates users ``<prefix>1`` .. ``<prefix><count>`` (name "Anonimo",
    email "<username>@anonimo.com", no institution/description, role "user",
    random password) and writes every username/password pair to OUTPUT as CSV.

    Parameters
    ----------
    prefix : str
        Lowercase letters/digits prepended to each user's number.
    count : int
        How many users to create, numbered 1..count.
    output : Path
        CSV file the credentials are written to.
    """
    log_opts.setup()
    log = get_logger(__name__)
    from .utils.user import create_batch_users

    print(
        f"About to create [yellow]{count}[/] users "
        f"'[cyan]{prefix}1[/]'..'[cyan]{prefix}{count}[/]'."
    )
    try:
        created, skipped, path = create_batch_users(prefix, count, output)
    except ValueError as e:
        log.error(f"Batch user creation failed: {e}")
        print(f"[red]{e}[/]")
        return

    log.info(
        f"Batch users: {created} created, {skipped} skipped; credentials in {path}."
    )
    message = f"[green]{created} user(s) created[/]"
    if skipped:
        message += f", [yellow]{skipped} skipped (already existed)[/]"
    message += f". Credentials saved to [cyan]{path}[/]."
    print(message)


@cli.command
def audit_admin_users(
    *,
    log_opts: Logging = Logging(),
) -> None:
    """List the users with admin access (role=admin)."""
    log_opts.setup()
    from .utils.user import audit_admin_users

    audit_admin_users()


@cli.command
def create_tier(
    *,
    log_opts: Logging = Logging(),
) -> None:
    """Create a tier."""
    log_opts.setup()
    from .utils.user import create_tier

    print("About to create a [yellow]tier[/].")
    create_tier()


@cli.meta.default
def meta(
    *tokens: Annotated[str, cyclopts.Parameter(show=False, allow_leading_hyphen=True)],
    config: Path = COLECTA_CONFIG_PATH,
    root_keys: Annotated[
        list[str] | None,
        cyclopts.Parameter(
            converter=lambda type_, tokens: [
                k for t in tokens for k in t.value.split(".")
            ]
        ),
    ] = None,
) -> None:
    """Load configuration and run the app."""
    if root_keys is None:
        command_name = tokens[0] if tokens else None
        root_keys = ["colecta", command_name] if command_name else ["colecta"]

    # Build cascade: most specific -> least specific, always ending at ["colecta"]
    levels = [root_keys[:i] for i in range(len(root_keys), 0, -1)]

    toml_sources = [
        cyclopts.config.Toml(
            config,
            root_keys=level,
            search_parents=True,
            use_commands_as_keys=False,
            allow_unknown=True,
        )
        for level in levels
    ]

    cli.config = [
        cyclopts.config.Env("COLECTA_"),
        *toml_sources,
    ]
    cli(tokens)


if __name__ == "__main__":
    cli.meta()
