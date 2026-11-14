"""Read-only, bounded LangGraph investigation of an already held transfer."""

from __future__ import annotations

import json
import asyncio
import re
from typing import Annotated, Any, Literal, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictFloat,
    StrictInt, StrictStr, model_validator,
)


def _is_masked_account(value: str) -> bool:
    return value.count("*") >= 4 and re.fullmatch(r"[\*-]+[0-9]{0,4}", value) is not None


class AgentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    investigationId: StrictStr = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    transferHoldId: StrictInt = Field(ge=1, le=2**63 - 1)
    attemptNo: StrictInt = Field(ge=1, le=3)
    policyCode: Literal["A", "B"]
    policyEvidence: "PolicyEvidence"
    behaviorSummary: "BehaviorSummary"
    transferSummary: "TransferSummary"


class PolicyEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count10m: StrictInt = Field(ge=1)
    amount10m: StrictInt = Field(ge=1)


class BehaviorSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backCount: StrictInt | None = Field(ge=0, le=100)
    amountRevisionCount: StrictInt | None = Field(ge=0, le=100)
    confirmActiveSeconds: StrictInt | None = Field(ge=0, le=1800)
    behaviorScoreStatus: Literal["PENDING", "AVAILABLE", "UNAVAILABLE"]
    behaviorRiskScore: StrictFloat | None
    modelVersion: StrictStr | None
    featureVersion: StrictStr | None

    @model_validator(mode="after")
    def score_consistency(self) -> "BehaviorSummary":
        if self.behaviorScoreStatus == "AVAILABLE":
            if (self.behaviorRiskScore is None or not 0 <= self.behaviorRiskScore <= 1
                    or not self.modelVersion or not self.featureVersion):
                raise ValueError("AVAILABLE score requires score and versions")
        elif any(value is not None for value in (
            self.behaviorRiskScore, self.modelVersion, self.featureVersion
        )):
            raise ValueError("Unavailable score cannot contain score or versions")
        return self


class TransferSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: StrictInt = Field(ge=1)
    recipientAccountMasked: StrictStr = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def is_masked(self) -> "TransferSummary":
        if not _is_masked_account(self.recipientAccountMasked):
            raise ValueError("Recipient account must be masked")
        return self


class HistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refId: StrictInt = Field(ge=1)
    amount: StrictInt = Field(ge=1)
    transferredAt: AwareDatetime
    recipientAccountMasked: StrictStr

    @model_validator(mode="after")
    def is_masked(self) -> "HistoryItem":
        if not _is_masked_account(self.recipientAccountMasked):
            raise ValueError("History recipient account must be masked")
        return self


class HistoryData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transferHoldId: StrictInt = Field(ge=1, le=2**63 - 1)
    items: list[HistoryItem] = Field(max_length=100)
    hasMore: StrictBool


class RecipientData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transferHoldId: StrictInt = Field(ge=1, le=2**63 - 1)
    hasSucceededBeforeWindow: StrictBool
    firstSucceededAt: AwareDatetime | None
    otherWithdrawalAccountCount: StrictInt = Field(ge=0)


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal["REGULAR_SPLIT_AMOUNTS", "MULTIPLE_SOURCE_ACCOUNTS",
                  "LIMITED_RECIPIENT_HISTORY", "BEHAVIOR_TRANSFER_MISMATCH"]
    description: StrictStr = Field(min_length=1, max_length=300)
    evidenceTransferIds: list[Annotated[StrictInt, Field(ge=1)]] = Field(max_length=10)
    confidence: Literal["OBSERVED", "INFERRED"]


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transferHoldId: StrictInt = Field(ge=1, le=2**63 - 1)
    attemptNo: StrictInt = Field(ge=1, le=3)
    status: Literal["COMPLETED"]
    secondaryFindings: list[Finding] = Field(max_length=4)
    missingInformation: list[StrictStr] = Field(max_length=5)
    recommendedAction: Literal["MANUAL_CUSTOMER_CONFIRMATION"]
    suggestedQuestions: list[StrictStr] = Field(max_length=3)
    summary: StrictStr = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def string_limits(self) -> "Report":
        if any(not 1 <= len(item) <= 100 for item in self.missingInformation):
            raise ValueError("missingInformation item size")
        if any(not 1 <= len(item) <= 200 for item in self.suggestedQuestions):
            raise ValueError("suggestedQuestions item size")
        return self


class InvestigationError(Exception):
    pass


class ToolFailure(InvestigationError):
    pass


class ToolBudgetFailure(ToolFailure):
    pass


class ToolTimeoutFailure(ToolFailure):
    pass


class ToolConnectionFailure(ToolFailure):
    pass


class ToolHttpFailure(ToolFailure):
    pass


class ToolResponseFailure(ToolFailure):
    pass


class ReportFailure(InvestigationError):
    pass


