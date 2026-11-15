"""Private FastAPI endpoint for the selected synthetic behavior model."""

from __future__ import annotations

import asyncio
import copy
import hmac
import os
from collections.abc import Callable
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from fds_agent.inference import (
    BehaviorScorer, FeatureVersionMismatch, InferenceFailed, InvalidRequest,
    ModelUnavailable,
)
from fds_agent.investigation import (
    AgentInput, InvestigationError, ServerTools, run_investigation,
)


PATH = "/internal/fds/behavior-score/predict"
TIMEOUT_SECONDS = 3
INVESTIGATION_PATH = "/internal/fds/investigations/run"
INVESTIGATION_TIMEOUT_SECONDS = 60
HEALTH_PATH = "/health"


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


class ErrorResponse(BaseModel):
    code: str
    message: str
    data: None = None


class ScoreData(BaseModel):
    transferHoldId: StrictInt
    flowId: StrictStr
    behaviorRiskScore: float = Field(ge=0, le=1)
    modelVersion: StrictStr
    featureVersion: StrictStr


class ScoreResponse(BaseModel):
    code: str
    message: str
    data: ScoreData


class InvestigationData(BaseModel):
    investigationId: StrictStr
    transferHoldId: StrictInt
    status: StrictStr


class InvestigationResponse(BaseModel):
    code: str
    message: str
    data: InvestigationData


def _inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Inline Pydantic definitions so a manual request body remains valid OpenAPI."""
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def resolve(value: Any) -> Any:
        if isinstance(value, dict):
            reference = value.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/$defs/"):
                name = reference.rsplit("/", 1)[-1]
                return resolve(copy.deepcopy(definitions[name]))
            return {key: resolve(item) for key, item in value.items()}
        if isinstance(value, list):
            return [resolve(item) for item in value]
        return value

    return resolve(schema)


def _request_body(model: type[BaseModel], description: str) -> dict[str, Any]:
    return {"requestBody": {"required": True, "description": description,
            "content": {"application/json": {"schema": _inline_schema(model)}}}}


def _error_responses(statuses: tuple[int, ...]) -> dict[int, dict[str, Any]]:
    return {status: {"model": ErrorResponse, "description": "계약된 안전한 오류 응답"}
            for status in statuses}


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


def _valid_secret(value: str | None) -> bool:
    """Reject absent, blank, or header-breaking service credentials."""
    return bool(value and not value.isspace() and "\r" not in value and "\n" not in value)


def create_app(
    scorer_factory: Callable[[], BehaviorScorer] = BehaviorScorer,
    service_token: str | None = None,
    timeout_seconds: float = TIMEOUT_SECONDS,
    investigation_token: str | None = None,
    agent_token: str | None = None,
    be_base_url: str | None = None,
    agent_transport: httpx.AsyncBaseTransport | None = None,
    investigation_timeout_seconds: float = INVESTIGATION_TIMEOUT_SECONDS,
    tool_timeout_seconds: float = 5.0,
) -> FastAPI:
    """Construct the private API; unavailable artifacts keep the endpoint at 503."""
    token = service_token if service_token is not None else os.getenv("FDS_SCORE_SERVICE_TOKEN")
    incoming_agent_token = (investigation_token if investigation_token is not None
                            else os.getenv("FDS_INVESTIGATION_SERVICE_TOKEN"))
    outgoing_agent_token = (agent_token if agent_token is not None
                            else os.getenv("FDS_AGENT_SERVICE_TOKEN"))
    agent_be_url = be_base_url if be_base_url is not None else os.getenv("FDS_BE_INTERNAL_BASE_URL")
    secrets_valid = all(_valid_secret(value) for value in (
        token, incoming_agent_token, outgoing_agent_token,
    )) and len({token, incoming_agent_token, outgoing_agent_token}) == 3
    investigation_configured = secrets_valid and bool(agent_be_url and not agent_be_url.isspace())
    # Keep Swagger available for contract checks while leaving the alternate ReDoc UI disabled.
    app = FastAPI(docs_url="/docs", redoc_url=None, openapi_url="/openapi.json")
    try:
        scorer = scorer_factory()
    except ModelUnavailable:
        scorer = None

    @app.get(HEALTH_PATH, include_in_schema=False)
    async def health() -> JSONResponse:
        if scorer is None or not investigation_configured:
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        return JSONResponse(content={"status": "ok"})

    @app.post(
        PATH,
        response_model=ScoreResponse,
        responses=_error_responses((400, 401, 409, 500, 503, 504)),
        openapi_extra=_request_body(ScoreRequest, "A2-1 내부 행동 점수 추론 요청"),
    )
    async def predict(request: Request) -> JSONResponse:
        supplied = request.headers.get("Authorization", "")
        expected = f"Bearer {token}" if _valid_secret(token) else ""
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

    @app.post(
        INVESTIGATION_PATH,
        response_model=InvestigationResponse,
        responses=_error_responses((400, 401, 500, 502, 503, 504)),
        openapi_extra=_request_body(AgentInput, "A3 조사 실행 요청"),
    )
    async def investigate(request: Request) -> JSONResponse:
        supplied = request.headers.get("Authorization", "")
        expected = f"Bearer {incoming_agent_token}" if _valid_secret(incoming_agent_token) else ""
        if not expected or not hmac.compare_digest(supplied, expected):
            return JSONResponse(status_code=401, content={"code": "INVESTIGATION_UNAUTHORIZED",
                "message": "인증할 수 없습니다.", "data": None})
        try:
            job = AgentInput.model_validate(await request.json())
        except (ValueError, ValidationError, UnicodeError):
            return JSONResponse(status_code=400, content={"code": "INVESTIGATION_INVALID_REQUEST",
                "message": "조사 입력을 확인할 수 없습니다.", "data": None})
        if not investigation_configured:
            return JSONResponse(status_code=503, content={"code": "INVESTIGATION_UNAVAILABLE",
                "message": "조사 서비스를 사용할 수 없습니다.", "data": None})
        try:
            async with httpx.AsyncClient(transport=agent_transport) as client:
                tools = ServerTools(agent_be_url, outgoing_agent_token, client,
                                    timeout_seconds=tool_timeout_seconds)
                # 전체 조사 시도는 Tool별 제한과 별도로 60초 안에 종료한다.
                await asyncio.wait_for(run_investigation(job, tools),
                                       timeout=investigation_timeout_seconds)
        except asyncio.TimeoutError:
            return JSONResponse(status_code=504, content={"code": "INVESTIGATION_TIMEOUT",
                "message": "조사 실행 시간이 초과되었습니다.", "data": None})
        except (InvestigationError, ValueError):
            return JSONResponse(status_code=502, content={"code": "INVESTIGATION_FAILED",
                "message": "조사 결과를 제출하지 못했습니다.", "data": None})
        except Exception:
            return JSONResponse(status_code=500, content={"code": "INVESTIGATION_FAILED",
                "message": "조사를 완료하지 못했습니다.", "data": None})
        return JSONResponse(content={"code": "0000", "message": "정상 처리되었습니다.",
            "data": {"investigationId": job.investigationId,
                     "transferHoldId": job.transferHoldId, "status": "COMPLETED"}})

    return app


app = create_app()
