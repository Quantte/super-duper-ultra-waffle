from pathlib import Path

import click
import httpx
import pytest

from app.cli.client import request_json
from app.cli.docker_compose import inject_compose
from app.cli.envfile import render_env


def test_render_env_quotes_values() -> None:
    assert render_env({"PLAIN": "abc", "WITH_SPACE": "hello world"}) == (
        'PLAIN=abc\nWITH_SPACE="hello world"\n'
    )


def test_inject_compose_only_fills_blank_environment_values(tmp_path: Path) -> None:
    compose = tmp_path / "docker-compose.yml"
    compose.write_text(
        """
services:
  api:
    image: example/api
    environment:
      DATABASE_URL:
      LOG_LEVEL: info
  worker:
    image: example/worker
    environment:
      - DATABASE_URL=
      - API_KEY
      - LOG_LEVEL=debug
  untouched:
    image: example/untouched
"""
    )

    rendered = inject_compose(
        compose,
        {"DATABASE_URL": "postgres://db", "API_KEY": "from-server", "LOG_LEVEL": "trace"},
    )

    assert "DATABASE_URL: postgres://db" in rendered
    assert "LOG_LEVEL: info" in rendered
    assert "- DATABASE_URL=postgres://db" in rendered
    assert "- API_KEY=from-server" in rendered
    assert "- LOG_LEVEL=debug" in rendered
    assert "untouched:\n    image: example/untouched\n" in rendered


def test_request_json_raises_click_exception_for_api_errors() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Project not found"})

    transport = httpx.MockTransport(handler)
    original_client = httpx.Client

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            httpx,
            "Client",
            lambda **kwargs: original_client(
                base_url=kwargs.get("base_url", "http://test"),
                headers=kwargs.get("headers"),
                timeout=kwargs.get("timeout"),
                transport=transport,
            ),
        )
        with pytest.raises(click.ClickException, match="404: Project not found"):
            request_json(
                "GET", "/projects/missing/environments/dev/secrets", server="http://test", token="x"
            )


def test_request_json_raises_click_exception_for_network_errors() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("blocked")

    transport = httpx.MockTransport(handler)
    original_client = httpx.Client

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            httpx,
            "Client",
            lambda **kwargs: original_client(
                base_url=kwargs.get("base_url", "http://test"),
                headers=kwargs.get("headers"),
                timeout=kwargs.get("timeout"),
                transport=transport,
            ),
        )
        with pytest.raises(click.ClickException, match="Could not reach SecretStore server"):
            request_json(
                "GET", "/projects/missing/environments/dev/secrets", server="http://test", token="x"
            )
