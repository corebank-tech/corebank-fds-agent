# P6 행동 원형 확장 1만 건 비교 사전 계획

이 문서는 새 데이터를 생성하거나 평가하기 전에 고정한다. 목적은 **동일한 총 건수·분할·라벨 비율·모델 설정에서 학습 행동 원형 6개와 12개의 차이**를 측정하는 것이다. 기존 #894·#895·#896·후속 실험 1·2의 파일과 결과는 보존한다. 두 모델 모두 이번에 새로 학습하며 기존 모델 파일을 그대로 재평가하는 비교가 아니다.

## 정본과 공통 조건

corebank-server의 `e8acdf2e05a71bd6e5903c68c3607050e16a5991` P6 문서 4개와 이 저장소 참고 복사본의 Git blob 해시가 일치한다. [피처 명세](../../fds_agent/feature_schema.json) `p6-behavior-v1`의 다섯 피처·순서·결측 `np.nan`을 유지한다. XGBoost는 기존 #896의 단순 기준 설정(`max_depth=2`, `min_child_weight=1`, `reg_lambda=1`, `learning_rate=0.1`, `n_estimators=40`, `subsample=1`, `colsample_bytree=1`, `tree_method=hist`, `missing=np.nan`, 학습 시드 896)과 임계값 0.5를 고정한다. 원형 ID·라벨 이유·정책 A/B 결과는 입력에 넣지 않는다. 서버 정책 A/B와 모델 라벨·점수는 별개다.

새 생성 버전 `p6-scale-10k-v1`, 시드 `8970`, 두 데이터셋 각각 10,000건이다. **학습 8,000건(정상 4,000·의심 4,000), 검증 1,000건(500·500), 시험 1,000건(500·500)**으로 두 데이터셋이 같다. 시험 사건은 두 데이터셋에서 바이트까지 동일하게 만들고 검증도 동일하게 만든다. 기존 #896 및 후속 실험의 시험 원형·사건은 이번 모델 선택에 사용하지 않는다.

## 학습 원형별 사전 배분

기존 6개는 [#895 설정](../../fds_agent/synthetic_config.json)의 행동·라벨 이유를 유지한다. 확장 6개는 [후속 실험 설정](../../fds_agent/data_improvement_config.json)의 행동·라벨 이유를 유지한다. 한 클래스에 4,000건씩 배정한다. 기준선에서는 각 클래스의 기존 세 원형에 `1,334·1,333·1,333`건, 확장 모델에서는 기존 세 원형에 각각 `667`건, 새 세 원형에 `667·666·666`건을 배정한다. 같은 원형의 앞쪽 인덱스·원본 이벤트는 시드가 같아 두 학습셋에서 일치한다. 각 원형은 오직 한 분할에만 속한다.

| 학습 원형 | 라벨 | 기준선 | 확장 모델 |
|---|---:|---:|---:|
| `normal_single_transfer` | 0 | 1,334 | 667 |
| `repeated_transfer_without_behavioral_hesitation` | 0 | 1,333 | 667 |
| `normal_long_confirmation` | 0 | 1,333 | 667 |
| `repeated_transfer_with_manual_reconsideration_and_late_committed_success` | 1 | 1,334 | 667 |
| `scripted_repeated_revisions` | 1 | 1,333 | 667 |
| `scripted_fast_amount_revisions` | 1 | 1,333 | 667 |
| `normal_review_then_correct_twice` | 0 | 0 | 667 |
| `normal_multiple_review_corrections` | 0 | 0 | 666 |
| `normal_long_single_reconsideration` | 0 | 0 | 666 |
| `scripted_rapid_double_correction` | 1 | 0 | 667 |
| `scripted_fast_multi_visit_revisions` | 1 | 0 | 666 |
| `scripted_long_return_revision` | 1 | 0 | 666 |

## 새 검증·시험 원형

네 검증 원형은 각각 250건, 여덟 시험 원형은 각각 125건이다. 아래 수취인 시간은 초, 활성 체류와 hidden은 밀리초다. 생성기는 기존과 동일하게 수취인 시간 ±2초, 활성 체류 ±1,500ms 변형을 사용한다. 원형·라벨 이유의 상세 문구는 새 설정 JSON에 명시한다. 라벨은 **작성된 합성 행동 시나리오의 분류**이며, 현재 이벤트에 없는 정정 동기나 의심 의도를 실제 사실로 추론하지 않는다. 망설임 조건 3개 중 2개는 라벨 공식이 아니다.

| 분할 | 원형 | 라벨 | 수취인/활성/복귀/수정/hidden |
|---|---|---:|---|
| 검증 | `scale_val_normal_correction` | 0 | 27/22000/1/2/0 |
| 검증 | `scale_val_scripted_correction` | 1 | 6/22000/1/2/0 |
| 검증 | `scale_val_normal_long_review` | 0 | 30/82000/1/1/0 |
| 검증 | `scale_val_scripted_long_review` | 1 | 7/95000/1/1/0 |
| 시험 | `scale_test_normal_correction` | 0 | 34/15000/1/2/0 |
| 시험 | `scale_test_scripted_correction` | 1 | 5/18000/1/2/0 |
| 시험 | `scale_test_normal_long_review` | 0 | 35/95000/1/1/0 |
| 시험 | `scale_test_scripted_long_review` | 1 | 5/105000/1/1/0 |
| 시험 | `scale_test_normal_hidden` | 0 | 14/25000/0/0/75000 |
| 시험 | `scale_test_scripted_multi_revision` | 1 | 7/19000/2/4/0 |
| 시험 | `scale_test_normal_missing_active` | 0 | 24/null/1/1/0 |
| 시험 | `scale_test_scripted_missing_active` | 1 | 11/null/1/2/0 |

## 선택·평가·재현 규칙

두 모델과 임계값 0.5는 사전에 고정되어 있으며 검증 결과로 파라미터·임계값을 바꾸지 않는다. 검증셋에서 두 모델의 TP·FP·FN·TN, Precision·Recall·F1·PR-AUC(`average_precision_score`)·FPR을 비교한다. **확장 모델은 FPR을 높이지 않으면서 F1이 엄격히 높을 때만 개선으로 판단**한다. 이 판단을 마친 뒤 시험셋을 두 모델에서 한 번씩 평가하고 결과에 따라 다시 선택하지 않는다. FP·FN의 절대 건수와 감소율, F1의 절대 및 상대 차이, 원형별 오류를 함께 보고한다.

고유 피처 조합은 다섯 피처의 정확한 튜플(`null` 별도)로 계산한다. 분할별·원형별 `고유 조합 수`, `중복 행 수 = 전체 행 − 고유 조합 수`, `중복률 = 중복 행 수 / 전체 행`을 기록한다. 두 출력 경로에 같은 시드로 생성·학습해 파일별 SHA-256을 대조한다. JSONL↔CSV 정합성, 결측 `null`→빈 필드→`np.nan`, 원형·flow 누출, 저장 모델 재로드, 생성 시간·프로세스 최대 메모리·파일 크기를 검증한다. 1만 행은 1만 개의 독립 행동 유형이나 실제 사기 사례가 아니다.
