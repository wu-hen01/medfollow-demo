"""FastAPI 应用：REST API + 单页工作台。"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, load_settings
from .database import Database
from .llm import LLMBackend, LLMError, LLMUnavailableError
from .samples import SAMPLES
from .schemas import (
    AgentResult,
    AgentRunRequest,
    DashboardResponse,
    HealthResponse,
    ReminderOut,
    SeedResponse,
)
from .service import AgentInputError, AgentService, ReminderNotFoundError

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(
    settings: Optional[Settings] = None,
    llm_backend: Optional[LLMBackend] = None,
    db: Optional[Database] = None,
) -> FastAPI:
    settings = settings or load_settings()
    database = db or Database(settings.db_path)
    service = AgentService(database, settings, llm_backend=llm_backend)

    app = FastAPI(
        title="随访小助手 · 医疗 Agent Demo",
        description=(
            "病历字段抽取 + 真实工具调用 + 结构化输出 + SQLite 持久化。"
            "演示数据均为虚构，不提供医疗诊断，不真实发送提醒。"
        ),
        version="1.0.0",
    )
    app.state.settings = settings
    app.state.db = database
    app.state.service = service

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.exception_handler(RequestValidationError)
    async def _request_validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for error in exc.errors()[:5]:
            location = ".".join(str(item) for item in error.get("loc", ()))
            parts.append(f"{location}: {error.get('msg', '参数不合法')}")
        return JSONResponse(status_code=422, content={"detail": "请求参数有误：" + "；".join(parts)})

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            llm_configured=settings.llm_configured,
            llm_model=settings.openai_model if settings.llm_configured else None,
        )

    @app.get("/api/samples")
    def samples() -> dict:
        return {
            "samples": SAMPLES,
            "llm_configured": settings.llm_configured,
            "llm_model": settings.openai_model if settings.llm_configured else None,
            "today": date.today().isoformat(),
        }

    @app.post("/api/agent/run", response_model=AgentResult)
    def run_agent(req: AgentRunRequest) -> AgentResult:
        try:
            return service.run(req.text, mode=req.mode)
        except AgentInputError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except LLMUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except LLMError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/dashboard", response_model=DashboardResponse)
    def dashboard() -> DashboardResponse:
        return service.dashboard()

    @app.post("/api/reminders/{reminder_id}/complete", response_model=ReminderOut)
    def complete_reminder(reminder_id: int) -> ReminderOut:
        try:
            return service.set_reminder_done(reminder_id, True)
        except ReminderNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/reminders/{reminder_id}/reopen", response_model=ReminderOut)
    def reopen_reminder(reminder_id: int) -> ReminderOut:
        try:
            return service.set_reminder_done(reminder_id, False)
        except ReminderNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/demo/seed", response_model=SeedResponse)
    def seed_demo() -> SeedResponse:
        return service.seed_demo()

    return app
