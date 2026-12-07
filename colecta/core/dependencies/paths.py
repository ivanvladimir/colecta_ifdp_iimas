from dataclasses import dataclass
from pathlib import Path

import jinja2
from fastapi.templating import Jinja2Templates
from jinja2.sandbox import SandboxedEnvironment

from ..config import get_settings

settings = get_settings()


def _sandboxed_templates(directory: str | Path | list[str | Path]) -> Jinja2Templates:
    """Jinja2Templates backed by a SandboxedEnvironment."""
    env = SandboxedEnvironment(
        loader=jinja2.FileSystemLoader(directory),
        autoescape=jinja2.select_autoescape(),
    )
    # The footer shows this as the help / data-rights contact the privacy notices promise.
    env.globals.update(
        contact_email=settings.CONTACT_EMAIL, contact_name=settings.CONTACT_NAME
    )
    return Jinja2Templates(env=env)


@dataclass(frozen=True)
class RuntimeContext:
    content_dir: Path
    templates_front: Jinja2Templates
    templates_api: Jinja2Templates


default_runtime_context = RuntimeContext(
    content_dir=settings.CONTENT_DIR_PATH,
    templates_front=_sandboxed_templates(settings.TEMPLATES_FRONT_PATH),
    templates_api=_sandboxed_templates(settings.TEMPLATES_API_PATH),
)


def get_default_context() -> RuntimeContext:
    return default_runtime_context
