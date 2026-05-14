from pathlib import Path

import click
import httpx
import pytest
from typer.testing import CliRunner

from secretstore_cli.client import (
    fetch_secrets,
    list_environments,
    request_json,
    request_url,
    sync_environment,
    write_secrets,
)
from secretstore_cli.docker_compose import inject_compose
from secretstore_cli.envfile import parse_env, render_env
from secretstore_cli.main import app


def test_cli_help_describes_commands_and_options() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "Export secrets, inject them into commands" in result.output
    assert "Promote secrets from one environment" in result.output
    assert "repos" in result.output

    result = runner.invoke(app, ["sync", "--help"])

    assert result.exit_code == 0
    assert "Source environment slug" in result.output
    assert "Sync mode: missing copies only missing target" in result.output
    assert "all writes every source key" in result.output
    assert "--repo" in result.output


def test_render_env_quotes_values() -> None:
    assert render_env({"PLAIN": "abc", "WITH_SPACE": "hello world"}) == (
        'PLAIN=abc\nWITH_SPACE="hello world"\n'
    )


def test_parse_env_handles_quotes_exports_and_comments() -> None:
    assert parse_env(
        """
# comment
export API_KEY="one two"
DATABASE_URL=postgres://db
EMPTY=""
MULTILINE="hello\\nworld"
IGNORED
"""
    ) == {
        "API_KEY": "one two",
        "DATABASE_URL": "postgres://db",
        "EMPTY": "",
        "MULTILINE": "hello\nworld",
    }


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


def test_request_url_preserves_server_path_prefix() -> None:
    assert request_url("https://secret.example.com/api", "/auth/login") == (
        "https://secret.example.com/api/auth/login"
    )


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
                headers=kwargs.get("headers"),
                timeout=kwargs.get("timeout"),
                transport=transport,
            ),
        )
        with pytest.raises(click.ClickException, match="404: Project not found"):
            request_json(
                "GET", "/projects/missing/environments/dev/secrets", server="http://test", token="x"
            )


def test_write_secrets_posts_bulk_payload() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(201, json=[{"key": "API_KEY"}])

    transport = httpx.MockTransport(handler)
    original_client = httpx.Client

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            httpx,
            "Client",
            lambda **kwargs: original_client(
                headers=kwargs.get("headers"),
                timeout=kwargs.get("timeout"),
                transport=transport,
            ),
        )
        rows = write_secrets(
            "My Project",
            "local dev",
            {"API_KEY": "secret"},
            "cli import",
            server="http://test/api",
            token="x",
        )

    assert rows == [{"key": "API_KEY"}]
    assert requests[0].url.raw_path == (
        b"/api/projects/My%20Project/environments/local%20dev/secrets/bulk"
    )
    assert requests[0].headers["authorization"] == "Bearer x"
    assert requests[0].read() == (
        b'{"message":"cli import","secrets":[{"key":"API_KEY","value":"secret"}]}'
    )


def test_repo_scoped_cli_client_uses_repo_routes() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path.endswith("/secrets"):
            return httpx.Response(200, json=[{"key": "API_KEY", "value": "secret"}])
        if request.method == "GET":
            return httpx.Response(200, json=[{"slug": "prod", "name": "Production"}])
        if request.method == "PUT":
            return httpx.Response(201, json=[{"key": "API_KEY"}])
        return httpx.Response(200, json={"short_id": "abc12345", "changed_keys": ["API_KEY"]})

    transport = httpx.MockTransport(handler)
    original_client = httpx.Client

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            httpx,
            "Client",
            lambda **kwargs: original_client(
                headers=kwargs.get("headers"),
                timeout=kwargs.get("timeout"),
                transport=transport,
            ),
        )
        assert fetch_secrets("My Project", "local dev", "http://test", "x", repo="backend") == {
            "API_KEY": "secret"
        }
        assert list_environments("My Project", "http://test", "x", repo="backend") == [
            {"slug": "prod", "name": "Production"}
        ]
        assert write_secrets(
            "My Project",
            "local dev",
            {"API_KEY": "secret"},
            "cli import",
            "http://test",
            "x",
            repo="backend",
        ) == [{"key": "API_KEY"}]
        assert (
            sync_environment(
                "My Project",
                "local dev",
                "prod",
                "changed",
                "promote",
                "http://test",
                "x",
                repo="backend",
            )["short_id"]
            == "abc12345"
        )

    assert [request.url.raw_path for request in requests] == [
        b"/projects/My%20Project/repos/backend/environments/local%20dev/secrets",
        b"/projects/My%20Project/repos/backend/environments",
        b"/projects/My%20Project/repos/backend/environments/local%20dev/secrets/bulk",
        b"/projects/My%20Project/repos/backend/environments/local%20dev/sync/prod",
    ]


def test_sync_environment_posts_mode_and_message() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "short_id": "abc12345",
                "changed_keys": ["API_KEY"],
            },
        )

    transport = httpx.MockTransport(handler)
    original_client = httpx.Client

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            httpx,
            "Client",
            lambda **kwargs: original_client(
                headers=kwargs.get("headers"),
                timeout=kwargs.get("timeout"),
                transport=transport,
            ),
        )
        response = sync_environment(
            "app",
            "dev",
            "prod",
            "changed",
            "promote",
            server="http://test",
            token="x",
        )

    assert response["short_id"] == "abc12345"
    assert requests[0].url.path == "/projects/app/environments/dev/sync/prod"
    assert requests[0].read() == b'{"mode":"changed","message":"promote"}'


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
                headers=kwargs.get("headers"),
                timeout=kwargs.get("timeout"),
                transport=transport,
            ),
        )
        with pytest.raises(click.ClickException, match="Could not reach SecretStore server"):
            request_json(
                "GET", "/projects/missing/environments/dev/secrets", server="http://test", token="x"
            )
