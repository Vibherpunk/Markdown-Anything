"""Optional FastAPI HTTP gateway for Markdown-Anything."""

from typing import Any, Dict, Optional

from . import __version__
from .engine import ResolutionEngine
from .session import BrowserSession, SessionError


def create_app(engine: Optional[ResolutionEngine] = None) -> Any:
    """Create and configure the FastAPI ASGI application."""
    try:
        from fastapi import FastAPI, HTTPException, Query
        from fastapi.responses import JSONResponse, PlainTextResponse
        from pydantic import BaseModel, Field
    except ImportError as exc:
        raise RuntimeError(
            "FastAPI is required for the HTTP gateway. Install with: "
            "pip install 'markdown-anything[server]'"
        ) from exc

    resolved_engine = engine or ResolutionEngine()
    sessions: Dict[str, BrowserSession] = {}

    def _get_session(session_id: str) -> BrowserSession:
        sid = session_id.strip() or "default"
        if sid not in sessions:
            sessions[sid] = BrowserSession(engine=resolved_engine, state_path=None, auto_save=False)
        return sessions[sid]

    class SessionOpenRequest(BaseModel):
        url: str
        session_id: str = "default"
        tier: str = "auto"
        render_js: bool = False

    class SessionClickRequest(BaseModel):
        action_id: str
        session_id: str = "default"
        render_js: bool = False

    class SessionSubmitRequest(BaseModel):
        form_id: str
        values: Dict[str, str] = Field(default_factory=dict)
        session_id: str = "default"
        render_js: bool = False

    app = FastAPI(
        title="Markdown-Anything Gateway",
        version=__version__,
        description="HTTP gateway serving IMDF v1.0 documents and stateful agent sessions.",
    )

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "format": "imdf/1.0",
        }

    @app.get("/harnesses")
    def list_harnesses() -> Dict[str, Any]:
        return {"harnesses": resolved_engine.registry.list_entries()}

    @app.get("/md")
    def get_markdown(
        url: str = Query(..., description="Target URL to resolve into IMDF v1.0"),
        tier: str = Query("auto", description="Resolution tier: auto, native, harness, generic"),
        render_js: bool = Query(False, description="Render page with Playwright"),
        format: str = Query("markdown", description="Response format: markdown or json"),
    ) -> Any:
        try:
            doc = resolved_engine.resolve(url, tier=tier, render_js=render_js)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        if format.lower() == "json":
            return JSONResponse(content=doc.to_dict())
        return PlainTextResponse(
            content=doc.to_markdown(),
            media_type="text/markdown; charset=utf-8",
        )

    @app.get("/discover")
    def discover_url(
        url: str = Query(..., description="Target URL to probe for agent readiness"),
        format: str = Query("json", description="Response format: json or markdown"),
    ) -> Any:
        try:
            report = resolved_engine.discover(url)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        if format.lower() == "markdown":
            return PlainTextResponse(
                content=report.to_markdown(),
                media_type="text/markdown; charset=utf-8",
            )
        return JSONResponse(content=report.to_dict())

    @app.post("/session/open")
    def session_open(req: SessionOpenRequest) -> Dict[str, Any]:
        sess = _get_session(req.session_id)
        try:
            doc = sess.open(req.url, tier=req.tier, render_js=req.render_js)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "session_id": req.session_id,
            "document": doc.to_dict(),
            "markdown": doc.to_markdown(),
        }

    @app.post("/session/click")
    def session_click(req: SessionClickRequest) -> Dict[str, Any]:
        sess = _get_session(req.session_id)
        try:
            doc = sess.click(req.action_id, render_js=req.render_js)
        except SessionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "session_id": req.session_id,
            "document": doc.to_dict(),
            "markdown": doc.to_markdown(),
        }

    @app.post("/session/submit")
    def session_submit(req: SessionSubmitRequest) -> Dict[str, Any]:
        sess = _get_session(req.session_id)
        try:
            doc = sess.submit(req.form_id, req.values, render_js=req.render_js)
        except SessionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "session_id": req.session_id,
            "document": doc.to_dict(),
            "markdown": doc.to_markdown(),
        }

    return app


def run_server(*, host: str = "127.0.0.1", port: int = 8000) -> None:
    """Start the FastAPI gateway using uvicorn."""
    try:
        import uvicorn  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "uvicorn is required to serve the HTTP gateway. Install with: "
            "pip install 'markdown-anything[server]'"
        ) from exc

    app = create_app()
    uvicorn.run(app, host=host, port=port)
