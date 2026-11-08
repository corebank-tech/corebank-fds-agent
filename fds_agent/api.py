"""Private FastAPI endpoint for the selected synthetic behavior model."""

from __future__ import annotations

import asyncio
import hmac
import os
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from fds_agent.inference import (
    BehaviorScorer, FeatureVersionMismatch, InferenceFailed, InvalidRequest,
    ModelUnavailable,
)


PATH = "/internal/fds/behavior-score/predict"
TIMEOUT_SECONDS = 3


class Features(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backCount: StrictInt = Field(ge=0, le=100)
    amountRevisionCount: StrictInt = Field(ge=0, le=100)
    confirmActiveSeconds: StrictInt | None = Field(ge=0, le=1800)
    recipientConfirmSeconds: StrictInt | None = Field(ge=0)
    totalFlowSeconds: StrictInt = Field(ge=0)


class ScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transferHoldId: StrictInt = Field(ge=1, le=2**63 - 1)
    flowId: StrictStr
    featureVersion: StrictStr
    features: Features


ERRORS = {
    "invalid": (400, "SCORE_INVALID_REQUEST", "추론 입력을 확인할 수 없습니다."),
    "unauthorized": (401, "SCORE_UNAUTHORIZED", "인증할 수 없습니다."),
    "version": (409, "SCORE_FEATURE_VERSION_MISMATCH", "피처 버전이 맞지 않습니다."),
    "model": (503, "SCORE_MODEL_UNAVAILABLE", "행동 모델을 사용할 수 없습니다."),
    "timeout": (504, "SCORE_INFERENCE_TIMEOUT", "행동 점수 계산 시간이 초과되었습니다."),
    "failed": (500, "SCORE_INFERENCE_FAILED", "행동 점수를 계산할 수 없습니다."),
}


def _error(kind: str) -> JSONResponse:
    status, code, message = ERRORS[kind]
    return JSONResponse(status_code=status, content={"code": code, "message": message, "data": None})


def create_app(
    scorer_factory: Callable[[], BehaviorScorer] = BehaviorScorer,
    service_token: str | None = None,
    timeout_seconds: float = TIMEOUT_SECONDS,
) -> FastAPI:
    """Construct the private API; unavailable artifacts keep the endpoint at 503."""
    token = service_token if service_token is not None else os.getenv("FDS_SCORE_SERVICE_TOKEN")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    try:
        scorer = scorer_factory()
    except ModelUnavailable:
        scorer = None

    @app.post(PATH)
    async def predict(request: Request) -> JSONResponse:
        supplied = request.headers.get("Authorization", "")
        expected = f"Bearer {token}" if token else ""
        if not expected or not hmac.compare_digest(supplied, expected):
            return _error("unauthorized")
        try:
            raw: Any = await request.json()
            body = ScoreRequest.model_validate(raw)
        except (ValueError, ValidationError, UnicodeError):
            return _error("invalid")
        if scorer is None:
            return _error("model")
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(scorer.predict, body.model_dump()), timeout=timeout_seconds
            )
        except asyncio.TimeoutError:
            return _error("timeout")
        except InvalidRequest:
            return _error("invalid")
        except FeatureVersionMismatch:
            return _error("version")
        except ModelUnavailable:
            return _error("model")
        except InferenceFailed:
            return _error("failed")
        except Exception:
            return _error("failed")
        return JSONResponse(content={"code": "0000", "message": "정상 처리되었습니다.", "data": result})

    return app


app = create_app()
