"""Dump the OpenAPI schema: `python -m blog_agent.api.openapi > frontend/openapi.json`.

Builds the app without running its lifespan, so no database or `.env` is needed.
"""

import json

from blog_agent.api.app import create_app


def openapi_json() -> str:
    return json.dumps(create_app().openapi(), sort_keys=True, indent=2) + "\n"


if __name__ == "__main__":
    print(openapi_json(), end="")
