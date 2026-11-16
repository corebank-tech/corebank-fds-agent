# corebank-fds-agent
Python-based FDS investigation agent for Corebank

# P6 계약 문서 복사본
정본 저장소: https://github.com/corebank-tech/corebank-server
원본 경로: docs/phase2/
가져온 커밋: e8acdf2e05a71bd6e5903c68c3607050e16a5991
복사 날짜: 2026-11-04 (KST)

이 디렉터리의 문서는 VS Code 작업을 위한 참고용 복사본이다.
계약을 변경할 때는 corebank-server의 정본을 먼저 수정하고,
복사본을 새 커밋 기준으로 다시 갱신한다.

## #895 합성 행동 데이터

Python 3.11 이상에서 표준 라이브러리만으로 사건 JSONL과 flow별 피처 CSV를 생성한다. 기본 시드·원형·건수·분할은 [설정 파일](fds_agent/synthetic_config.json), 생성 방법과 산출물 경로는 [재현 문서](docs/phase2/p6_synthetic_data_reproduction.md)에 있다. pandas 결측 디코딩 검증까지 실행하려면 테스트 환경에 pandas를 설치한다(검증 버전 3.1.0).

```powershell
.venv/Scripts/python.exe -m pip install pandas==3.1.0  # 선택: 결측 디코딩 검증용
.venv/Scripts/python.exe -m fds_agent.synthetic --config fds_agent/synthetic_config.json --output fds_agent/data/synthetic
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

기본 산출물은 `fds_agent/data/synthetic/cases.jsonl`, `features_train.csv`, `features_validation.csv`, `features_test.csv`, `generation_config.json`, `manifest.json`이다. 기존 기본 실행 확인은 `.venv/Scripts/python.exe -m fds_agent`다.

## #896 행동 모델 학습·평가

[평가 계획](docs/phase2/p6_fds_model_evaluation_plan.md)을 고정한 뒤 #895의 300건을 그대로 사용해 XGBoost 기준 모델과 제한된 후보를 비교한다. [재현·결과 문서](docs/phase2/p6_fds_model_reproduction.md)에 실제 지표와 한계를 기록했다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.train --data fds_agent/data/synthetic --output fds_agent/data/model
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

`fds_agent/data/model/`에 `baseline_model.json`, 선택된 `model.json`, `training_config.json`, `evaluation.json`을 저장한다. `model.json`을 다시 읽어 세 고정 사건 점수를 확인한다. 합성 데이터 지표는 실제 사기 탐지 성능이나 사기 확률이 아니다.

## #896 후속 데이터 개선 실험

[사전 계획](docs/phase2/p6_fds_data_improvement_plan.md)에 고정한 두 단계의 원형 추가 실험은 기존 #895·#896 산출물을 보존한 채 실행한다. [설정](fds_agent/data_improvement_config.json), [실행 코드](fds_agent/improvement.py), [재현·결과 문서](docs/phase2/p6_fds_data_improvement_reproduction.md)를 참고한다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.improvement --config fds_agent/data_improvement_config.json --output fds_agent/data/improvement_v1
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

`fds_agent/data/improvement_v1/`의 `baseline/`, `experiment1/`, `experiment2/`에 단계별 생성 JSONL·CSV·매니페스트·모델·설정·평가를 저장하고, 상위 `comparison.json`에 같은 새 검증·시험셋의 비교 수치를 기록한다.

## 1만 건 행동 원형 확장 비교

[사전 계획](docs/phase2/p6_fds_10k_comparison_plan.md)과 [재현·결과 문서](docs/phase2/p6_fds_10k_comparison_reproduction.md)에 원형별 배분, 공통 평가셋, 해시와 실측 지표를 기록했다. 각 모델에 학습 8,000건·검증 1,000건·시험 1,000건을 사용한다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.scale_10k --config fds_agent/scale_10k_config.json --output fds_agent/data/scale_10k_v1
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

출력 폴더의 `baseline/`과 `expanded/`에 각각 JSONL·CSV·모델·설정·평가가 있으며 상위 `comparison.json`과 `performance.json`에 비교 결과와 자원 측정값이 있다. 실행기는 기존 출력 덮어쓰기를 거부한다. 합성 데이터 분류 성능을 실제 사기 탐지 성능으로 해석하지 않는다.

## 5만 건 행동 원형 확장 비교

각 모델에 총 50,000건(학습 35,000·공통 검증 5,000·공통 시험 10,000)을 생성한다. [사전 계획](docs/phase2/p6_fds_50k_comparison_plan.md), [설정](fds_agent/scale_50k_config.json), [실측·재현 문서](docs/phase2/p6_fds_50k_comparison_reproduction.md)를 참고한다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.scale_50k --config fds_agent/scale_50k_config.json --output fds_agent/data/scale_50k_v1
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

`fds_agent/data/scale_50k_v1/`의 `baseline/`·`expanded/`에 별도 JSONL·CSV·모델·평가 결과가 있고 상위 `comparison.json`·`performance.json`에 비교·자원 측정이 있다. 같은 출력 경로에 재실행하면 덮어쓰기 대신 오류를 낸다.

## 5만 건 확장 모델 추가 난도 평가

저장된 확장 모델을 재학습하지 않고 새 행동 사건 1,000건에 추론한다. [사전 계획](docs/phase2/p6_fds_challenge_evaluation_plan.md), [설정](fds_agent/challenge_config.json), [재현·결과](docs/phase2/p6_fds_challenge_evaluation_reproduction.md)를 참고한다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.challenge --config fds_agent/challenge_config.json --output fds_agent/data/challenge_v1
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

`fds_agent/data/challenge_v1/`에 사건 JSONL, 피처·예측 CSV, 매니페스트와 평가 결과가 있다. 기존 5만 건 모델·데이터·시험 결과는 그대로 유지한다.

## 5만 건 난도 사례 학습 추가 비교

기존 12원형 모델의 학습 35,000건과, 기존 12원형 34,000건에 난도 사례 1,000건을 추가해 학습한 새 모델을 **동일한 새 검증 5,000건·시험 10,000건**에서 비교한다. 기존 난도 사건은 새 모델의 학습 입력이므로 기존 난도 평가 점수를 독립 평가로 사용하지 않는다. [사전 계획](docs/phase2/p6_fds_challenge_training_plan.md), [설정](fds_agent/challenge_training_config.json), [재현·결과](docs/phase2/p6_fds_challenge_training_reproduction.md)를 참고한다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.challenge_training --config fds_agent/challenge_training_config.json --output fds_agent/data/challenge_training_v1
.venv/Scripts/python.exe -m unittest discover -s tests -p test_challenge_training.py -v
```

