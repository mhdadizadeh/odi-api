"""HTTP API and static UI (ADR 0008, 0009). Repository data is served by GET endpoints only (ADR 0002)."""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any
from typing import Annotated, Literal, Union

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import time

from odiapi import extract, journal
from odiapi.feedback import uifeedback
from odiapi.auth import AuthError, AuthStore
from odiapi.catalog.introspect import build_catalog
from odiapi.config import ROOT, RepositorySettings, get_setting
from odiapi.db.reader import RepositoryReader, RowLimitExceeded
from odiapi.api.representation import representation_router
from odiapi.api.browse import browse_router
from odiapi.lineage import LineageService

def _version() -> str:
    try:
        from importlib.metadata import version

        return version("odiapi")
    except Exception:  # noqa: BLE001 - running from a checkout without metadata
        return "0"


COOKIE = "odiapi_session"
STATIC_DIR = Path(__file__).resolve().parents[1] / "ui" / "static"

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class LoginBody(BaseModel):
    username: str
    password: str


Count = Annotated[int, Field(ge=0, le=10_000_000, strict=True)]
Milliseconds = Annotated[int, Field(ge=0, le=3_600_000, strict=True)]


class StepResult(BaseModel):
    model_config = {'extra': 'forbid'}
    id: Literal[uifeedback.STEPS]
    state: Literal[uifeedback.STATES]
    ms: Milliseconds
    count: Count


class SelfCheckBody(BaseModel):
    model_config = {'extra': 'forbid'}
    kind: Literal['selfcheck']
    browser: Literal[uifeedback.BROWSERS]
    completed: bool = Field(strict=True)
    total_ms: Milliseconds
    js_errors: Count
    failed_4xx: Count
    failed_5xx: Count
    failed_network: Count
    steps: list[StepResult] = Field(max_length=len(uifeedback.STEPS))


class ProblemBody(BaseModel):
    model_config = {'extra': 'forbid'}
    kind: Literal['problem']
    page: Literal[uifeedback.PAGES]
    category: Literal[uifeedback.CATEGORIES]


class ClientErrorsBody(BaseModel):
    model_config = {'extra': 'forbid'}
    kind: Literal['client_errors']
    js_errors: Count
    failed_4xx: Count
    failed_5xx: Count
    failed_network: Count


UiFeedbackBody = Annotated[Union[SelfCheckBody, ProblemBody, ClientErrorsBody], Field(discriminator='kind')]


class TourProgress(BaseModel):
    model_config = {'extra': 'forbid'}
    version: Literal['product-tour:v1']
    index: int = Field(ge=0, le=15, strict=True)
    language: Literal['fa', 'en']
    finished: bool = Field(strict=True)


