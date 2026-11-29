"""Zero-dependency HTTP client with optional Playwright JS rendering."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

DEFAULT_USER_AGENT = (
    "Markdown-Anything/0.1 (+https://github.com/Vibherpunk/Markdown-Anything)"
)
DEFAULT_ACCEPT_HEADER = "text/markdown, text/plain;q=0.8, text/html;q=0.7"


class HttpError(RuntimeError):
    """Raised when an HTTP request fails."""

    def __init__(
        self,
        message: str,
        *,
        url: str = "",
        status: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.url = url
        self.status = status


@dataclass
class HttpResponse:
    """Normalized HTTP response returned by ``HttpClient``."""

    url: str
    status: int
    headers: Dict[str, str] = field(default_factory=dict)
    text: str = ""

    def __post_init__(self) -> None:
        self.headers = {k.lower(): v for k, v in self.headers.items()}

    @property
    def content_type(self) -> str:
        raw = self.headers.get("content-type", "")
        return raw.split(";", 1)[0].strip().lower()

    def json(self) -> Any:
        return json.loads(self.text)


class HttpClient:
    """Standard-library HTTP client with optional Playwright JS rendering."""

    def __init__(
        self,
        *,
        timeout: float = 20.0,
        user_agent: str = DEFAULT_USER_AGENT,
        default_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.timeout = timeout
        self.user_agent = user_agent
        self.default_headers = dict(default_headers or {})

    def _build_headers(self, headers: Optional[Dict[str, str]]) -> Dict[str, str]:
        merged = {"User-Agent": self.user_agent}
        merged.update(self.default_headers)
        if headers:
            merged.update(headers)
        return merged

    def get(
        self,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        render_js: bool = False,
    ) -> HttpResponse:
        return self.fetch(
            url,
            method="GET",
            headers=headers,
            timeout=timeout,
            render_js=render_js,
        )

    def post(
        self,
        url: str,
        *,
        data: Optional[Dict[str, Any]] = None,
        json_body: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> HttpResponse:
        req_headers = dict(headers or {})
        body_bytes: Optional[bytes] = None
        if json_body is not None:
            body_bytes = json.dumps(json_body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        elif data is not None:
            body_bytes = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
        return self.fetch(
            url,
            method="POST",
            headers=req_headers,
            body=body_bytes,
            timeout=timeout,
            render_js=False,
        )

    def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: Optional[Dict[str, str]] = None,
        body: Optional[bytes] = None,
        timeout: Optional[float] = None,
        render_js: bool = False,
    ) -> HttpResponse:
        if render_js:
            return self._fetch_playwright(url, headers=headers, timeout=timeout)

        req_headers = self._build_headers(headers)
        request = urllib.request.Request(
            url,
            data=body,
            headers=req_headers,
            method=method.upper(),
        )
        effective_timeout = self.timeout if timeout is None else timeout
        try:
            with urllib.request.urlopen(request, timeout=effective_timeout) as resp:
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                text = raw.decode(charset, errors="replace")
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return HttpResponse(
                    url=resp.geturl() or url,
                    status=getattr(resp, "status", resp.getcode()),
                    headers=resp_headers,
                    text=text,
                )
        except urllib.error.HTTPError as exc:
            raw = b""
            try:
                raw = exc.read()
            except Exception:
                pass
            text = raw.decode("utf-8", errors="replace")
            resp_headers = (
                {k.lower(): v for k, v in exc.headers.items()}
                if exc.headers is not None
                else {}
            )
            return HttpResponse(
                url=exc.geturl() or url,
                status=int(exc.code),
                headers=resp_headers,
                text=text,
            )
        except urllib.error.URLError as exc:
            raise HttpError(f"Network error fetching {url}: {exc.reason}", url=url) from exc
        except TimeoutError as exc:
            raise HttpError(f"Timed out fetching {url}", url=url) from exc

    def _fetch_playwright(
        self,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> HttpResponse:
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except ImportError as exc:
            raise HttpError(
                "Playwright is required for --render-js. Install with: "
                "pip install 'markdown-anything[js]' && playwright install chromium",
                url=url,
            ) from exc

        timeout_ms = int((self.timeout if timeout is None else timeout) * 1000)
        extra_headers = self._build_headers(headers)
        user_agent = extra_headers.pop("User-Agent", self.user_agent)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    user_agent=user_agent,
                    extra_http_headers=extra_headers,
                )
                page = context.new_page()
                response = page.goto(url, wait_until="networkidle", timeout=timeout_ms)
                html = page.content()
                final_url = page.url or url
                status = response.status if response is not None else 200
                resp_headers = (
                    {k.lower(): v for k, v in response.headers.items()}
                    if response is not None
                    else {"content-type": "text/html; charset=utf-8"}
                )
                return HttpResponse(
                    url=final_url,
                    status=status,
                    headers=resp_headers,
                    text=html,
                )
            finally:
                browser.close()