새 `fds_agent/data/challenge_training_v1/`의 `data/`에 사건 JSONL과 분할별 피처 CSV, 매니페스트를 저장하고 상위에 새 모델·학습 설정·평가 결과를 저장한다. 기존 5만 건 및 난도 평가 파일은 읽기 전용 소스로 사용한다.

## A2-2 저장 모델 추론

난도 사례 학습 비교에서 선택된 기존 12원형 50k 확장 모델을 사용한다. [추론 설정](fds_agent/inference_config.json)에 모델 경로·버전·해시를 고정했고, [재현 문서](docs/phase2/p6_fds_a2_inference_reproduction.md)에 입력 계약, 호출 예시와 검증 방법을 기록했다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m unittest discover -s tests -p test_inference.py -v
```

## A2-3 내부 행동 점수 API

[API 재현 문서](docs/phase2/p6_fds_a2_api_reproduction.md)에 비공개 토큰 설정, 설치·기동·요청 예시와 모델 경로가 있다. 로컬 확인은 아래 명령으로 실행한다. 토큰 값은 저장소에 기록하지 않는다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-api.txt
$env:FDS_SCORE_SERVICE_TOKEN = '<비공개 서비스 토큰>'
.venv/Scripts/python.exe -m uvicorn fds_agent.api:app --host 127.0.0.1 --port 8000
.venv/Scripts/python.exe -m unittest discover -s tests -p test_api.py -v
```

기동 후 Swagger 계약 화면은 `http://127.0.0.1:8000/docs`, OpenAPI JSON은 `http://127.0.0.1:8000/openapi.json`에서 확인한다. 두 내부 API의 JSON 요청 본문, 성공 응답과 계약된 오류 응답을 표시하며 인증 우선 수동 검증 때문에 기본 422는 노출하지 않는다. 조사 실행 계약은 정본 합의 전 제안 상태다. `/redoc`과 브라우저 CORS는 비활성화되어 있으며 배포 프록시는 이 내부 문서 경로를 외부에 공개하지 않는다.

## A3 보류 사건 조사 Agent

LangGraph 조사 실행은 `POST /internal/fds/investigations/run`으로 제공한다. 서버→Python 호출 계약은 현재 [A3 계약 제안·재현 문서](docs/phase2/p6_fds_a3_investigation_contract.md)에 명시했으며 `corebank-server` 정본 합의가 남아 있다. 문서에 별도 조사 실행·Agent Tool 토큰, 기동 명령, 목 BE 계약 테스트와 B4 연동 책임을 기록했다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-api.txt
.venv/Scripts/python.exe -m unittest discover -s tests -p test_investigation_api.py -v
```

## A3-4 O1 통합·운영 검증

[O1 실행 절차](docs/phase2/p6_fds_a3_o1_runbook.md)에 서비스별 토큰, 비밀값 주입, 모델·피처 해시, 시간 제한, 고정 목 사건과 로그·외부 노출 검증 절차를 기록했다. 로컬 Agent가 실행 중이면 합성 토큰을 환경변수에 주입한 뒤 아래 스크립트로 인증 분리와 안전한 오류 응답을 확인한다. 로그·BE·외부 프록시 주소를 전달하지 않은 검사는 `SKIPPED`로 표시된다.

```bash
./scripts/verify_a3_o1.sh \
  --agent-base-url 'http://127.0.0.1:8000'
