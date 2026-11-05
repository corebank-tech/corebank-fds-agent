# P6 난도 사례 학습 추가: 5만 건 비교 재현과 결과

## 목적과 고정 조건

[사전 계획](p6_fds_challenge_training_plan.md)과 [설정](../../fds_agent/challenge_training_config.json)을 평가 전에 기록했다. P6 정본은 corebank-server의 `e8acdf2e05a71bd6e5903c68c3607050e16a5991`이며 AI Agent/API/정책 사례/연동 계약 네 문서의 Git blob이 이 저장소 `docs/reference/`와 일치한다. 이 비교는 합성 행동 사건의 분류 실험이다. 실제 사기 탐지율이나 사기 확률을 측정하지 않는다.

기준 모델은 기존 12원형 모델 파일을 그대로 읽는다. 새 모델은 같은 12원형 학습 사건 35,000건에서 사전에 정한 원형별 83~84건씩, 총 1,000건을 뺀 **34,000건**과 기존 추가 난도 평가 사건 **1,000건**으로 학습한다. 각 모델에서 학습 35,000건, 공통 검증 5,000건, 공통 시험 10,000건이며 라벨 0/1은 각 분할에서 정확히 절반이다. 어떤 사건을 줄였는지는 설정의 `removedPerPrototype`, 보존 건수는 새 `training_config.json`의 `trainAllocation`에 있다. 난도 1,000건은 새 모델 학습용이므로 이전 난도 평가의 점수를 새 모델 독립 성능으로 사용하지 않았다.

피처 버전은 `p6-behavior-v1`; 순서는 `backCount`, `amountRevisionCount`, `confirmActiveSeconds`, `recipientConfirmSeconds`, `totalFlowSeconds`다. JSON `null`은 CSV 빈 필드와 pandas `np.nan`으로 옮기고 XGBoost `missing=np.nan`을 사용한다. 두 모델의 XGBoost 파라미터, 학습 시드 896, 임계값 0.5를 동일하게 유지한다. 정책 A/B는 사건의 별도 기대 결과이며 학습 라벨이나 보류 판정에 점수를 사용하지 않는다.

## 실행

