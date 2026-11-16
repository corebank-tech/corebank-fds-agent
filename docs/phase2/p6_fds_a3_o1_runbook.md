# A3-4 O1 통합 계약·운영 준비

> 이슈 #13의 실제 Compose 변경안, SHA 이미지 릴리즈, 측정·롤백 절차는 [통합·릴리즈 준비](p6_fds_issue13_delivery.md)와 [P5 릴리즈 체크리스트](p6_fds_p5_release_checklist.md)에 이어서 관리한다. Registry push와 O1 변경은 P5가 수행한다.

## 1. 상태와 정본 경계

P6 정본은 `corebank-server/docs/phase2/p6_fds_ai_agent_spec.md`와 `p6_fds_integration_contract.md`다. 이 저장소의 `docs/reference/`는 작업용 복사본이다. 2026-11-10 확인 시 두 정본과 복사본의 SHA-256은 각각 일치했다.

BE → Python 조사 실행 경로와 입력은 [A3 조사 실행 계약](p6_fds_a3_investigation_contract.md)의 **제안**이다. B4가 정본에 반영하고 합의하기 전에는 확정 계약으로 취급하지 않는다.

## 2. 인증과 비밀값 주입

| 방향 | 용도 | 환경변수 |
|---|---|---|
| BE → Python | 행동 점수 추론 | `FDS_SCORE_SERVICE_TOKEN` |
| BE → Python | 조사 실행 | `FDS_INVESTIGATION_SERVICE_TOKEN` |
| Python → BE | 거래 이력·수취인 맥락·보고서 | `FDS_AGENT_SERVICE_TOKEN` |

세 값은 모두 달라야 한다. 점수 토큰으로 조사 API를 호출하거나 조사·Agent 토큰으로 점수 API를 호출하면 401이어야 한다. Agent 토큰은 BE의 계약된 내부 경로 세 개 외에는 권한이 없어야 한다.

로컬에서는 현재 Git Bash 프로세스에만 값을 주입한다. 아래 값은 합성 검증값이며 운영에 사용하지 않는다.

```bash
export FDS_SCORE_SERVICE_TOKEN='O1-SYNTHETIC-SCORE'
export FDS_INVESTIGATION_SERVICE_TOKEN='O1-SYNTHETIC-INVESTIGATION'
export FDS_AGENT_SERVICE_TOKEN='O1-SYNTHETIC-AGENT'
export FDS_BE_INTERNAL_BASE_URL='http://corebank-server:8080'
```

발표 VM에서는 Git 저장소 밖의 비공개 `env_file`을 BE와 Agent 컨테이너에 읽기 전용으로 주입한다. 실제 값을 문서·Git·Compose YAML·명령 이력·로그에 쓰지 않는다. 값을 바꾸면 `docker compose up -d --force-recreate <service>`로 컨테이너를 재생성한다. `docker restart`는 컨테이너 환경변수를 갱신하지 않는다.

## 2.1 독립 Compose 프로젝트와 공용 네트워크

BE와 Agent는 서로 다른 Compose 프로젝트로 실행한다. BE 프로젝트는 Spring Boot·MySQL·Redis를 관리하고,
Agent 프로젝트는 Python 컨테이너만 관리한다. 두 프로젝트를 한 번의 `docker compose -f ... -f ...` 명령으로
병합하지 않는다.

```bash
docker network inspect corebank-fds-shared >/dev/null 2>&1 || \
  docker network create corebank-fds-shared

cd /path/to/corebank-server
docker compose -f docker-compose.yml -f docker-compose.fds.yml up -d

cd /path/to/corebank-fds-agent
docker compose up -d --build
```

두 Compose 파일은 이름이 고정된 external network `corebank-fds-shared`에 각각
`corebank-server`, `corebank-fds-agent` DNS alias를 등록한다. BE의 기존 DB용 `corebank-net`은 그대로
유지한다. 독립 프로젝트 사이에는 `depends_on`을 사용할 수 없으므로 어느 한쪽이 먼저 기동돼도 상대 서비스의
일시적 부재를 장애 계약에 따라 처리해야 한다.

