"""The FastAPI application: a health route and one typed resource.

Stage 1, task "Stand up the service" (lesson 1, §1 and §2). The API is a contract:
every request and response body is a Pydantic model, never a bare dict, so a body that
does not match is rejected before your code runs and the OpenAPI document at /docs is
true. Routes stay thin: validate, call one function from the owning package, return a
model.

To write:
- `create_app()` builds the app. Keep it a factory so tests can build one per test.
- `GET /health` returns a `Health` model with `status: "ok"` (and later what the
  process runs on: store, providers, breakers).
- One resource of your domain with typed bodies: a `POST` that creates it and a `GET`
  that reads it back. Choose the resource your design document names first.

The tests in tests/test_api.py pass when this is done.
"""

from fastapi import FastAPI
from pydantic import BaseModel


class Health(BaseModel):
    status: str = "ok"


def create_app() -> FastAPI:
    """Build the application with its routes. One per process; one per test."""
    raise NotImplementedError("stage 1: build the app (see the module docstring)")