def create_app(reader: RepositoryReader | None = None, store: AuthStore | None = None,
               lineage: LineageService | None = None, database: str | None = None,
               cookie_secure: bool | None = None) -> FastAPI:
    if reader is None:
        settings = RepositorySettings.load()
        reader, database = RepositoryReader(settings), settings.database
    if store is None:
        store = AuthStore(get_setting("ODI_APP_DB", str(ROOT / "var" / "app.db")))
    if lineage is None:
        lineage = LineageService(reader, database=database if isinstance(reader, RepositoryReader) else None)
    if cookie_secure is None:
        cookie_secure = get_setting("ODI_COOKIE_SECURE", "0") == "1"

    app = FastAPI(title="odiapi", version=_version(),
                  description="Read-only knowledge and lineage API over an ODI repository",
                  docs_url=None, openapi_url="/api/openapi.json", redoc_url=None)
    app.state.availability = None
    stats, limiter = uifeedback.RequestStats(), uifeedback.Limiter()

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as err:  # noqa: BLE001 - recorded locally (ADR 0016); the client gets no detail
            route = request.scope.get("route")
            journal.record(f"api {request.method} {getattr(route, 'path', 'unmatched')}", err)
            response = JSONResponse({"detail": "internal error; it was recorded on the server"}, status_code=500)
        route = request.scope.get("route")
        if request.url.path.startswith("/api/"):          # templates only, never the requested path or its values
            stats.observe(getattr(route, "path", "unmatched"), response.status_code,
                          (time.perf_counter() - started) * 1000)
        response.headers["Content-Security-Policy"] = CSP
        if request.url.path.startswith("/workspace/"):
            # React Flow needs position/style attributes, not inline scripts or style blocks.
            response.headers["Content-Security-Policy"] = CSP + "; style-src-attr 'unsafe-inline'; worker-src 'self'; object-src 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def token_of(request: Request) -> str | None:
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return request.cookies.get(COOKIE)

    def current_user(request: Request) -> str:
        user = store.user_for_token(token_of(request))
        if not user:
            raise HTTPException(status_code=401, detail="authentication required")
        return user

    @app.get('/api/preferences/tour')
    def tour_progress(user: str = Depends(current_user)):
        return store.tour_progress(user)

    @app.put('/api/preferences/tour')
    def save_tour_progress(body: TourProgress, user: str = Depends(current_user)):
        store.save_tour_progress(user, body.version, body.index, body.language, body.finished)
        return store.tour_progress(user)

    @app.get('/api/ui-feedback/vocabulary')
    def ui_feedback_vocabulary(_: str = Depends(current_user)):
        return {'pages': uifeedback.PAGES, 'categories': uifeedback.CATEGORIES, 'steps': uifeedback.STEPS,
                'states': uifeedback.STATES, 'browsers': uifeedback.BROWSERS}

    @app.post('/api/ui-feedback', status_code=202)
    def ui_feedback(body: UiFeedbackBody, _: str = Depends(current_user)):
        """Numbers and fixed words from the browser, written to this host only (ADR 0042). Never touches the repository."""
        if not limiter.allow():
            raise HTTPException(status_code=429, detail='too many reports; try again later')
        if isinstance(body, SelfCheckBody) and len({s.id for s in body.steps}) != len(body.steps):
            raise HTTPException(status_code=422, detail='each step may appear once')
        uifeedback.append_event(body.model_dump())
        stats.flush()
        return {'recorded': True}

    # -- public ----------------------------------------------------------------------------------------------
    @app.get("/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/login")
    def login(body: LoginBody, request: Request, response: Response) -> dict[str, Any]:
        client = request.client.host if request.client else ""
        try:
            token = store.login(body.username, body.password, client)
        except AuthError as err:
            raise HTTPException(status_code=401, detail=str(err)) from None
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=cookie_secure,
                            max_age=8 * 3600, path="/")
        return {"user": body.username.strip(), "token": token}

    # -- authenticated -------------------------------------------------------------------------------------
    @app.post("/api/logout")
    def logout(request: Request, response: Response, _: str = Depends(current_user)) -> dict[str, bool]:
        store.logout(token_of(request))
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/session")
    def session(user: str = Depends(current_user)) -> dict[str, str]:
        return {"user": user}

    def availability() -> dict[str, list[str]]:
        if app.state.availability is None:
            app.state.availability = extract.availability(build_catalog(reader, database or ""))
        return app.state.availability

    @app.get("/api/extractors")
    def list_extractors(_: str = Depends(current_user)) -> list[dict[str, Any]]:
        status = availability()
        return [{"name": e.name, "title": e.title, "description": e.description,
                 "params": [{"name": p.name, "type": p.type.__name__, "required": p.required,
                             "description": p.description} for p in e.params],
                 "available": not status.get(e.name), "unmet": status.get(e.name, [])}
                for e in extract.REGISTRY.values()]

    @app.get("/api/extractors/{name}")
    def run_extractor(name: str, request: Request, limit: int = Query(100, ge=1, le=extract.base.MAX_LIMIT),
                      offset: int = Query(0, ge=0), _: str = Depends(current_user)) -> dict[str, Any]:
        try:
            extractor = extract.get(name)
        except extract.ExtractorError:
            raise HTTPException(status_code=404, detail=f"unknown extractor: {name}") from None
        unmet = availability().get(name)
        if unmet:
            raise HTTPException(status_code=503, detail={"error": "repository structure does not satisfy extractor",
                                                         "unmet": unmet})
        params = {k: v for k, v in request.query_params.items() if k not in ("limit", "offset")}
        try:
            page = extract.run(extractor, reader, params, limit, offset)
        except extract.ExtractorError as err:
            raise HTTPException(status_code=400, detail=str(err)) from None
        except RowLimitExceeded as err:
            raise HTTPException(status_code=413, detail=str(err)) from None
        return jsonable_encoder({"extractor": page.extractor, "limit": page.limit, "offset": page.offset,
                                 "has_more": page.has_more, "items": page.items})

    # -- lineage -------------------------------------------------------------------------------------------
    @app.get("/api/lineage/status")
    def lineage_status(_: str = Depends(current_user)) -> dict[str, Any]:
        return {**lineage.snapshot().stats(), **lineage.columns().stats()}

    @app.post("/api/lineage/refresh")
    def lineage_refresh(_: str = Depends(current_user)) -> dict[str, Any]:
        """Rebuilds the in-memory snapshot (reads the repository; writes nothing to it)."""
        return lineage.refresh().stats()

    @app.get("/api/lineage/tables")
    def lineage_tables(q: str = Query("", max_length=200), limit: int = Query(50, ge=1, le=500),
                       _: str = Depends(current_user)) -> dict[str, Any]:
        snap = lineage.snapshot()
        return {"built_at": snap.built_at, "items": [asdict(n) for n in snap.search(q, limit)]}

    @app.get("/api/lineage/graph")
    def lineage_graph(key: str = Query(..., min_length=1, max_length=300),
                      direction: str = Query("both", pattern="^(upstream|downstream|both)$"),
                      depth: int = Query(3, ge=1, le=10), _: str = Depends(current_user)) -> dict[str, Any]:
        snap = lineage.snapshot()
        try:
            parts = []
            if direction in ("upstream", "both"):
                parts.append(snap.upstream(key, depth))
            if direction in ("downstream", "both"):
                parts.append(snap.downstream(key, depth))
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown table: {key}") from None
        nodes = {n.key: n for p in parts for n in p.nodes}
        edges = {(e.source, e.target, e.mapping_id): e for p in parts for e in p.edges}
        return {"root": snap.resolve_key(key), "direction": direction, "depth": depth, "built_at": snap.built_at,
                "truncated": any(p.truncated for p in parts),
                "nodes": [asdict(n) for n in nodes.values()],
                "edges": [asdict(e) for e in edges.values()]}

    @app.get("/api/lineage/columns")
    def lineage_columns(table: str = Query(..., min_length=1, max_length=300),
                        _: str = Depends(current_user)) -> dict[str, Any]:
        """Columns of one table with their completeness and the number of flows (R3, R4)."""
        snap = lineage.snapshot()
        try:
            key = snap.resolve_key(table)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown table: {table}") from None
        node = snap.nodes[key]
        items = lineage.columns().columns_of(node.table_id, key) if node.table_id is not None else []
        return {"table": key, "resolved": node.resolved, "items": items,
                "conditions": [asdict(f) for f in lineage.columns().conditions_of(key)]}

    @app.get("/api/lineage/column-graph")
    def lineage_column_graph(key: str = Query(..., min_length=1, max_length=400),
                             direction: str = Query("both", pattern="^(upstream|downstream|both)$"),
                             depth: int = Query(3, ge=1, le=10), _: str = Depends(current_user)) -> dict[str, Any]:
        cols = lineage.columns()
        parts = []
        if direction in ("upstream", "both"):
            parts.append(cols.upstream(key, depth))
        if direction in ("downstream", "both"):
            parts.append(cols.downstream(key, depth))
        nodes = {n.key: n for p in parts for n in p.nodes}
        flows = {(f.source, f.target, f.mapping_id, f.subtype): f for p in parts for f in p.flows}
        root = parts[0].root
        return {"root": root, "direction": direction, "depth": depth,
                "truncated": any(p.truncated for p in parts),
                "nodes": [{**asdict(n), "completeness": cols.completeness.get(n.key)} for n in nodes.values()],
                "edges": [asdict(f) for f in flows.values()]}

    app.include_router(representation_router(lineage, current_user, get_setting("ODIAPI_DEFAULT_CONTEXT", "")))
    app.include_router(browse_router(lineage, current_user))

    if STATIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="ui")
    return app