## 3. 설치·기동·확인·종료

### 3.1 IntelliJ BE와 Docker Agent

로컬에서 Spring Boot를 IntelliJ로 실행하고 Agent만 Docker로 실행할 때는 로컬 override를 병합한다.

```bash
export FDS_AGENT_ENV_FILE="$HOME/corebank-secrets/.env.fds-agent"
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
curl http://127.0.0.1:8000/health
```

로컬 override는 Agent의 `FDS_BE_INTERNAL_BASE_URL`을 `http://host.docker.internal:8080`으로 바꾸고
`127.0.0.1:8000`만 호스트에 공개한다. IntelliJ BE에는 다음 값을 설정한다.

```text
APP_FDS_SCORE_BASE_URL=http://127.0.0.1:8000
APP_FDS_INVESTIGATION_BASE_URL=http://127.0.0.1:8000
```

O1 및 두 서비스 Compose 통합에서는 로컬 override를 사용하지 않으며 Agent 포트를 호스트에 공개하지 않는다.

### 3.2 Python 프로세스 직접 실행

```bash
.venv/Scripts/python.exe -m pip install -r requirements-api.txt
.venv/Scripts/python.exe -m uvicorn fds_agent.api:app --host 127.0.0.1 --port 8000 --log-level info
```

별도 Git Bash에서 인증과 안전한 오류 응답을 확인한다.

```bash
./scripts/verify_a3_o1.sh \
  --agent-base-url 'http://127.0.0.1:8000'
```

기동 터미널에서 `Ctrl+C`로 종료한다. 계약 확인용 Swagger는 `http://127.0.0.1:8000/docs`, OpenAPI JSON은 `http://127.0.0.1:8000/openapi.json`에서 확인한다. 인증 없는 내부 API 요청이 401을 반환하면 HTTP 프로세스가 응답하며 내부 실행 경로가 인증으로 보호된다는 뜻이다. Compose·프록시는 Swagger와 내부 API 경로를 외부에 공개하지 않는다.

## 4. 모델·피처·계약 버전

| 항목 | 고정값 |
|---|---|
| 모델 | `fds_agent/data/scale_50k_v1/expanded/model.json` |
| 모델 버전 | `p6-scale-50k-expanded-v1` |
| 모델 SHA-256 | `c0e7d6b29b6ef6ca4f211b83851d1e9632b9347b5dd7b636400f0fe141c7fbfe` |
| 피처 버전 | `p6-behavior-v1` |
| 피처 명세 SHA-256 | `ab7f4e85c35de026829d1c86a1f299e85800947145fe439e20bd313fc9894458` |
| 정본 AI 명세 SHA-256 | `59d6e95957bd3a064d38c268ff8473f6f7a379cf92263320e61033f648af1321` |
| 정본 연동 계약 SHA-256 | `6bb682d04222352d207534733fb93afc521c2b01b404d500f93c3b389ca4f838` |

실행 설정의 정본은 `fds_agent/inference_config.json`이다. 기동할 때 모델·피처 파일의 해시와 학습 설정을 다시 검증한다. 이 출력은 설계한 합성 행동 데이터의 분류 점수이며 실제 사기 확률이나 실제 고객 사기 탐지 성능이 아니다.

## 5. 시간·재시도·저장 책임

| 구간 | 제한·책임 |
|---|---|
| 점수 추론 | Python 요청당 3초 |
| Agent → BE 내부 호출 | 호출당 5초, 한 조사에서 최대 3회 |
| 조사 실행 | 시도당 60초 |
| 조사 재시도 | BE가 같은 `investigationId`로 즉시·1분·5분 뒤 총 3회 |
| 상태·보고서 저장 | BE B4가 내구성·멱등성을 보장 |

Python은 자동 재시도하지 않고 조사 작업·점수·보고서를 로컬에 저장하지 않는다. 보고서 제출에는 `Idempotency-Key: <investigationId>`를 사용한다.

