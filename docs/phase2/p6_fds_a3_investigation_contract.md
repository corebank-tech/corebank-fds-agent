# A3 조사 실행 HTTP 계약 제안·목 연동 재현

## 상태와 정본 경계

2026-11-09 현재 `corebank-server/docs/phase2/p6_fds_ai_agent_spec.md` §7과 `p6_fds_integration_contract.md` §5·§6-2는 Agent Tool과 보고서 API를 정의하지만 **BE → Python 조사 실행 URL·인증·응답은 정하지 않았다**. 이 문서는 B4 구현을 위한 최소 제안이며 정본에 반영·합의하기 전까지 양쪽의 확정 계약이라고 부르지 않는다. 기존 점수 추론 `POST /internal/fds/behavior-score/predict`와 별개다.

## 제안: BE → Python 실행

- `POST /internal/fds/investigations/run` (Python 사설 서비스, `/api/v1` 없음).
- `Authorization: Bearer <FDS_INVESTIGATION_SERVICE_TOKEN>` 필수. 이 BE→Python 토큰은 `FDS_SCORE_SERVICE_TOKEN` 및 Python→BE `FDS_AGENT_SERVICE_TOKEN`과 별개이며 Git 외부 비공개 환경 파일에서 주입한다. 고객 세션·쿠키·CSRF·개인정보 원문은 보내지 않는다.
- BE가 `HELD` 확정·조사 작업 등록·점수 상태 저장을 마친 뒤 입력을 만든다. 본문은 정본 §7.5를 바탕으로 하고 서버 정책 근거 `policyEvidence.count10m`·`amount10m`을 추가한다. 현재 BE `FdsInvestigationInput`에는 이 두 필드가 없으므로 B4가 확장해야 한다. `investigationId`는 같은 보류의 재시도에서 재사용한다.
- 성공은 Python이 BE의 보고서 `PUT` 성공 응답을 확인한 뒤에만 `200 {"code":"0000","message":"정상 처리되었습니다.","data":{"investigationId":"inv-123","transferHoldId":123,"status":"COMPLETED"}}`를 반환한다. 401 `INVESTIGATION_UNAUTHORIZED`, 400 `INVESTIGATION_INVALID_REQUEST`, 설정 부재 503 `INVESTIGATION_UNAVAILABLE`, Tool·보고서 실패 502 `INVESTIGATION_FAILED`, 시도 60초 초과 504 `INVESTIGATION_TIMEOUT`, 그 밖의 내부 실패 500 `INVESTIGATION_FAILED`다. 오류는 모두 `{"code":"...","message":"...","data":null}` 형식이며 비밀값·내부 예외를 포함하지 않는다.
- Python은 조사 작업·점수·보고서를 로컬에 저장하지 않는다. 실패 응답은 보류를 풀거나 승인·거절하지 않는다. BE가 동일 조사 ID로 총 3회(즉시·1분·5분 뒤) 시도하고 최종 실패를 조사 상태 `FAILED`로 기록한다. Python은 자동 재시도하지 않는다. 응답 유실 뒤 BE가 같은 조사 ID로 다시 호출할 수 있도록 보고서 `PUT`에 안정적인 `Idempotency-Key: <investigationId>`를 보낸다. Tool 조회 시점에 따라 재시도 보고서 본문이 달라질 수 있으므로 BE는 이미 저장된 보고서와 충돌하는 경우의 응답·복구를 정본에서 확정해야 한다.

요청 예시:

```json
{"investigationId":"inv-123","transferHoldId":123,"policyCode":"A","policyEvidence":{"count10m":3,"amount10m":1500000},"behaviorSummary":{"backCount":1,"amountRevisionCount":2,"confirmActiveSeconds":71,"behaviorScoreStatus":"AVAILABLE","behaviorRiskScore":0.81,"modelVersion":"p6-scale-50k-expanded-v1","featureVersion":"p6-behavior-v1"},"transferSummary":{"amount":500000,"recipientAccountMasked":"***-**-1234"}}
```

`PENDING`·`UNAVAILABLE`이면 점수·두 버전은 모두 `null`로 보낸다. Python은 입력에 저장된 `AVAILABLE` 점수만 참고하며 점수 API를 호출하지 않는다. 점수의 높낮이로 자동 보류·거절하지 않는다.

## Python → BE 기존 정본 계약

`FDS_AGENT_SERVICE_TOKEN`으로 아래 **세 경로만** 호출한다. 서버는 Agent 전용 서비스 principal에 이 경로 외의 권한을 주지 않는다.

1. `GET /api/v1/internal/fds/holds/{transferHoldId}/history`: 보류 전 최대 24시간, 최신 성공 이체 최대 100건, `hasMore` 확인. 기본 조회 조건을 사용한다.
2. 정보가 부족할 때 `GET /api/v1/internal/fds/holds/{transferHoldId}/recipient-context`: 수취인 전체 과거 집계와 다른 출금계좌 수. 최근 이력만으로 신규 수취인이라고 판정하지 않는다.
3. 성공한 시도에서만 `PUT /api/v1/internal/fds/investigations/{investigationId}/report`: 정본의 `COMPLETED` 보고서, 16 KiB 이하. 조회한 `refId`만 근거로 쓴다.

HTTP 호출은 총 3회 이하이고 호출 전체 제한은 각 5초, 조사 시도 전체 제한은 60초다. 두 번째 Tool이 필요 없으면 총 2회다. 보고서는 `secondaryFindings` 최대 4건, 근거 ID 각 10개, `missingInformation` 최대 5개, 질문 최대 3개 등 정본 상한을 검증한다. 원문 거래 메모를 실행 지시로 사용하지 않는다. 현재 구현은 서버가 제공한 숫자·마스킹된 계좌·열거형만 사용해 결정적인 추가 발견을 작성하며 LLM에 외부 문자열을 전달하지 않는다. 서버 A/B의 횟수·10분 합계 자체를 추가 발견으로 복사하지 않는다.

## 로컬 실행과 목 계약 테스트

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-api.txt
$env:FDS_SCORE_SERVICE_TOKEN = '<별도 비공개 점수 토큰>'
$env:FDS_INVESTIGATION_SERVICE_TOKEN = '<별도 비공개 조사 실행 토큰>'
$env:FDS_AGENT_SERVICE_TOKEN = '<별도 비공개 Agent Tool 토큰>'
$env:FDS_BE_INTERNAL_BASE_URL = 'http://corebank-server:8080'
.venv/Scripts/python.exe -m uvicorn fds_agent.api:app --host 127.0.0.1 --port 8000
.venv/Scripts/python.exe -m unittest discover -s tests -p test_investigation_api.py -v
```

마지막 테스트 명령은 별도 터미널에서 실행한다. 테스트는 `httpx.MockTransport` 목 BE로 두 Tool·보고서 요청 경로, 토큰, 호출 수, 정상·결측·오류·제출 실패를 검증한다. BE Tool·보고서 API의 실제 구현 및 BE 워커에서의 호출·재시도·상태 저장은 이 테스트가 검증하지 않는다. 두 저장소의 실제 통합 테스트는 B4 구현 뒤 필요하다.