```

## Python Agent Docker 로컬 실행

이미지는 Python 3.11에서 A2·A3 API와 선택된 `p6-scale-50k-expanded-v1` 모델만 실행한다. 기반 이미지는 `python:3.11.18-slim-bookworm`의 digest로 고정한다. Docker 런타임은 `requirements-runtime.in`의 직접 의존성을 Linux/Python 3.11에서 해시 포함 `requirements-runtime.lock`으로 고정하며 CPU 전용 `xgboost-cpu`를 사용한다. 학습 재현용 `requirements-model.txt`는 변경하지 않는다. 빌드 컨텍스트와 이미지에는 문서·테스트·Git 정보·가상환경·CSV·JSONL·다른 실험 모델·비밀 환경 파일을 포함하지 않는다. Registry push와 EC2 Compose 연결은 B4 완료 후 진행한다.

런타임 잠금 파일은 Docker와 같은 Linux/Python 3.11 환경에서 다음과 같이 갱신한다.

```powershell
docker run --rm --user 0:0 --volume "${PWD}:/work" --workdir /work `
  python:3.11.18-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39 `
  sh -c "python -m pip install pip-tools==7.5.2 && python -m piptools compile --strip-extras --generate-hashes --output-file=requirements-runtime.lock requirements-runtime.in"
```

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

전체 로컬 검증은 이미지를 다시 빌드하고 `pip check`, XGBoost 버전, Python 버전, 비 root 사용자, 모델·피처 해시, 고정 사건 점수, OpenAPI 계약, 포함 파일, 토큰 분리와 이미지 이력을 확인한다. 지정한 컨테이너 이름이 이미 있으면 빌드 전에 실패하며 기존 컨테이너를 보존한다. 정상 실행에서도 스크립트가 생성한 ID와 일치하는 컨테이너만 삭제하고 이미지는 유지한다.

```bash
./scripts/verify_docker_image.sh
```

릴리즈 후보 이미지는 검증된 전체 Git SHA를 OCI revision과 image tag에 함께 고정한다.

```bash
RELEASE_SHA="$(git rev-parse HEAD)"
docker build --build-arg "GIT_SHA=$RELEASE_SHA" -t "corebank-fds-agent:$RELEASE_SHA" .
docker image inspect "corebank-fds-agent:$RELEASE_SHA" \
  --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
```

세 토큰과 `FDS_BE_INTERNAL_BASE_URL`이 유효하면 내부 readiness endpoint `GET /health`가 200을 반환한다. 모델 또는 설정이 준비되지 않으면 503이다. Compose에서는 Agent의 8000번 포트를 호스트에 공개하지 않는다. 이슈 #13의 Compose·Registry·O1 절차는 [통합·릴리즈 준비 문서](docs/phase2/p6_fds_issue13_delivery.md)와 [P5 체크리스트](docs/phase2/p6_fds_p5_release_checklist.md)를 따른다.

Agent는 `corebank-server`와 별도의 Compose 프로젝트로 실행한다. 최초 한 번 공용 external network를 만들고,
Git에서 제외된 `.env.fds-agent`에 서로 다른 세 토큰을 설정한다.

```bash
docker network inspect corebank-fds-shared >/dev/null 2>&1 || \
  docker network create corebank-fds-shared
cp .env.fds-agent.example .env.fds-agent
docker compose up -d --build
docker compose ps
```

BE는 별도 프로젝트에서 같은 `corebank-fds-shared`에 연결한다. 두 프로젝트를 Compose 파일 병합으로 실행하지
않으며, Agent를 중지해도 BE·MySQL·Redis 컨테이너는 유지된다.

IntelliJ에서 BE를 8080 포트로 실행하고 Agent만 Docker로 실행할 때는 로컬 override를 함께 사용한다.
이 구성은 Agent 포트를 loopback에만 공개하고 컨테이너에서 호스트 BE를 호출한다.

```bash
export FDS_AGENT_ENV_FILE="$HOME/corebank-secrets/.env.fds-agent"
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
curl http://127.0.0.1:8000/health
```

이때 IntelliJ BE의 점수·조사 base URL은 모두 `http://127.0.0.1:8000`으로 설정한다. 최종 Compose 통합
검증에서는 `docker-compose.local.yml`을 사용하지 않는다.

2026-11-10 검증 이미지 크기는 `804,037,854`바이트였다. 컨테이너 내부 `pip check`와 고정 C01 점수 `0.008967091329395771` 검증이 통과했다.

이미지 안의 해시는 다음 명령으로 설정값과 직접 비교할 수 있다.

```powershell
docker run --rm corebank-fds-agent:local python -c "import hashlib,json,pathlib; p=pathlib.Path('/app/fds_agent'); c=json.loads((p/'inference_config.json').read_text()); print(hashlib.sha256((p/c['modelPath']).read_bytes()).hexdigest(), c['modelSha256']); print(hashlib.sha256((p/c['featureSchemaPath']).read_bytes()).hexdigest(), c['featureSchemaSha256'])"
```
