# Companion v0

Local-first companion agent scaffold backed by LM Studio.

## Quick start

1. Copy `.env.example` to `.env` and set the LM Studio model names you have loaded.
2. Create the environment and install dependencies:

```bash
UV_CACHE_DIR=.uv-cache uv sync
```

3. Start the local API:

```bash
UV_CACHE_DIR=.uv-cache uv run companion-api
```

4. Start the terminal client in another shell:

```bash
UV_CACHE_DIR=.uv-cache uv run companion-chat
```

## Implemented so far

- `uv`-managed project layout
- typed settings and runtime bootstrap
- SQLite schema bootstrap
- LM Studio client wrapper with startup checks
- FastAPI app with `/status`, `/chat/send`, `/tasks`, and background pause/resume control
- Textual terminal chat client with split log/input panes
- initial read-only clock/filesystem tool layer scaffold
