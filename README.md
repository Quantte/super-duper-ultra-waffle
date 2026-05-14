# SecretStore CLI

Standalone command-line client for a SecretStore server.

This branch intentionally contains only the CLI package. The full backend/frontend app lives on
`main`.

## Install

From this repo:

```bash
rtk sh scripts/install-cli
```

Or for repo-local use:

```bash
rtk sh scripts/secretstore --help
```

## Configure

Log in once:

```bash
secretstore login \
  --server https://secret.example.com/api \
  --email you@example.com \
  --password your-password
```

The CLI stores config in `~/.config/secretstore/config.json` with `0600` permissions.

You can also avoid saved config:

```bash
SECRETSTORE_URL=https://secret.example.com/api SECRETSTORE_TOKEN=... secretstore projects
```

## Commands

```bash
secretstore projects
secretstore repos --project my-app
secretstore envs --project my-app
secretstore envs --project my-app --repo backend
secretstore export --project my-app --env prod --out .env
secretstore export --project my-app --repo backend --env prod --out .env
secretstore import --project my-app --env dev --file .env
secretstore import --project my-app --repo backend --env dev --file .env
secretstore sync --project my-app --source dev --target prod
secretstore sync --project my-app --repo backend --source dev --target prod
secretstore run --project my-app --env prod -- python app.py
secretstore run --project my-app --repo backend --env prod -- python app.py
secretstore docker-inject --project my-app --env prod --compose docker-compose.yml --out docker-compose.secrets.yml
secretstore docker-inject --project my-app --repo backend --env prod --compose docker-compose.yml --out docker-compose.secrets.yml
```

Run any command with `--help` for option descriptions:

```bash
secretstore sync --help
```
