"""The HTTP service. Part 2 of the course builds it from SPEC.md; until then it has no endpoints."""
import time

from fastapi import FastAPI


def create_app(backend, config, clock=time.monotonic) -> FastAPI:
    app = FastAPI(title="llm-gateway")
    return app
