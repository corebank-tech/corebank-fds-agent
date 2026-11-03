# AGENTS.md

이 파일은 `corebank-fds-agent`에서 작업하는 코딩 에이전트의 진입점이다.

## 정본과 작업 범위

- P6 계약의 정본은 [corebank-server](https://github.com/corebank-tech/corebank-server)의 `docs/phase2/` 문서다. 이 저장소의 `fds_agent/docs/reference/`는 작업용 복사본이며 계약 변경은 정본 저장소에서 먼저 한다.
- 참고 문서가 서로 어긋나면 corebank-server의 이슈 인수기준, ADR, 규약 문서, 기존 코드 순서로 확인한다. 복사본과 정본의 커밋이 다르면 임의로 합치지 말고 차이를 보고한다.
- 이 저장소는 Python의 A1(합성 데이터·행동 모델), A2(FastAPI 추론), A3(LangGraph 조사 Agent) 작업을 맡는다. Spring Boot API·Flyway·JPA 구현은 corebank-server에서 다룬다.
- [#894](https://github.com/corebank-tech/corebank-server/issues/894)의 피처 명세와 고정 사건 JSON은 이 Python 저장소에 작성한다. 결과 보고에는 파일 경로, 실행 명령, 검증 결과, 커밋 링크를 포함한다.

## P6 불변 계약

- 서버의 A/B 보류 정책은 Python 모델 점수 없이 작동한다. XGBoost 점수는 보조 신호이며 단독으로 `HELD`를 유발하지 않는다. 훅 C에서 Python 서비스를 동기 호출하지 않는다.
- 10분 집계는 `requestedAt - 10분`을 포함하고 종료 시각 상한을 두지 않는다. 현재 미실행 요청은 한 번만 더한다. 세부 판정은 정본의 `p6_fds_policy_cases.md`를 따른다.
- FE 행동 이벤트와 피처의 의미·단위·결측 처리는 `p6_fds_ai_agent_spec.md`, `p6_fds_api_spec.md`와 대조한다. `confirmActiveSeconds`는 visible 구간의 밀리초를 합산한 뒤 마지막에 소수 초를 버린다.
- 합성 데이터에는 난수 시드, 시나리오 원형, 라벨 이유, 피처 버전을 보존한다. 같은 시나리오 원형을 학습·검증·시험에 중복 배치하지 않는다. 망설임 규칙 3개 중 2개를 라벨의 유일한 공식으로 사용하지 않는다.
- 합성 데이터 평가 지표를 실제 사기 탐지 성능이나 사기 확률로 표현하지 않는다.

## 작업과 검증

- 현재 기본 실행 확인 명령은 저장소 루트에서 `python -m fds_agent`다. VS Code 인터프리터는 저장소의 `.venv/Scripts/python.exe`를 사용한다.
- 패키지와 실행 명령을 추가하면 README 및 재현 문서에 설치, 데이터 생성, 학습, 평가, 산출물 경로를 갱신한다. 시드·피처 버전·학습 설정으로 결과를 다시 만들 수 있어야 한다.
- `.venv/`, 비밀값, 실제 고객·계좌 원문을 커밋하지 않는다. 테스트는 계산 경계, 재현성, 분할 누출처럼 결과를 바꿀 수 있는 동작을 검증한다.
- 이 저장소는 현재 `main`에서 작업한다. 다른 브랜치나 PR이 필요해지면 사용자의 작업 방식 변경 지시를 따른다.
