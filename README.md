# Das Caner

Compact Flask app for LUH mensa menus. It imports the Studentenwerk Hannover XML feed, stores meals in PostgreSQL, ranks meals by calories per euro (`Cnr`), tracks votes, supports German/English UI text, and can use an OpenRouter-compatible chat model for MPS scores, meal-name translation, and recommendations.

## Quick Start

```bash
git clone https://github.com/match-Misc/caner.git
cd caner
cp .env.docker.example .env
docker compose up --build
```

Open `http://localhost:30823`.

Use `http://localhost:30823/?theme=dark` to open directly in dark mode, or append
`&theme=dark` to a URL that already has query parameters.

## Development

Use Docker for app runs, checks, tests, and deployment verification.

```bash
docker compose build caner
docker compose run --rm --no-deps caner uvx ruff check .
docker compose run --rm --no-deps caner uvx djlint templates --profile=jinja --ignore=H021,H006,H030,H031
docker compose run --rm --no-deps caner uv run --with pytest python -m pytest
```

Run the app with `docker compose up`. The app creates required database tables on startup and refreshes menu data from the XML feed.

## Configuration

Copy `.env.docker.example` to `.env`. Required values:

- `SESSION_SECRET`
- `OPENROUTER_API_KEY`
- `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`

Useful optional values:

- `AI_MODEL`, `AI_MAX_TOKENS`: model and token limit for MPS and translation.
- `AI_MODEL_MAX`, `AI_MAX_TOKENS_MAX`: model and token limit for recommendations.
- `STARTUP_MPS_ENABLED`, `STARTUP_MPS_BACKGROUND`: calculate missing MPS scores after boot.
- `MEAL_TRANSLATION_ENABLED`, `STARTUP_TRANSLATIONS_ENABLED`, `STARTUP_TRANSLATIONS_BACKGROUND`: fetch missing English meal names.
- `MEAL_TRANSLATION_BATCH_SIZE`, `MEAL_TRANSLATION_WORKERS`: translation throughput.
- `MPS_REQUEST_DELAY_SECONDS`, `MEAL_TRANSLATION_REQUEST_DELAY_SECONDS`: OpenRouter pacing.
- `PROMPT_MPS`, `PROMPT_MEAL_TRANSLATION`, `PROMPT_COMMENT_TRANSLATION`: prompt overrides.
- `PROMPT_MARVIN`, `PROMPT_MARVIN_EN`, `PROMPT_GORDON`, `PROMPT_GORDON_EN`, `PROMPT_RICK`, `PROMPT_RICK_EN`, `PROMPT_TRUMP`: persona recommendation prompt overrides. Trump recommendations always use English.
- `PROMPT_RECOMMENDATION`, `PROMPT_RECOMMENDATION_EN`: fallback recommendation prompt overrides for custom recommenders.
- `SITE_URL`: public origin used for canonical URLs, sitemap links, and LLM discovery files.
- `LOG_DIR`: log directory, defaulting to `./logs` in local runs and `/app/logs` in the container.

Prompt override values must be single-line in `.env`; use `\n` for line breaks.

## Operations

Local deployment builds the image from the Dockerfile:

```bash
docker compose up --build -d
docker compose logs -f caner
```

Remote deployment pulls a prebuilt image:

```bash
CANER_IMAGE=ghcr.io/match-misc/caner:latest docker compose -f docker-compose.remote.yml pull
CANER_IMAGE=ghcr.io/match-misc/caner:latest docker compose -f docker-compose.remote.yml up -d
```

Postgres 18 data is stored in `./data/postgresql`. To reset local data:

```bash
docker compose down
sudo rm -rf ./data/postgresql
docker compose up --build
```

### Upgrading from PostgreSQL 16

Older checkouts ran `postgres:16-alpine` with its data in `./data/postgres`.
After pulling this version, migrate the data once (dump, restore and row-count
check; the old directory is left untouched for rollback):

```bash
scripts/upgrade-postgres.sh
```

On a remote machine, run it with the remote compose file:

```bash
COMPOSE_FILE=docker-compose.remote.yml scripts/upgrade-postgres.sh
```

Do not run `docker compose up` with the new compose files before migrating:
it starts with an empty database. If that already happened, see the script's
error message.

## Stack

- Python 3.13, Flask, Gunicorn/gevent
- PostgreSQL, SQLAlchemy
- Bootstrap 5, Vanilla JS
- OpenRouter-compatible chat completions

## License

MIT
