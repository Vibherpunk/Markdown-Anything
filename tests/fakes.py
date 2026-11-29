"""Offline FakeHttpClient for deterministic unit tests."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from markdown_anything.http_client import HttpClient, HttpError, HttpResponse

RouteHandler = Union[HttpResponse, Callable[[str, str, Dict[str, str], Any], HttpResponse]]


class FakeHttpClient(HttpClient):
    """In-memory HTTP client that never makes real network requests."""

    def __init__(self, routes: Optional[Dict[str, RouteHandler]] = None) -> None:
        super().__init__()
        self.routes: Dict[str, RouteHandler] = dict(routes or {})
        self.requests: List[Dict[str, Any]] = []

    def add_html(self, url: str, html: str, status: int = 200) -> None:
        self.routes[url] = HttpResponse(
            url=url,
            status=status,
            headers={"content-type": "text/html; charset=utf-8"},
            text=html,
        )

    def add_markdown(
        self, url: str, md: str, status: int = 200, content_type: str = "text/markdown; charset=utf-8"
    ) -> None:
        self.routes[url] = HttpResponse(
            url=url,
            status=status,
            headers={"content-type": content_type},
            text=md,
        )

    def add_json(self, url: str, payload: Any, status: int = 200) -> None:
        self.routes[url] = HttpResponse(
            url=url,
            status=status,
            headers={"content-type": "application/json; charset=utf-8"},
            text=json.dumps(payload),
        )

    def _dispatch(
        self,
        url: str,
        method: str,
        headers: Optional[Dict[str, str]],
        data: Any = None,
    ) -> HttpResponse:
        req_headers = self._build_headers(headers)
        self.requests.append(
            {"url": url, "method": method.upper(), "headers": req_headers, "data": data}
        )
        handler = self.routes.get(url)
        if handler is None:
            return HttpResponse(
                url=url,
                status=404,
                headers={"content-type": "text/plain"},
                text=f"Not Found: {url}",
            )
        if callable(handler):
            return handler(url, method.upper(), req_headers, data)
        return handler

    def get(
        self,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        render_js: bool = False,
    ) -> HttpResponse:
        return self._dispatch(url, "GET", headers, data={"render_js": render_js})

    def post(
        self,
        url: str,
        *,
        data: Optional[Dict[str, Any]] = None,
        json_body: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> HttpResponse:
        return self._dispatch(url, "POST", headers, data=data if data is not None else json_body)
