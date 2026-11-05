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
