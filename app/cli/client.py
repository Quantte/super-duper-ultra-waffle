import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

import click
import httpx
import typer

CONFIG_PATH = Path(
    os.environ.get("SECRETSTORE_CONFIG", "~/.config/secretstore/config.json")
).expanduser()


def load_config() -> dict[str, str]:
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text())


def save_config(config: dict[str, str]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(config, indent=2) + "\n")
    CONFIG_PATH.chmod(0o600)


def server_url(server: str | None = None) -> str:
    value = server or os.environ.get("SECRETSTORE_URL") or load_config().get("server")
    if not value:
        raise typer.BadParameter("Missing server. Pass --server or set SECRETSTORE_URL.")
    return value.rstrip("/")


def request_url(server: str | None, path: str) -> str:
    return f"{server_url(server)}/{path.lstrip('/')}"


def access_token(token: str | None = None) -> str:
    value = token or os.environ.get("SECRETSTORE_TOKEN") or load_config().get("token")
    if not value:
        raise typer.BadParameter("Missing token. Run `secretstore login` or set SECRETSTORE_TOKEN.")
    return value


def request_json(
    method: str,
    path: str,
    *,
    server: str | None = None,
    token: str | None = None,
    json_body: dict[str, Any] | None = None,
) -> Any:
    headers = {"Authorization": f"Bearer {access_token(token)}"} if path != "/auth/login" else {}
    try:
        with httpx.Client(timeout=30.0, headers=headers) as client:
            response = client.request(method, request_url(server, path), json=json_body)
    except httpx.RequestError as exc:
        raise click.ClickException(f"Could not reach SecretStore server: {exc}") from exc
    if response.status_code >= 400:
        try:
            body = response.json()
            detail = body.get("detail", response.text)
            if isinstance(detail, list):
                detail = "; ".join(
                    item.get("msg", str(item)) if isinstance(item, dict) else str(item)
                    for item in detail
                )
        except ValueError:
            detail = response.text
        raise click.ClickException(f"{response.status_code}: {detail}")
    if not response.content:
        return None
    return response.json()


def fetch_secrets(project: str, env: str, server: str | None, token: str | None) -> dict[str, str]:
    project_slug = quote(project, safe="")
    env_slug = quote(env, safe="")
    rows = request_json(
        "GET",
        f"/projects/{project_slug}/environments/{env_slug}/secrets",
        server=server,
        token=token,
    )
    return {row["key"]: row["value"] for row in rows}


def list_projects(server: str | None, token: str | None) -> list[dict[str, Any]]:
    return request_json("GET", "/projects", server=server, token=token)


def list_environments(project: str, server: str | None, token: str | None) -> list[dict[str, Any]]:
    project_slug = quote(project, safe="")
    return request_json(
        "GET",
        f"/projects/{project_slug}/environments",
        server=server,
        token=token,
    )


def write_secrets(
    project: str,
    env: str,
    secrets: dict[str, str],
    message: str | None,
    server: str | None,
    token: str | None,
) -> list[dict[str, Any]]:
    project_slug = quote(project, safe="")
    env_slug = quote(env, safe="")
    return request_json(
        "PUT",
        f"/projects/{project_slug}/environments/{env_slug}/secrets/bulk",
        server=server,
        token=token,
        json_body={
            "message": message,
            "secrets": [{"key": key, "value": value} for key, value in secrets.items()],
        },
    )


def sync_environment(
    project: str,
    source: str,
    target: str,
    mode: str,
    message: str | None,
    server: str | None,
    token: str | None,
) -> dict[str, Any]:
    project_slug = quote(project, safe="")
    source_slug = quote(source, safe="")
    target_slug = quote(target, safe="")
    return request_json(
        "POST",
        f"/projects/{project_slug}/environments/{source_slug}/sync/{target_slug}",
        server=server,
        token=token,
        json_body={"mode": mode, "message": message},
    )
