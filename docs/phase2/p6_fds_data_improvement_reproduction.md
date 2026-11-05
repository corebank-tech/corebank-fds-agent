# P6 행동 데이터 개선 실험 재현 결과

## 범위와 방법

[사전 계획](./p6_fds_data_improvement_plan.md)을 데이터 생성·시험 평가 전에 작성했다. [설정](../../fds_agent/data_improvement_config.json)의 버전 `p6-improvement-v1`, 생성 시드 8962, 학습 시드 896, 원형당 20건을 사용했다. 기존 #895의 6개 학습·4개 검증 원형을 출발점으로 하고, **기존 #896 시험 원형은 사용하지 않았다.** 세 단계 모두 새로운 동일 검증 80건과 사전에 고정한 새로운 동일 시험 120건을 사용한다. 실험 1에는 학습 원형 4개, 실험 2에는 학습 원형 2개만 누적해 추가한다. 생성기는 [synthetic.py](../../fds_agent/synthetic.py)의 동일 계산·검증 경로이며 수취인 확인 시간 ±2초, 활성 체류 ±1,500밀리초 범위의 고정 시드 변형을 적용한다. 원형마다 복귀·수정 횟수와 이벤트 순서는 설정대로 유지된다.

모델 입력은 [feature_schema.json](../../fds_agent/feature_schema.json)의 동일한 다섯 피처와 순서이며 JSON `null`→CSV 빈 필드→`np.nan` 규칙을 유지한다. 모델은 [기존 #896 기준 설정](../../fds_agent/data/model/training_config.json)의 XGBoost 40개 트리·깊이 2·학습률 0.1·시드 896·임계값 0.5를 그대로 사용한다. 추가 튜닝은 하지 않았다. 원형·라벨 이유·flow ID·정책 결과는 입력에 넣지 않는다. 서버의 정책 A/B는 행동 모델 점수와 독립적이며 이 실험에서 변경하지 않았다.

## 설치·실행·산출물

저장소 루트의 Python 3.11 환경에서 다음을 실행한다. 검증 환경은 Python 3.11.7, NumPy 2.4.6, pandas 3.1.0, scikit-learn 1.9.1, XGBoost 3.2.0이다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.improvement --config fds_agent/data_improvement_config.json --output fds_agent/data/improvement_v1
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

[실행 코드](../../fds_agent/improvement.py)는 `baseline` 320건(train 120·validation 80·test 120), `experiment1` 400건(200·80·120), `experiment2` 440건(240·80·120)을 별도 디렉터리에 생성한다. [비교 결과](../../fds_agent/data/improvement_v1/comparison.json)에 선택 결과와 지표를 저장한다. 각 단계의 `data/cases.jsonl`, `data/features_{train,validation,test}.csv`, `data/manifest.json`, `generation_input.json`, `model.json`, `training_config.json`, `evaluation.json`에 원본 이벤트, 라벨 이유, 분할, 시드·설정·데이터·모델 해시 및 원형별 오류가 남는다. [실험 2 설정](../../fds_agent/data/improvement_v1/experiment2/training_config.json)과 [실험 2 평가](../../fds_agent/data/improvement_v1/experiment2/evaluation.json)가 선택된 단계의 상세 기록이다.

## 검증셋에서만 선택

사전 기준은 **기준선보다 FPR을 높이지 않으면서 F1을 최대화**하는 것이며, F1 동률은 FN과 단계 복잡도 순서로 결정한다. 기준선보다 F1이 엄격히 높아야 새 단계를 선택한다. 검증셋 80건의 실측값은 다음과 같다. PR-AUC는 `average_precision_score`, FPR은 `FP/(FP+TN)`이다.

| 단계 | TP / FP / FN / TN | Precision | Recall | F1 | PR-AUC | FPR |
|---|---:|---:|---:|---:|---:|---:|
| 기준선 | 20 / 20 / 20 / 20 | 0.500 | 0.500 | 0.500 | 0.500 | 0.500 |
| 실험 1 | 14 / 0 / 26 / 40 | 1.000 | 0.350 | 0.519 | 0.705 | 0.000 |
| 실험 2 | 34 / 0 / 6 / 40 | 1.000 | 0.850 | 0.919 | 0.925 | 0.000 |

실험 1에서 `legitimate_amount_correction`의 정상 오탐은 20→0건으로 감소했지만 `scripted_return_long_confirmation` 미탐 20건은 그대로였고 `scripted_step_oscillation` 미탐이 0→6건으로 늘었다. 실험 2에서 긴 확인 의심 원형의 미탐은 20→0건으로 감소했다. `scripted_step_oscillation` 미탐 6건은 남았다. 따라서 **실험 2를 검증셋에서 선택**했다. 원형별 사건 ID와 점수는 각 단계의 `evaluation.json`에 기록한다.

## 선택 후 고정 시험셋 비교

선택을 고정한 뒤에만 [새 시험 CSV](../../fds_agent/data/improvement_v1/experiment2/data/features_test.csv)를 열어 세 모델을 동일한 120건에서 평가했다. 시험 결과로 모델을 다시 고르지 않았다.

| 단계 | TP / FP / FN / TN | Precision | Recall | F1 | PR-AUC | FPR | 정상 오탐 / 의심 미탐 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 기준선 | 40 / 20 / 20 / 40 | 0.667 | 0.667 | 0.667 | 0.611 | 0.333 | 20 / 20건 |
| 실험 1 | 40 / 0 / 20 / 60 | 1.000 | 0.667 | 0.800 | 0.867 | 0.000 | 0 / 20건 |
| 실험 2 | 60 / 0 / 0 / 60 | 1.000 | 1.000 | 1.000 | 1.000 | 0.000 | 0 / 0건 |

기준선의 시험 오탐 20건은 `holdout_normal_correction`, 미탐 20건은 `holdout_scripted_long_return`에 집중됐다. 실험 1은 전자를 해결했지만 후자를 놓쳤다. 실험 2는 사전 작성한 여섯 시험 원형을 모두 분류했다. 다만 시험 원형은 이전 검증 오류를 분석해 **설계한 합성 패턴**이므로 실제 고객 행동에 대한 독립 표본이나 실제 사기 탐지 성능을 뜻하지 않는다. 결과가 완벽해도 성능을 일반화할 수 없다.

## 검증과 한계

두 임시 출력 디렉터리에서 같은 설정으로 **세 단계의 모든 생성·학습·평가 파일을 다시 만들고 파일별 SHA-256이 일치**함을 확인했다. 각 단계의 JSONL과 CSV 피처·라벨을 대조하고, 원형·flow ID의 분할 중복과 고정 사건 재현을 검사했다. 원래 #895 시험 CSV의 결측 40칸을 `np.nan`으로 읽고 0으로 대체하지 않는지 확인했다. 새 시험 6원형에는 선택적 체류값 누락을 설계하지 않았으므로 **이번 새 시험에서 결측 처리의 성능 영향은 측정하지 못했다.** 전체 테스트 10개가 통과했다. 기존 #894·#895·#896 입력과 산출물은 수정하지 않았다.

포트폴리오에 쓸 수 있는 정확한 표현: **“사전에 정한 별도 합성 시험셋 120건에서, 학습 행동 원형을 두 단계로 확장한 동일 XGBoost 설정의 F1이 0.667→1.000으로 변했고, 정상 행동 오탐은 20→0건, 작성된 의심 행동 미탐은 20→0건이었다. 검증셋에서도 F1 0.500→0.919였으나 미탐 6건이 남았다.”**

이는 작성한 합성 행동 라벨의 분류 결과다. 금액 정정의 정당한 동기나 의심 의도는 현재 7종 이벤트만으로 객관적으로 확인할 수 없다. 특히 수취인 확인 시간으로 정상·의심을 구분하는 새 원형은 설계상 가정이 강하고, 원형당 20개 변형은 서로 독립 표본이 아니다. 실사용 판단에는 새로운 실제 근거·다양한 독립 원형·별도 검증이 필요하다.