def _report_size(report: Report) -> int:
    return len(json.dumps(
        report.model_dump(), ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8"))


def validate_report(report: Report, history: HistoryData, job: AgentInput) -> None:
    if report.transferHoldId != history.transferHoldId:
        raise ReportFailure("Report hold ID does not match history")
    if report.transferHoldId != job.transferHoldId or report.attemptNo != job.attemptNo:
        raise ReportFailure("Report execution identity does not match the job")
    # 근거 ID는 이번 조사에서 실제 조회된 이체로만 제한한다.
    allowed = {item.refId for item in history.items}
    if any(ref_id not in allowed for finding in report.secondaryFindings
           for ref_id in finding.evidenceTransferIds):
        raise ReportFailure("Unknown evidence ID")
    if _report_size(report) > 16 * 1024:
        raise ReportFailure("Report exceeds size limit")


class InvestigationState(TypedDict, total=False):
    job: AgentInput
    history: HistoryData
    need_recipient: bool
    recipient: RecipientData
    report: Report
    submitted: bool


class ServerTools:
    """Allow only the three contracted BE paths with an Agent-only token."""

    def __init__(self, base_url: str, token: str, client: httpx.AsyncClient,
                 timeout_seconds: float = 5.0):
        if not base_url.startswith(("http://", "https://")) or not token:
            raise ValueError("Internal BE URL and Agent token are required")
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.client = client
        self.timeout_seconds = timeout_seconds
        self.calls = 0

    async def _call(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                    body: dict[str, Any] | None = None,
                    idempotency_key: str | None = None) -> dict[str, Any]:
        # 한 조사에서 조회와 보고서 제출을 합쳐 내부 호출을 세 번으로 제한한다.
        if self.calls >= 3:
            raise ToolBudgetFailure("Tool call budget exceeded")
        self.calls += 1
        headers = {"Authorization": f"Bearer {self.token}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            response = await asyncio.wait_for(
                self.client.request(method, self.base_url + path,
                                    headers=headers, params=params, json=body,
                                    timeout=self.timeout_seconds),
                timeout=self.timeout_seconds
            )
            response.raise_for_status()
            envelope = response.json()
        except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
            raise ToolTimeoutFailure("Internal BE request timed out") from exc
        except httpx.HTTPStatusError as exc:
            raise ToolHttpFailure("Internal BE returned an HTTP error") from exc
        except httpx.RequestError as exc:
            raise ToolConnectionFailure("Internal BE connection failed") from exc
        except (ValueError, UnicodeError) as exc:
            raise ToolResponseFailure("Internal BE response is not JSON") from exc
        if not isinstance(envelope, dict) or envelope.get("code") != "0000" or not isinstance(envelope.get("data"), dict):
            raise ToolResponseFailure("Internal BE response envelope is invalid")
        return envelope["data"]

    async def history(self, hold_id: int, attempt_no: int) -> HistoryData:
        data = await self._call("GET", f"/api/v1/internal/fds/holds/{hold_id}/history",
                                params={"attemptNo": attempt_no})
        try:
            value = HistoryData.model_validate(data)
            if value.transferHoldId != hold_id:
                raise ValueError("hold mismatch")
            return value
        except ValueError as exc:
            raise ToolResponseFailure("History response is invalid") from exc

    async def recipient(self, hold_id: int, attempt_no: int) -> RecipientData:
        data = await self._call(
            "GET", f"/api/v1/internal/fds/holds/{hold_id}/recipient-context",
            params={"attemptNo": attempt_no},
        )
        try:
            value = RecipientData.model_validate(data)
            if value.transferHoldId != hold_id:
                raise ValueError("hold mismatch")
            return value
        except ValueError as exc:
            raise ToolResponseFailure("Recipient response is invalid") from exc

    async def submit(self, job: AgentInput, report: Report) -> None:
        if report.transferHoldId != job.transferHoldId or report.attemptNo != job.attemptNo:
            raise ReportFailure("Report execution identity does not match the job")
        body = report.model_dump()
        if _report_size(report) > 16 * 1024:
            raise ReportFailure("Report exceeds size limit")
        try:
            # 같은 조사 재시도는 investigationId를 동일한 멱등 키로 사용한다.
            data = await self._call(
                "PUT", f"/api/v1/internal/fds/investigations/{job.investigationId}/report",
                body=body, idempotency_key=job.investigationId,
            )
        except ToolFailure as exc:
            raise ReportFailure("Report submission failed") from exc
        if data.get("investigationId") != job.investigationId or data.get("status") != "COMPLETED":
            raise ReportFailure("Report acknowledgement is invalid")


def build_graph(tools: ServerTools):
    async def validate_hold_context(state: InvestigationState) -> InvestigationState:
        # BE has already committed HELD and checked customer ownership.
        return state

    async def get_transfer_history(state: InvestigationState) -> InvestigationState:
        job = state["job"]
        return {"history": await tools.history(job.transferHoldId, job.attemptNo)}

    async def assess_information_gap(state: InvestigationState) -> InvestigationState:
        history = state["history"]
        # 이력이 없거나 잘렸거나 비교할 거래가 여러 건이면 수취인 맥락을 추가 조회한다.
        return {"need_recipient": len(history.items) == 0 or history.hasMore or
                len(history.items) >= 2}

    def recipient_route(state: InvestigationState) -> str:
        return "get_recipient_context" if state["need_recipient"] else "synthesize_findings"

    async def get_recipient_context(state: InvestigationState) -> InvestigationState:
        job = state["job"]
        return {"recipient": await tools.recipient(job.transferHoldId, job.attemptNo)}

    async def synthesize_findings(state: InvestigationState) -> InvestigationState:
        job, history = state["job"], state["history"]
        findings: list[Finding] = []
        same = sorted(
            (item for item in history.items
             if item.recipientAccountMasked == job.transferSummary.recipientAccountMasked),
            key=lambda item: item.transferredAt,
        )
        repeat: list[int] | None = None
        current: list[int] = []
        previous_amount: int | None = None
        # 시간순으로 인접한 동일 금액 구간만 규칙적인 분할 이체로 판단한다.
        for item in same:
            if item.amount == previous_amount:
                current.append(item.refId)
            else:
                if len(current) >= 2:
                    repeat = current
                    break
                current = [item.refId]
                previous_amount = item.amount
        if repeat is None and len(current) >= 2:
            repeat = current
        if repeat:
            findings.append(Finding(code="REGULAR_SPLIT_AMOUNTS",
                description="조회된 동일 수취인 이체에서 같은 금액이 반복되었습니다.",
                evidenceTransferIds=repeat[:10], confidence="OBSERVED"))
        recipient = state.get("recipient")
        if recipient and recipient.otherWithdrawalAccountCount > 0:
            findings.append(Finding(code="MULTIPLE_SOURCE_ACCOUNTS",
                description="동일 수취인에게 다른 출금계좌에서도 성공 이체가 확인되었습니다.",
                evidenceTransferIds=[], confidence="OBSERVED"))
        missing = []
        if recipient and recipient.otherWithdrawalAccountCount > 0:
            missing.append("다른 출금계좌 이체는 집계만 조회해 개별 이체 근거 ID를 확인하지 못했습니다.")
        if not history.items:
            missing.append("최근 24시간의 성공 이체가 없어 반복 양상을 확인하지 못했습니다.")
        if history.hasMore:
            missing.append("최근 이력이 100건에서 잘려 전체 반복 양상은 확인하지 못했습니다.")
        if recipient is None:
            missing.append("전체 수취인 거래 맥락은 조회하지 않았습니다.")
        questions = ["이번 송금의 목적과 수취인과의 관계를 확인해 주세요."]
        summary = ("보류 거래의 이력을 조회해 추가 맥락을 확인했습니다."
                   if findings else "보류 거래의 이력을 조회했으나 별도의 추가 발견은 확인되지 않았습니다.")
        return {"report": Report(transferHoldId=job.transferHoldId,
            attemptNo=job.attemptNo, status="COMPLETED",
            secondaryFindings=findings, missingInformation=missing,
            recommendedAction="MANUAL_CUSTOMER_CONFIRMATION",
            suggestedQuestions=questions, summary=summary)}

    async def validate_json_schema(state: InvestigationState) -> InvestigationState:
        report = state["report"]
        validate_report(report, state["history"], state["job"])
        return state

    async def submit_report(state: InvestigationState) -> InvestigationState:
        await tools.submit(state["job"], state["report"])
        return {"submitted": True}

    graph = StateGraph(InvestigationState)
    for name, node in (
        ("validate_hold_context", validate_hold_context),
        ("get_transfer_history", get_transfer_history),
        ("assess_information_gap", assess_information_gap),
        ("get_recipient_context", get_recipient_context),
        ("synthesize_findings", synthesize_findings),
        ("validate_json_schema", validate_json_schema),
        ("submit_report", submit_report),
    ):
        graph.add_node(name, node)
    graph.add_edge(START, "validate_hold_context")
    graph.add_edge("validate_hold_context", "get_transfer_history")
    graph.add_edge("get_transfer_history", "assess_information_gap")
    graph.add_conditional_edges("assess_information_gap", recipient_route)
    graph.add_edge("get_recipient_context", "synthesize_findings")
    graph.add_edge("synthesize_findings", "validate_json_schema")
    graph.add_edge("validate_json_schema", "submit_report")
    graph.add_edge("submit_report", END)
    return graph.compile()


async def run_investigation(job: AgentInput, tools: ServerTools) -> Report:
    state = await build_graph(tools).ainvoke({"job": job})
    if not state.get("submitted"):
        raise ReportFailure("Report not submitted")
    return state["report"]
