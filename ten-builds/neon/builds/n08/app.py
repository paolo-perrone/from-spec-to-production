from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from service import AllModelsFailedError, AnswerService, Settings


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def create_app(
    settings: Settings | None = None,
    client: Any | None = None,
    clock: Callable[[], float] | None = None,
) -> FastAPI:
    service_holder: dict[str, AnswerService | None] = {"service": None}

    def get_service() -> AnswerService:
        svc = service_holder["service"]
        if svc is None:
            resolved_settings = settings if settings is not None else Settings.from_env()
            kwargs: dict[str, Any] = {"settings": resolved_settings, "client": client}
            if clock is not None:
                kwargs["clock"] = clock
            svc = AnswerService(**kwargs)
            service_holder["service"] = svc
        return svc

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        svc = get_service()
        try:
            yield
        finally:
            await svc.shutdown()

    app = FastAPI(lifespan=lifespan)

    @app.post("/ask")
    async def ask(req: AskRequest):
        svc = get_service()
        if req.stream:
            return StreamingResponse(
                svc.ask_stream(req.question),
                media_type="text/event-stream",
            )
        try:
            answer = await svc.ask(req.question)
        except AllModelsFailedError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"answer": answer}

    @app.get("/stats")
    async def stats():
        svc = get_service()
        return {"total_cost_usd": svc.costs.total_cost_usd}

    app.state.get_service = get_service
    return app


app = create_app()
