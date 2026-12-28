"""Native-service credentials must survive shared HTTP auth extraction."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from starlette.requests import Request

from semantica.utils.api_auth import require_auth


@pytest.mark.parametrize("anonymous", ["true", "false"])
def test_native_service_requires_its_own_key(monkeypatch, anonymous):
    monkeypatch.setenv("SEMANTICA_ALLOW_ANONYMOUS", anonymous)
    monkeypatch.setenv("SEMANTICA_API_KEY", "environment-key")
    app = FastAPI()
    app.state.native_service = SimpleNamespace(api_key="native-key")
    request = Request({"type": "http", "app": app, "headers": []})

    require_auth(request, api_key="native-key")
    for candidate in (None, "environment-key", "wrong-key"):
        with pytest.raises(HTTPException) as error:
            require_auth(request, api_key=candidate)
        assert error.value.status_code == 401


def test_native_service_without_key_is_not_anonymous(monkeypatch):
    monkeypatch.setenv("SEMANTICA_ALLOW_ANONYMOUS", "true")
    monkeypatch.setenv("SEMANTICA_API_KEY", "environment-key")
    app = FastAPI()
    app.state.native_service = SimpleNamespace(api_key=None)
    request = Request({"type": "http", "app": app, "headers": []})

    with pytest.raises(HTTPException) as error:
        require_auth(request, api_key="environment-key")
    assert error.value.status_code == 503
