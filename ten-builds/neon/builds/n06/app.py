from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from config import Config
from service import AllModelsFailedError, AnswerService


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def create_app(
    config: Config | None = None,
    client: Any | None = None,
    clock: Any | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg = config if config is not None else Config.from_env()
        app.state.service = AnswerService(config=cfg, client=client, clock=clock)
        try:
            yield
        finally:
            await app.state.service.shutdown()

    app = FastAPI(lifespan=lifespan)

    def _get_service() -> AnswerService:
        svc: AnswerService | None = getattr(app.state, "service", None)
        if svc is None:
            cfg = config if config is not None else Config.from_env()
            svc = AnswerService(config=cfg, client=client, clock=clock)
            app.state.service = svc
        return svc

    @app.post("/ask")
    async def ask(req: AskRequest):
        service = _get_service()
        if req.stream:
            events, tracker = service.start_stream(req.question)
            bg = BackgroundTask(tracker.finish_request) if tracker is not None else None
            return StreamingResponse(events, media_type="text/event-stream", background=bg)
        try:
            answer = await service.ask(req.question)
        except AllModelsFailedError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"answer": answer}

    @app.get("/stats")
    async def stats():
        service = _get_service()
        return {"total_cost_usd": service.total_cost_usd}

    return app


app = create_app()
