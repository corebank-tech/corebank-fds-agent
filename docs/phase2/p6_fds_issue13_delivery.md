# 이슈 #13 Python Agent Compose 통합·릴리즈 준비

## 요구사항 대조표

| 요구사항 | 현재 구현 상태 | 수정 저장소·파일 | 검증 방법 | 릴리즈 전 검증 | O1 배포 후 검증 |
|---|---|---|---|---|---|
| A3 리뷰 결함과 회귀 | A2·A3 테스트와 Docker 검증 스크립트 존재 | `corebank-fds-agent` 코드·테스트 | 전체 테스트, 이미지 검증 | 가능 | 불필요 |
| 세 토큰 분리 | Python과 BE가 세 환경변수를 사용 | 양쪽 Compose·API 테스트 | 교차 사용 401, 설정 오류 health 503 | 가능 | 재확인 |
| Agent healthcheck | `/health`와 이미지 healthcheck 추가 | `fds_agent/api.py`, `Dockerfile` | 정상 200, 설정·모델 오류 503 | 가능 | 필요 |
| BE↔Agent 사설 통신 | 독립 Compose와 공용 external network 구성 | 양쪽 Compose | Compose DNS와 실제 HTTP 흐름 | 가능 | 필요 |
| 점수·조사 통합 | 양쪽 클라이언트·API 구현 완료 | 양쪽 테스트·Compose | 점수 저장, Tool·callback, 상태 전이 | 환경 의존 | 필요 |
| 장애·멱등성 | 단위·계약 테스트 존재 | 양쪽 테스트 | 타임아웃, 세대, 멱등 키, 충돌 테스트 | 가능 | 재기동 실측 필요 |
| 재현 이미지 | 고정 Python·base digest·lock·비루트 | `Dockerfile`, 검증 스크립트 | build, `pip check`, 해시, history | 가능 | digest 재확인 |
| 커밋 SHA 식별 | OCI revision label과 SHA 태그 절차 추가 | `Dockerfile`, 런북 | image inspect | 가능 | Registry digest 필요 |
| 외부 접근 차단 | Agent에 `ports`가 없고 내부 network만 사용 | Compose 변경안 | `docker compose config`, 외부 curl 실패 | 구성 확인 | 실측 필요 |
| 로그·자원 측정 | 명령과 판정 기준을 런북에 고정 | O1 런북·P5 체크리스트 | 금지 문자열 검색, `docker stats` | 절차 검토 | 실측 필요 |
| 롤백 | 이전 Compose·image 복원 절차 작성 | O1 런북 | 로컬 dry run | 부분 가능 | 실제 검증 필요 |

## 확정된 환경변수

| 위치 | 이름 | 용도 |
|---|---|---|
| BE·Python | `FDS_SCORE_SERVICE_TOKEN` | BE → Python 점수 추론 |
| BE·Python | `FDS_INVESTIGATION_SERVICE_TOKEN` | BE → Python 조사 실행 |
| BE·Python | `FDS_AGENT_SERVICE_TOKEN` | Python → BE Tool·보고서 |
| Python | `FDS_BE_INTERNAL_BASE_URL` | `http://corebank-server:8080` |
| BE | `APP_FDS_SCORE_BASE_URL` | `http://corebank-fds-agent:8000` |
| BE | `APP_FDS_INVESTIGATION_BASE_URL` | `http://corebank-fds-agent:8000` |

`COREBANK_API_BASE_URL`은 현재 구현의 환경변수가 아니다. 실제 세 토큰은 Git 외부 파일에 서로 다른 값으로 저장한다. 빈 값, 공백, CR/LF가 든 값과 중복된 값은 정상 준비 상태로 인정하지 않는다.

## 로컬 실행