저장소 루트의 PowerShell에서:

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.challenge_training --config fds_agent/challenge_training_config.json --output fds_agent/data/challenge_training_v1
.venv/Scripts/python.exe -m unittest discover -s tests -p test_challenge_training.py -v
```

재생성 확인은 **별도 빈 출력 폴더**를 지정해 실행하고 `data/manifest.json`의 `fileSha256`, 새 `model.json`, `training_config.json`, `evaluation.json` 해시를 비교한다. 출력 경로가 이미 존재하면 덮어쓰기를 거부한다. 기존 5만 건 데이터와 모델, 기존 추가 난도 평가 파일은 수정하지 않는다.

새 파일은 [실행기](../../fds_agent/challenge_training.py), [설정](../../fds_agent/challenge_training_config.json), `../../fds_agent/data/challenge_training_v1/`의 `data/cases.jsonl`, `data/features_train.csv`, `data/features_validation.csv`, `data/features_test.csv`, `data/manifest.json`, `model.json`, `training_config.json`, `evaluation.json`이다. 평가용 JSONL과 CSV는 두 모델이 공유하는 한 벌이다.

## 관측 결과

검증 FPR이 기준 모델보다 높지 않으면서 F1이 엄격히 높아야 새 모델을 선택한다. 검증에서 F1이 같았으므로 **기준 모델을 유지**했다. 시험셋은 이 선택 뒤에만 점수화했다.

| 공통 분할 | 모델 | TP | FP | FN | TN | Precision | Recall | F1 | PR-AUC | 오탐률 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 검증 5,000 | 기존 12원형 | 1,250 | 0 | 1,250 | 2,500 | 1.00 | 0.50 | 0.6667 | 0.7500 | 0 |
| 검증 5,000 | 난도 사례 학습 추가 | 1,250 | 0 | 1,250 | 2,500 | 1.00 | 0.50 | 0.6667 | 0.8333 | 0 |
| 시험 10,000 | 기존 12원형 | 3,750 | 0 | 1,250 | 5,000 | 1.00 | 0.75 | 0.8571 | 0.8750 | 0 |
| 시험 10,000 | 난도 사례 학습 추가 | 3,750 | 0 | 1,250 | 5,000 | 1.00 | 0.75 | 0.8571 | 0.9500 | 0 |

정상 오탐은 양쪽 모두 검증·시험 **0건**이고 의심 행동 미탐은 양쪽 모두 각 **1,250건**이다. FP/FN 건수 변화는 0건이며, FP 감소율은 분모가 0이라 정의하지 않는다. PR-AUC는 새 모델에서 높았지만 사전 주요 선택 규칙의 F1 개선은 없었다. 성능 개선을 주장하지 않는다.

검증 오류 1,250건은 두 모델 모두 `ct_val_burst_three_first`, 시험 오류 1,250건은 모두 `ct_test_burst_two_first`에 있다. 각 사건은 같은 분할의 정상 쌍과 **피처 5개가 동일하고 라벨만 반대**다. 수정이 첫 방문에 집중됐는지 여러 방문에 분산됐는지는 원본 이벤트 순서에서 관찰되지만, 현재 5개 피처에는 없다. 따라서 같은 피처 벡터에 대해 두 라벨을 한 모델이 동시에 맞힐 수 없다. 시험 오분류 1,250건을 1,250개 독립 실패 유형으로 해석하면 안 된다. 나머지 원형의 FP/FN은 모두 0건이며 원형별 점수와 오류는 `evaluation.json`에 기록했다.

새 학습셋의 고유 피처 조합은 **423개**, 상반 라벨이 겹치는 조합은 **20개**에 **250건**이다. 이 250건을 모두 학습에 보존했다. 이 조합들에 대한 이론상 최소 학습 오류는 125건이다. 원형의 상반 라벨은 작성된 행동 순서에 대한 것이며 실제 사기 의도를 뜻하지 않는다.

## 검증과 한계

실행기는 생성 중 모든 원본 이벤트를 다시 집계해 기대 피처와 비교한다. JSONL과 CSV의 피처·라벨·메타데이터를 전건 대조하고, 빈 피처가 `np.nan`으로 읽히는지 확인한다. 원형·flow ID의 분할 간 중복을 거부한다. 저장 모델 재로드 후 시험 입력의 확률 배열이 저장 직전 모델과 동일한지 확인한다. 기존 학습 데이터·난도 사건·기준 모델의 고정 SHA-256을 실행 전후 비교한다.

같은 설정으로 `fds_agent/data/challenge_training_v1_repeat/`에 두 번째 생성·학습을 실행했다. 결정적 파일별 SHA-256은 모두 같았다.

| 파일 | SHA-256 동일 | 첫 실행 SHA-256 |
|---|---|---|
| `data/cases.jsonl` | 예 | `f39c7aea63d3f2946928ce905fd3c17b16d2ece90f3319f4086bdacee1e476e7` |
| `data/features_train.csv` | 예 | `36e9e26872abaa8058128b17cdc6ed90861e80a234bfb5f0e5590c42e6da4dc4` |
| `data/features_validation.csv` | 예 | `3d07f5545379de13f1cb37b516ff6ce984adc4c8608479b64afa580c827804ba` |
| `data/features_test.csv` | 예 | `387a7729860b3f4de9071905f7c323a45bda43c8eef3c0afe5615982e6bf8be2` |
| `model.json` | 예 | `7833329e2b7b6144750ea84722f73d597b397152001396a27d7ae03bcf39d9a8` |
| `training_config.json` | 예 | `b0547027fdc5d175f71569b80432405ffa6fc26d66ec8eaa8b4d64417267be32` |
| `evaluation.json` | 예 | `9437afd3412ea811b153257f682006f70eafbdc04ec31b83c65eb1dadbb1c49d` |

`data/manifest.json`에는 생성 시간과 Python 추적 메모리 실측값이 있어 실행 간 파일 해시가 다르다. 데이터와 모델의 재현성 판단에서는 제외했다. 첫 실행 생성 시간은 **111.50초**, Python 추적 메모리 최고값은 **13,661,662바이트**였다. 사건 JSONL 156,734,749바이트, 학습 CSV 11,316,456바이트, 검증 CSV 1,327,698바이트, 시험 CSV 2,810,447바이트다. 별도 실행의 최대 작업 집합은 측정하지 않았다.

CSV 결측 칸은 `confirmActiveSeconds`에 학습 **250칸**, 검증 **0칸**, 시험 **2,500칸**이며 다른 네 피처에는 없다. pandas가 모두 `np.nan`으로 읽었고 0으로 채우지 않았다. train/validation/test의 flow ID는 각각 35,000/5,000/10,000개로 중복이 없고, 원형 수는 20/4/8개이며 분할 사이 원형 중복은 0개다. 라벨 0/1은 학습 17,500/17,500, 검증 2,500/2,500, 시험 5,000/5,000이다. `test_challenge_training.py`의 이벤트 순서·배분 경계 테스트 **2개가 통과**했다.

생성 사건은 각각 정해진 원형의 시간 변형이다. 현재 결과가 실제 고객 행동, 신종 사기 패턴, 환경 변화를 대표한다는 근거는 없다. 새 순서 피처는 별도 계약 변경과 독립 검증이 필요한 후속 과제다.
