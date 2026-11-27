"""Fixtures shared by the tests. Build the app per test; never share state between them."""

import pytest
from fastapi.testclient import TestClient

from <project>.api.app import create_app


@pytest.fixture
def client():
    with TestClient(create_app()) as client:
        yield client
