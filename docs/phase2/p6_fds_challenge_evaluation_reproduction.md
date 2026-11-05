# P6 5만 건 확장 모델 추가 난도 평가 재현·결과

## 범위와 사전 고정

[사전 계획](p6_fds_challenge_evaluation_plan.md)과 [설정](../../fds_agent/challenge_config.json)은 새 사건 생성·모델 점수 확인 전에 작성했다. 기존 [5만 건 확장 모델](../../fds_agent/data/scale_50k_v1/expanded/model.json)을 **재학습하지 않고 다시 읽어** 새 행동 사건 1,000건에만 추론했다. 모델 SHA-256은 `c0e7d6b29b6ef6ca4f211b83851d1e9632b9347b5dd7b636400f0fe141c7fbfe`, 기존 평가 파일 SHA-256은 `7dd7018d9437c83b51a0347e00cf4cb96eee03ae5f5be8be9caed41076b32f2c`로 평가 전과 같다. 임계값 0.5와 `p6-behavior-v1`의 피처 5개 순서·결측 `np.nan` 처리도 그대로다. 이 결과는 기존 5만 건 시험 결과와 별개의 **추가 난도 평가**다.

P6 정본 커밋 `e8acdf2e05a71bd6e5903c68c3607050e16a5991`의 AI Agent·API·연동·정책 사례표와 `docs/reference/` 복사본 4개의 Git blob 해시가 각각 일치했다. 별도 로컬 corebank-server 작업 브랜치는 [5만 건 재현 문서](p6_fds_50k_comparison_reproduction.md)에 기록한 대로 정본 커밋과 다르므로 임의로 합치지 않았다.

## 실행과 산출물

저장소 루트의 Python 3.11 환경에서 실행한다. 출력 경로가 이미 있으면 새 경로를 지정한다. [실행 코드](../../fds_agent/challenge.py)는 기존 결과 덮어쓰기를 거부한다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.challenge --config fds_agent/challenge_config.json --output fds_agent/data/challenge_v1
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

[출력](../../fds_agent/data/challenge_v1/)에는 원본 이벤트 `cases.jsonl`, 피처 `features_challenge.csv`, 사건별 `predictions.csv`, `manifest.json`, `evaluation.json`이 있다. 설정 버전은 `p6-challenge-v1`, 생성 시드는 `9077`, 설정 SHA-256은 `eb9e059b7c855a705132878926c2388e776bfb6dc62e24f8dd5ef65d58756caf`, 매니페스트 SHA-256은 `8d4b7f66c21803d66dbc8c200e42e32745e24affea43630b0820ddfab2ca6686`이다. 매니페스트에 모델·피처 명세·원본·CSV·예측 파일 해시를 남겼다.

## 측정 결과

사전 원형 8개 × 각 125건, 라벨 0/1 각 500건이다. 저장 모델의 점수를 본 뒤 원형·라벨·건수·임계값을 바꾸지 않았다.

| 지표 | 결과 |
|---|---:|
| TP / FP / FN / TN | 375 / 0 / 125 / 500 |
| Precision / Recall / F1 | 1.00 / 0.75 / 0.8571 |
| PR-AUC / 오탐률 | 0.875 / 0.00 |

| 원형 | 라벨 | FP | FN | 점수 최소·중앙·평균·최대 |
|---|---:|---:|---:|---|
| `challenge_spaced_two_returns` | 0 | 0 | 0 | 모두 0.008938 |
| `challenge_burst_then_empty_return` | 1 | 0 | 125 | 모두 0.008938 |
| `challenge_single_careful_correction` | 0 | 0 | 0 | 모두 0.008938 |
| `challenge_rapid_four_edits` | 1 | 0 | 0 | 모두 0.991105 |
| `challenge_hidden_no_revision` | 0 | 0 | 0 | 모두 0.008938 |
| `challenge_three_returns_three_edits` | 1 | 0 | 0 | 모두 0.991105 |
| `challenge_missing_single_review` | 0 | 0 | 0 | 모두 0.008938 |
| `challenge_missing_repeated_edits` | 1 | 0 | 0 | 모두 0.991105 |