## 6. 고정 목 사건

기계 판독 입력과 기대값은 `docs/phase2/fixtures/o1_investigation_cases.json`에 고정한다.

| 사건 | 예상 호출 | 예상 결과 |
|---|---|---|
| `tool1_only` | history → report, 2회 | 200 `COMPLETED`, 추가 발견 없음 |
| `tool2_required` | history → recipient-context → report, 3회 | 200 `COMPLETED`, 반복 금액·다른 출금계좌 발견 |
| `score_unavailable` | history → report, 2회 | 점수 없이 200 `COMPLETED` |
| `tool_timeout` | history, 1회 | 502 `INVESTIGATION_FAILED` |
| `unknown_evidence` | history → report, 2회 | BE가 미조회 근거 ID를 거부해 502 |
| `duplicate_investigation` | 각 시도 history → report | 같은 조사 ID·멱등 키 사용 |

`unknown_evidence`는 Python의 결정적 보고서 생성기가 만들지 않는 입력을 BE 방어 경계에서 재현하는 사건이다. 실제 BE는 보고서 근거 ID를 자체 조회 결과와 다시 대조해야 한다.

## 7. 로그 마스킹 검증

검증 스크립트는 합성 원문 계좌 `123456789012`와 marker를 포함한 잘못된 요청을 보내고 응답을 검사한다. 로그 파일을 지정하면 토큰·원문 계좌·요청 marker·`Traceback`도 검색한다.

```bash
./scripts/verify_a3_o1.sh \
  --agent-base-url 'http://127.0.0.1:8000' \
  --log-path '.tmp/o1-agent.log;.tmp/o1-be.log;.tmp/o1-proxy.log'
```

Compose 환경에서는 독립 프로젝트별 로그를 각각 저장한다.

```bash
docker compose -p corebank-fds-agent logs --no-color corebank-fds-agent >.tmp/o1-agent.log 2>&1
docker compose -p corebank-server logs --no-color corebank-server >.tmp/o1-be.log 2>&1
./scripts/verify_a3_o1.sh --log-path '.tmp/o1-agent.log;.tmp/o1-be.log'
```

Nginx 등 리버스 프록시의 access/error 로그도 `--log-path`로 전달한다. 토큰, 원문 계좌번호, 요청 전체 본문, 보고서 자유 텍스트와 내부 스택 추적이 발견되면 실패다. 로그 파일을 전달하지 않으면 검사는 `SKIPPED`다.

## 8. 내부 네트워크 노출 검증

BE와 Agent는 서로 독립된 Compose 프로젝트에서 실행하고 공용 external bridge `corebank-fds-shared`를 통해 서비스 이름으로 통신한다. 직접 포트를 호스트에 공개하지 않는다. 외부 프록시는 `/internal/fds/**`와 `/api/v1/internal/fds/**`를 라우팅하지 않아야 한다.

```bash
./scripts/verify_a3_o1.sh \
  --external-base-url 'https://<발표-호스트>'
```

외부 주소에서 내부 경로가 401을 반환하면 경로가 외부에 도달한 것이므로 실패다. 403 또는 404처럼 프록시가 차단해야 통과한다. 외부 주소를 주지 않으면 `SKIPPED`다.

## 9. B4 연동 상태와 O1 인계

