# A2-3 내부 행동 점수 API 재현

## 범위와 산출물

정본은 `corebank-server/docs/phase2/p6_fds_api_spec.md` §12다. Python 앱은 `fds_agent/api.py`, 고정 모델 설정은 `fds_agent/inference_config.json`, 저장 모델은 `fds_agent/data/scale_50k_v1/expanded/model.json`이다. 모델은 기존 12원형 50k 확장 모델이며 점수는 합성 행동 신호이지 실제 사기 확률이 아니다. API는 보류 사건이나 점수를 저장하지 않는다.

## 설치·기동

저장소 루트의 PowerShell에서 아래 명령을 실행한다. `FDS_SCORE_SERVICE_TOKEN`에는 Git에 저장하지 않은 별도의 긴 비밀값을 설정한다. 기존 Agent→BE 토큰과 재사용하지 않는다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-api.txt
$env:FDS_SCORE_SERVICE_TOKEN = '<비공개 서비스 토큰>'
.venv/Scripts/python.exe -m uvicorn fds_agent.api:app --host 127.0.0.1 --port 8000
```

`127.0.0.1`은 로컬 검증용이다. 배포 시 사설 Compose 네트워크에서만 BE가 접근하게 하고 외부 프록시 경로를 만들지 않는다. 다른 호스트에 둘 때 내부 TLS를 적용한다. 토큰이 없으면 내부 API 요청은 401로 거부된다. 계약 확인을 위해 `/docs`와 `/openapi.json`에 JSON 요청 본문, 성공 응답과 400·401·409·500·503·504 오류 응답을 제공한다. 인증을 본문 검증보다 먼저 수행하는 런타임 동작을 유지하기 위해 기본 422는 계약에 표시하지 않는다. 브라우저 CORS와 `/redoc`은 제공하지 않으며 배포 프록시는 내부 API와 Swagger 경로를 외부에 공개하지 않는다.

## 요청

```powershell
$headers = @{ Authorization = "Bearer $env:FDS_SCORE_SERVICE_TOKEN" }
$body = '{"transferHoldId":123,"flowId":"3f1c2b7e-8a4d-4f0e-9c1a-2b6d5e7f8a90","featureVersion":"p6-behavior-v1","features":{"backCount":1,"amountRevisionCount":2,"confirmActiveSeconds":71,"recipientConfirmSeconds":15,"totalFlowSeconds":100}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/internal/fds/behavior-score/predict -Headers $headers -ContentType 'application/json' -Body $body
```

성공 응답은 `code=0000`과 `data.transferHoldId`, `flowId`, `behaviorRiskScore`, `modelVersion`, `featureVersion`을 포함한다. 오류는 `code`, `message`, `data=null`을 반환한다. 입력 오류 400, 인증 401, 피처 버전 불일치 409, 모델 미가용 503, Python 추론 3초 초과 504, 기타 추론 실패 500을 구분한다. BE 호출 제한은 연결 1초·전체 5초이며 BE에서 별도로 구현한다. 시간 초과 시 Python에서 진행 중인 순수 추론 스레드는 완료될 수 있으나 요청은 504로 끝나고 사건 상태를 변경하지 않는다.

## 검증

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests -p test_api.py -v
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

API 테스트는 정상·결측·입력 오류·버전 불일치·모델 부재·추론 실패·시간 초과·인증 실패를 검증한다. BE 조사 워커 호출과 `PENDING → AVAILABLE/UNAVAILABLE` 저장, 보류·조사 독립성은 `corebank-server` 담당 구현에서 별도로 통합 검증해야 한다.

Docker 런타임은 CPU 전용 `xgboost-cpu==3.2.0`과 직접·전이 의존성을 해시 포함 `requirements-runtime.lock`으로 설치한다. `requirements-model.txt`는 로컬 학습 재현용이다. 이미지 검증은 다음 명령으로 `pip check`, 모델 로딩, 기록된 고정 점수와 OpenAPI 스키마까지 확인한다.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/verify_docker_image.ps1
```
