"""Run the development server: `uv run python -m atlas_api`."""

import uvicorn

from atlas_api.config import get_settings

uvicorn.run("atlas_api.main:app", host="127.0.0.1", port=get_settings().api_port)
