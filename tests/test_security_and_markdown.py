"""Security guards: production SECRET_KEY validation and markdown HTML sanitization."""

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from colecta.core.config import EnvironmentOption, Settings
from colecta.utils.markdown import markdown_page, render_markdown


def test_production_requires_non_default_secret_key():
    with pytest.raises(ValidationError):
        Settings(ENVIRONMENT=EnvironmentOption.PRODUCTION, _env_file=None)
    with pytest.raises(ValidationError):
        Settings(ENVIRONMENT=EnvironmentOption.STAGING, _env_file=None)
    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT=EnvironmentOption.LOCAL, SECRET_KEY="   ", _env_file=None
        )
    ok = Settings(
        ENVIRONMENT=EnvironmentOption.PRODUCTION,
        SECRET_KEY="a-real-random-secret-key-for-tests",
        _env_file=None,
    )
    assert ok.ENVIRONMENT == EnvironmentOption.PRODUCTION


def test_markdown_sanitizes_html_and_blocks_traversal(tmp_path):
    _, html = render_markdown(
        '# Hola\n\n<script>alert(1)</script><img src=x onerror="alert(2)">\n'
        '[link](javascript:alert(3)) [ok](https://example.org)\n'
    )
    assert "<script" not in html and "onerror" not in html and "javascript:" not in html
    assert "https://example.org" in html

    (tmp_path / "good.md").write_text("---\ntitle: Good\n---\nTexto\n", encoding="utf-8")
    (tmp_path.parent / "secret.md").write_text("secret", encoding="utf-8")
    _, body = markdown_page("good", tmp_path)
    assert "Texto" in body
    with pytest.raises(HTTPException) as exc:
        markdown_page("../secret", tmp_path)
    assert exc.value.status_code in (400, 404)
