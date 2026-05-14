import os
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from secretstore_cli.client import (
    fetch_secrets,
    list_environments,
    list_projects,
    list_repositories,
    request_json,
    save_config,
    sync_environment,
    write_secrets,
)
from secretstore_cli.docker_compose import inject_compose
from secretstore_cli.envfile import parse_env, render_env

app = typer.Typer(
    no_args_is_help=True,
    help=(
        "SecretStore CLI. Export secrets, inject them into commands, import dotenv files, "
        "and sync environments from your terminal."
    ),
)
console = Console()


RepoOption = Annotated[
    str | None,
    typer.Option(
        "--repo", "-r", help="Optional repo slug. Uses legacy project env routes when omitted."
    ),
]


@app.command(help="Log in with email/password and save the server URL plus access token locally.")
def login(
    server: Annotated[
        str,
        typer.Option(
            help="SecretStore API URL, for example https://secret.example.com/api.",
        ),
    ],
    email: Annotated[str, typer.Option(prompt=True, help="Account email.")],
    password: Annotated[
        str,
        typer.Option(prompt=True, hide_input=True, help="Account password."),
    ],
) -> None:
    token_response = request_json(
        "POST",
        "/auth/login",
        server=server,
        json_body={"email": email, "password": password},
    )
    save_config({"server": server.rstrip("/"), "token": token_response["access_token"]})
    console.print("Logged in.")


@app.command(
    "export",
    help="Print an environment as dotenv text, or write it to a file with --out.",
)
def export_env(
    project: Annotated[str, typer.Option("--project", "-p", help="Project slug or name.")],
    env: Annotated[str, typer.Option("--env", "-e", help="Environment slug.")],
    repo: RepoOption = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", "-o", help="Optional output file. Prints to stdout when omitted."),
    ] = None,
    server: Annotated[
        str | None,
        typer.Option(help="Override saved server URL or SECRETSTORE_URL."),
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(help="Override saved token or SECRETSTORE_TOKEN."),
    ] = None,
) -> None:
    secrets = fetch_secrets(project, env, server, token, repo=repo)
    rendered = render_env(secrets)
    if out is None:
        console.print(rendered, end="")
    else:
        out.write_text(rendered)
        console.print(f"Wrote {len(secrets)} secrets to {out}.")


@app.command("projects", help="List projects available to the current token.")
def projects(
    server: Annotated[
        str | None,
        typer.Option(help="Override saved server URL or SECRETSTORE_URL."),
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(help="Override saved token or SECRETSTORE_TOKEN."),
    ] = None,
) -> None:
    rows = list_projects(server, token)
    for row in rows:
        console.print(f"{row['slug']}\t{row['role']}\t{row['name']}")


@app.command("repos", help="List repos for a project.")
def repos(
    project: Annotated[str, typer.Option("--project", "-p", help="Project slug or name.")],
    server: Annotated[
        str | None,
        typer.Option(help="Override saved server URL or SECRETSTORE_URL."),
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(help="Override saved token or SECRETSTORE_TOKEN."),
    ] = None,
) -> None:
    rows = list_repositories(project, server, token)
    for row in rows:
        console.print(f"{row['slug']}\t{row['name']}")


@app.command("envs", help="List environments for a project or for one repo with --repo.")
def envs(
    project: Annotated[str, typer.Option("--project", "-p", help="Project slug or name.")],
    repo: RepoOption = None,
    server: Annotated[
        str | None,
        typer.Option(help="Override saved server URL or SECRETSTORE_URL."),
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(help="Override saved token or SECRETSTORE_TOKEN."),
    ] = None,
) -> None:
    rows = list_environments(project, server, token, repo=repo)
    for row in rows:
        console.print(f"{row['slug']}\t{row['name']}")