점수는 **행동 모델 점수**이며 사기 확률이 아니다. 원형별 최소·중앙·평균·최대의 정확한 부동소수 값과 사건별 점수는 `evaluation.json`·`predictions.csv`에 있다.

## 피처 표현 한계와 중복

첫 두 원형은 같은 index끼리 수취인·visible 시간 변형을 공유한다. 정상 주석 원형은 **두 번의 복귀 뒤 각 한 번 수정**하고, 의심 행동 주석 원형은 **첫 복귀 뒤 0.5초 간격으로 두 번 수정하고 둘째 복귀 뒤에는 수정하지 않는다**. `events[].eventType` 순서와 flow ID는 다르지만 다섯 입력 피처는 125쌍 모두 동일하다. 이 쌍의 고유 피처 조합은 20개이고 상반 라벨을 가진 행은 250건이다. 동일 피처에는 저장 모델이 같은 점수 0.008938을 주었으며, 이 중 의심 행동 주석 125건이 FN이었다. **FN 125건 전부가 피처 충돌 집합에 속하고 다른 원형의 오분류는 0건**이다. 현재 5개 피처만 쓰는 결정적 분류기는 이 쌍의 차이를 표현할 수 없다. 이를 모델 파라미터 오류나 실제 사기 미탐으로 단정하지 않는다.

전체 1,000행의 고유 피처 조합은 **201개**, 중복 행은 799개(79.9%)다. 기존 확장 모델의 학습 CSV와 정확히 같은 피처 조합은 **0행**이지만, 이전 학습 원형과 비슷한 행동 계열이라는 의미상의 연관은 남는다. 따라서 독립 수집된 고객 행동 1,000건이라고 주장하지 않는다. 복귀·수정 횟수뿐 아니라 **수정의 방문별 분포·간격**을 모델에 표현할지 검토할 근거가 생겼다. 이것은 후속 피처 설계 제안이며 이번 평가에서 [피처 명세](../../fds_agent/feature_schema.json)를 변경하지 않았다.

## 검증과 한계

별도 임시 경로 `%TEMP%\p6_challenge_recheck_9077`에 같은 시드로 다시 생성·평가한 결과 **결정적 파일 5개 모두 SHA-256 일치**(불일치 0)였다. 이후 원본 이벤트에서 피처를 다시 계산하는 검증을 코드에 추가해 세 번째 실행에서도 본 출력과 5개 해시가 동일했다. JSONL↔CSV의 원형·라벨·라벨 이유·피처 값이 일치했고 원형 ID 및 flow ID가 기존 5만 건의 학습·검증·시험과 겹치지 않았다. 결측 활성 체류 250건은 JSON `null`→CSV 빈 필드→pandas `np.nan`으로 변환됐고 0으로 대체하지 않았다. 저장 모델 파일은 평가 전후 동일 해시다.

이 평가의 FN은 **표현할 수 없는 수정 순서 차이를 일부러 포함한 사전 고정 시험**에서 나왔다. 같은 피처를 가진 상반 라벨의 125쌍은 현행 입력만 쓰는 결정적 모델에서 쌍당 적어도 한 건의 오류가 필연적이다. 따라서 전체 F1을 자연 발생 사건에 대한 일반화 추정치로 쓰지 않는다. 오류 건수를 원하는 값으로 만들기 위해 사후 라벨이나 점수를 조정한 결과는 아니다. 원형당 125개의 작은 시간 변형은 서로 상관되므로 FN 125건을 125개의 독립 실패 유형으로 해석할 수 없다. 실제 정상·사기 라벨이나 실제 금융사기 탐지율을 측정한 결과도 아니다. 정책 A/B의 보류 판단은 이 모델 점수 없이 독립적으로 작동한다.