B4의 조사 작업 저장, `attemptNo` 펜싱, 재시도, Tool snapshot, 보고서 멱등 저장과 `HELD` 유지 코드는 현재 BE에 구현돼 있다. 2026-11-15 로컬 Compose에서 `prod,qa-seed`로 실제 `PENDING → RUNNING → COMPLETED`, 두 Tool snapshot과 보고서 저장을 확인했다. 세부 증거와 미검증 범위는 [이슈 #13 전달 문서](p6_fds_issue13_delivery.md)에 기록한다.

O1 Registry push, 실제 Compose 반영, reverse proxy 차단, 자원 측정과 실제 롤백은 P5가 [릴리즈 체크리스트](p6_fds_p5_release_checklist.md)로 수행한다. 로컬 결과를 O1 배포 통과로 표시하지 않는다.

## 10. Python Agent 이미지 로컬 검증

저장소 루트의 `Dockerfile`은 `python:3.11.18-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39`를 기반으로 A2·A3 실행 모듈, 추론 설정·피처 명세와 선택된 50k 확장 모델·학습 설정만 복사한다. Docker 런타임은 `requirements-runtime.in`에서 생성한 해시 포함 `requirements-runtime.lock`으로 직접·전이 의존성을 고정하고 CPU 전용 `xgboost-cpu==3.2.0`을 사용한다. 로컬 학습 재현용 `requirements-model.txt`는 이미지 설치 입력으로 사용하지 않는다. `.dockerignore`의 허용 목록은 `.git`, `.venv`, `docs`, `tests`, 캐시, 비밀 파일, CSV·JSONL, 선택하지 않은 모델과 실험 산출물이 빌드 컨텍스트에 들어가지 않게 한다. 컨테이너는 UID/GID `10001`로 실행하고 8000번 포트는 이미지 메타데이터에만 선언한다.

잠금 파일은 Docker와 동일한 Linux/Python 3.11 기반 이미지에서 `pip-tools==7.5.2`의 `pip-compile --strip-extras --generate-hashes`로 갱신한다. 정확한 명령은 README에 기록되어 있다.

```bash
docker build -t corebank-fds-agent:local .

docker run --detach --rm --name corebank-fds-agent-local \
  --publish '127.0.0.1:18080:8000' \
  --env 'FDS_SCORE_SERVICE_TOKEN=O1-SYNTHETIC-SCORE' \
  --env 'FDS_INVESTIGATION_SERVICE_TOKEN=O1-SYNTHETIC-INVESTIGATION' \
  --env 'FDS_AGENT_SERVICE_TOKEN=O1-SYNTHETIC-AGENT' \
  --env 'FDS_BE_INTERNAL_BASE_URL=http://synthetic-be.invalid' \
  corebank-fds-agent:local

docker rm --force corebank-fds-agent-local
```

실제 토큰과 BE 주소는 이미지의 `ARG`, `ENV`, label 또는 layer에 넣지 않고 컨테이너 생성 시 비공개 `env_file`로 주입한다. 위 명령의 값은 로컬 검증 전용 합성값이다.

모델·피처 해시와 이미지 실행 조건은 자동 스크립트로 확인한다.

```bash
./scripts/verify_docker_image.sh
```

스크립트는 Python 3.11, 비 root 실행, `pip check`, XGBoost import, Uvicorn 기동, 인증 없는 요청 401, 세 토큰의 교차 사용 거부, 저장 모델의 고정 점수, 설정과 산출물 SHA-256, Swagger 요청·성공·오류 계약, 파일 허용 목록과 `docker history`의 합성 비밀값 부재를 확인한다. 지정한 컨테이너 이름이 실행 중이거나 중지된 상태로 이미 존재하면 빌드 전에 실패하고 해당 컨테이너를 보존한다. 정상 검증 후에는 스크립트가 생성한 ID와 일치하는 전용 컨테이너만 삭제하고 `corebank-fds-agent:local` 이미지는 남긴다.

2026-11-10 로컬 빌드와 자동 검증이 성공했다. 최종 이미지의 Python은 3.11.18이고 컨테이너 UID는 10001이었다. `pip check`, XGBoost 3.2.0 import, 모델 버전 `p6-scale-50k-expanded-v1`, 피처 버전 `p6-behavior-v1`, 두 SHA-256과 고정 C01 점수 `0.008967091329395771` 검증이 통과했다. 두 API의 Swagger 요청·응답 계약과 인증 분리도 확인했다. CPU 전용 최종 이미지 크기는 804,037,854바이트이며 주요 애플리케이션 의존성 레이어는 약 476MB다.

Registry push, EC2 배포, `corebank-server`의 external network 연결·프록시 연결은 이 이미지 검증의 범위 밖이며 B4 완료 후 수행한다.
