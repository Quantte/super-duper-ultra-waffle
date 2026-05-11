import os
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from app.cli.client import fetch_secrets, request_json, save_config
from app.cli.docker_compose import inject_compose
from app.cli.envfile import render_env

app = typer.Typer(no_args_is_help=True, help="SecretStore CLI")
console = Console()


@app.command()
def login(
    server: Annotated[str, typer.Option(help="SecretStore server URL")],
    email: Annotated[str, typer.Option(prompt=True)],
    password: Annotated[str, typer.Option(prompt=True, hide_input=True)],
) -> None:
    token_response = request_json(
        "POST",
        "/auth/login",
        server=server,
        json_body={"email": email, "password": password},
    )
    save_config({"server": server.rstrip("/"), "token": token_response["access_token"]})
    console.print("Logged in.")


@app.command("export")
def export_env(
    project: Annotated[str, typer.Option("--project", "-p")],
    env: Annotated[str, typer.Option("--env", "-e")],
    out: Annotated[Path | None, typer.Option("--out", "-o")] = None,
    server: Annotated[str | None, typer.Option()] = None,
    token: Annotated[str | None, typer.Option()] = None,
) -> None:
    secrets = fetch_secrets(project, env, server, token)
    rendered = render_env(secrets)
    if out is None:
        console.print(rendered, end="")
    else:
        out.write_text(rendered)
        console.print(f"Wrote {len(secrets)} secrets to {out}.")


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def run(
    ctx: typer.Context,
    project: Annotated[str, typer.Option("--project", "-p")],
    env: Annotated[str, typer.Option("--env", "-e")] = "dev",
    server: Annotated[str | None, typer.Option()] = None,
    token: Annotated[str | None, typer.Option()] = None,
) -> None:
    command = list(ctx.args)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise typer.BadParameter("Provide a command after `--`.")

    secrets = fetch_secrets(project, env, server, token)
    process_env = os.environ.copy()
    process_env.update(secrets)
    os.execvpe(command[0], command, process_env)


@app.command("docker-inject")
def docker_inject(
    project: Annotated[str, typer.Option("--project", "-p")],
    env: Annotated[str, typer.Option("--env", "-e")],
    compose: Annotated[Path, typer.Option("--compose", "-f")] = Path("docker-compose.yml"),
    out: Annotated[Path | None, typer.Option("--out", "-o")] = None,
    server: Annotated[str | None, typer.Option()] = None,
    token: Annotated[str | None, typer.Option()] = None,
) -> None:
    secrets = fetch_secrets(project, env, server, token)
    rendered = inject_compose(compose, secrets)
    if out is None:
        console.print(rendered, end="")
    else:
        out.write_text(rendered)
        console.print(f"Wrote injected compose file to {out}.")


def main() -> None:
    app()