@app.command(
    "import",
    help="Parse a dotenv file and bulk write its keys into a project environment.",
)
def import_env(
    project: Annotated[str, typer.Option("--project", "-p", help="Project slug or name.")],
    env: Annotated[str, typer.Option("--env", "-e", help="Environment slug.")],
    file: Annotated[Path, typer.Option("--file", "-f", help="Path to a dotenv file.")],
    repo: RepoOption = None,
    message: Annotated[
        str,
        typer.Option("--message", "-m", help="Commit message for the import."),
    ] = "import dotenv from cli",
    server: Annotated[
        str | None,
        typer.Option(help="Override saved server URL or SECRETSTORE_URL."),
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(help="Override saved token or SECRETSTORE_TOKEN."),
    ] = None,
) -> None:
    values = parse_env(file.read_text())
    if not values:
        raise typer.BadParameter("No dotenv values found.")
    changed = write_secrets(project, env, values, message, server, token, repo=repo)
    target = f"{project}/{repo}/{env}" if repo else f"{project}/{env}"
    console.print(f"Imported {len(changed)} changed secrets into {target}.")


@app.command(
    "sync",
    help="Promote secrets from one environment into another and create a commit.",
)
def sync(
    project: Annotated[str, typer.Option("--project", "-p", help="Project slug or name.")],
    source: Annotated[str, typer.Option("--source", "-s", help="Source environment slug.")],
    target: Annotated[str, typer.Option("--target", "-t", help="Target environment slug.")],
    repo: RepoOption = None,
    mode: Annotated[
        str,
        typer.Option(
            "--mode",
            help=(
                "Sync mode: missing copies only missing target keys; changed copies missing "
                "and different values; all writes every source key."
            ),
        ),
    ] = "changed",
    message: Annotated[
        str | None,
        typer.Option("--message", "-m", help="Optional commit message."),
    ] = None,
    server: Annotated[
        str | None,
        typer.Option(help="Override saved server URL or SECRETSTORE_URL."),
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(help="Override saved token or SECRETSTORE_TOKEN."),
    ] = None,
) -> None:
    if mode not in {"missing", "changed", "all"}:
        raise typer.BadParameter("--mode must be missing, changed, or all.")
    commit = sync_environment(project, source, target, mode, message, server, token, repo=repo)
    prefix = f"{repo}:" if repo else ""
    console.print(
        f"Synced {prefix}{source} -> {prefix}{target}: "
        f"{commit['short_id']} ({len(commit['changed_keys'])} keys)."
    )


@app.command(
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    help="Run a command with secrets injected into its process environment.",
)
def run(
    ctx: typer.Context,
    project: Annotated[str, typer.Option("--project", "-p", help="Project slug or name.")],
    env: Annotated[str, typer.Option("--env", "-e", help="Environment slug.")] = "dev",
    repo: RepoOption = None,
    server: Annotated[
        str | None,
        typer.Option(help="Override saved server URL or SECRETSTORE_URL."),
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(help="Override saved token or SECRETSTORE_TOKEN."),
    ] = None,
) -> None:
    command = list(ctx.args)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise typer.BadParameter("Provide a command after `--`.")

    secrets = fetch_secrets(project, env, server, token, repo=repo)
    process_env = os.environ.copy()
    process_env.update(secrets)
    os.execvpe(command[0], command, process_env)


@app.command(
    "docker-inject",
    help="Fill blank docker-compose environment values from SecretStore secrets.",
)
def docker_inject(
    project: Annotated[str, typer.Option("--project", "-p", help="Project slug or name.")],
    env: Annotated[str, typer.Option("--env", "-e", help="Environment slug.")],
    repo: RepoOption = None,
    compose: Annotated[
        Path,
        typer.Option("--compose", "-f", help="docker-compose.yml file to read."),
    ] = Path("docker-compose.yml"),
    out: Annotated[
        Path | None,
        typer.Option("--out", "-o", help="Optional output file. Prints to stdout when omitted."),
    ] = None,
    server: Annotated[
        str | None,
        typer.Option(help="Override saved server URL or SECRETSTORE_URL."),
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(help="Override saved token or SECRETSTORE_TOKEN."),
    ] = None,
) -> None:
    secrets = fetch_secrets(project, env, server, token, repo=repo)
    rendered = inject_compose(compose, secrets)
    if out is None:
        console.print(rendered, end="")
    else:
        out.write_text(rendered)
        console.print(f"Wrote injected compose file to {out}.")


def main() -> None:
    app()
