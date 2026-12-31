"""Injectable HTTP transport boundary for headless spatial OSM and DEM acquisition."""
from __future__ import annotations

from typing import Any, Optional, Protocol, runtime_checkable

import requests


@runtime_checkable
class HttpResponse(Protocol):
    """Minimal HTTP response interface expected by OSM and DEM acquisition clients."""

    status_code: int

    def raise_for_status(self) -> Any:
        """Raise an error when the HTTP status indicates failure."""

    def json(self) -> Any:
        """Decode and return the JSON payload."""


@runtime_checkable
class HttpAdapter(Protocol):
    """Protocol abstracting HTTP GET/POST calls for deterministic offline testing."""

    def get(self, url: str, **kwargs: Any) -> Any:
        """Execute an HTTP GET request."""

    def post(self, url: str, **kwargs: Any) -> Any:
        """Execute an HTTP POST request."""


class RequestsHttpAdapter:
    """Default HttpAdapter delegating dynamically to `requests` at call time."""

    def get(self, url: str, **kwargs: Any) -> Any:
        # Resolve requests.get at call time so module monkeypatches continue to apply.
        return requests.get(url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> Any:
        # Resolve requests.post at call time so module monkeypatches continue to apply.
        return requests.post(url, **kwargs)


def resolve_http_adapter(http_adapter: Optional[HttpAdapter] = None) -> HttpAdapter:
    """Return the supplied HttpAdapter or a default RequestsHttpAdapter."""
    return http_adapter if http_adapter is not None else RequestsHttpAdapter()


__all__ = [
    "HttpAdapter",
    "HttpResponse",
    "RequestsHttpAdapter",
    "resolve_http_adapter",
]