Python 3.11과 저장소 `.venv`를 사용한다.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-runtime.lock
$env:FDS_SCORE_SERVICE_TOKEN='<local-score-secret>'
$env:FDS_INVESTIGATION_SERVICE_TOKEN='<local-investigation-secret>'
$env:FDS_AGENT_SERVICE_TOKEN='<local-agent-secret>'
$env:FDS_BE_INTERNAL_BASE_URL='http://127.0.0.1:8080'
.venv\Scripts\python.exe -m uvicorn fds_agent.api:app --host 127.0.0.1 --port 8000
Invoke-WebRequest http://127.0.0.1:8000/health
```

BE는 같은 세 토큰과 아래 값을 주입해 실행한다.

```powershell
$env:APP_FDS_POLICY_ENABLED='true'
$env:APP_FDS_SCORE_ENABLED='true'
$env:APP_FDS_SCORE_BASE_URL='http://127.0.0.1:8000'
$env:APP_FDS_INVESTIGATION_ENABLED='true'
$env:APP_FDS_INVESTIGATION_BASE_URL='http://127.0.0.1:8000'
.\gradlew.bat bootRun
```

모델과 피처 해시는 `fds_agent/inference_config.json`의 값과 실제 파일을 대조한다. 행동 점수는 합성 행동 모델의 보조 신호이며 사기 확률이나 보류 조건이 아니다.

## Registry 릴리즈 입력

`<REGISTRY>/<NAMESPACE>/corebank-fds-agent`는 P5가 실제 권한과 repository를 확인해 채운다. `latest`는 동일 배포물을 다시 특정할 수 없으므로 사용하지 않는다.

```bash
git rev-parse HEAD
export RELEASE_SHA='<FULL_VERIFIED_GIT_SHA>'
export AGENT_IMAGE='<REGISTRY>/<NAMESPACE>/corebank-fds-agent'
docker build --build-arg GIT_SHA="$RELEASE_SHA" -t "$AGENT_IMAGE:$RELEASE_SHA" .
./scripts/verify_docker_image.sh --image "$AGENT_IMAGE:$RELEASE_SHA"
docker image inspect "$AGENT_IMAGE:$RELEASE_SHA" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
docker login '<REGISTRY>'
docker push "$AGENT_IMAGE:$RELEASE_SHA"
docker image inspect "$AGENT_IMAGE:$RELEASE_SHA" --format '{{json .RepoDigests}}'
```

앞의 build·검증은 작업자가 수행한다. `docker login`, `push`, O1 반영은 P5 릴리즈 단계다.

## O1 확인된 값과 미확정 값

- 기존 EC2 Compose 문서 경로: `/home/ubuntu/corebank/docker-compose.yml`
- BE 내부 network 이름: `corebank-net`
- BE↔Agent 공용 external network 이름: `corebank-fds-shared`
- 팀 QA 프로필 계약: `prod,qa-seed`
- 현재 실행 중인 O1 프로필: **P5가 배포 직전 컨테이너 inspect로 확인**
- Agent Registry repository·env file 실제 경로·프록시 구성: **문서에서 확인되지 않아 P5 확인 필요**

현재 프로필이 `prod,qa-seed`이면 그대로 전달한다. `prod`이면 근거 없이 `qa-seed`를 추가하지 않는다. QA seed는 Spring 프로필이며 Python Agent 설정이 아니다.

## 완료 상태 분류

- **로컬 검증 완료:** Python 계약·토큰 교차 거부·모델/피처 해시·이미지 구성·Compose 정적 구성.
- **코드·구성 완료, P5 릴리즈 후 확인 필요:** O1 health, 내부 상호 호출, 외부 접근 차단, 로그, 재기동, 자원·지연 측정.
- **외부 정보 또는 권한 필요:** Registry 주소/권한, O1 env file 경로, 현재 프로필, 실제 reverse proxy 설정.
- **미완료로 유지:** Registry push, O1 Compose 적용, 실제 O1 롤백과 EC2 공동 운영/분리 최종 결정.

BE와 Agent는 독립 Compose 프로젝트로 배포한다. Agent 저장소의 Compose는 Python 컨테이너만 소유하며,
BE 저장소의 FDS override는 `corebank-server`를 `corebank-fds-shared`에 추가 연결할 뿐 Agent 컨테이너를
생성하지 않는다. 두 프로젝트의 중지·삭제 명령은 상대 프로젝트의 컨테이너에 영향을 주지 않는다.

## 2026-11-15 로컬 Compose 검증 결과

- 당시 통합 검증은 두 서비스를 같은 `corebank-net`에 연결해 수행했다. 이후 배포 구성은 독립 Compose 프로젝트와 `corebank-fds-shared` external network로 분리했으며, Agent의 호스트 포트 비공개 계약은 유지한다.
- BE 컨테이너에서 `http://corebank-fds-agent:8000/health`를 호출해 서비스 이름 DNS와 사설 HTTP 통신을 확인했다.
- `prod,qa-seed`로 기동해 기존 프로필을 유지했다. 이 값은 로컬 검증값이며 O1의 현재 값은 배포 직전 P5가 다시 확인한다.
- QA seed의 실제 조사 작업이 `PENDING → RUNNING → COMPLETED`로 전이됐고, 거래 이력 6건, 수취인 snapshot 1건과 보고서 1건이 저장됐다.
- 첫 통합에서 스케줄러 조건부 등록과 Tool 시각 오프셋 불일치를 발견해 BE 변경안에서 수정했다. 실패한 시도는 동일 `investigationId`와 증가한 `attemptNo`로 재시도됐고 세 번째 시도에서 완료됐다.
- **보안 음성 검증 통과:** 점수·조사 토큰으로 BE Tool을 호출하면 의도대로 401이 반환돼 용도 외 토큰 사용이 차단됐다.
- **정상 연동 통과:** 활성 `attemptNo`에서 Agent 토큰으로 Tool 조회와 보고서 callback이 성공했고 Python 조사 API가 200을 반환했다. 완료된 실행 세대를 같은 `attemptNo`로 다시 조회하면 의도대로 404가 반환돼 늦은 요청이 차단됐다.
- **로그 보안 검증 통과:** BE와 Agent 로그에서 세 합성 토큰을 검색했으며 검출되지 않았다. 토큰 미검출이 정상 결과다.
- QA seed에는 새 행동 점수 대상이 없어 BE 스케줄러가 Python 점수를 저장하는 실제 DB 흐름은 실행하지 못했다. Python 모델 점수 HTTP와 BE 점수 클라이언트 계약은 각각의 자동 테스트로 검증했으며, O1 스모크에서 실제 저장을 확인한다.
- 검증용 BE와 Agent 컨테이너만 삭제했고 기존 MySQL·Redis는 유지했다.

