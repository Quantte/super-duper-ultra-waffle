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
        with httpx.Client(base_url=server_url(server), timeout=30.0, headers=headers) as client:
            response = client.request(method, path, json=json_body)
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
