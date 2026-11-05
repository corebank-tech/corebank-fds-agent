# P6 행동 원형 확장 5만 건 비교 사전 계획

이 계획은 생성·학습·평가 전에 고정한다. 목표는 각 모델 **총 50,000행**에서 학습 원형 6개와 12개의 효과를 같은 검증·시험 사건으로 비교하는 것이다. 기존 #894·#895·#896·후속 실험 1·2·1만 건 실험의 파일은 보존한다.

## 계약과 공통 설정

corebank-server 커밋 `e8acdf2e05a71bd6e5903c68c3607050e16a5991`의 P6 정본 4개와 `docs/reference/`의 복사본 4개는 Git blob 해시가 일치한다. 피처 명세 `p6-behavior-v1`의 다섯 피처·순서·단위와 `null`→CSV 빈 필드→`np.nan`을 유지한다. 모델 입력에서 원형 ID·라벨 이유·정책 A/B 결과를 제외한다. 서버 정책 A/B와 행동 모델의 라벨·점수는 별개이며 망설임 조건 3개 중 2개를 라벨 공식으로 쓰지 않는다.

생성 버전 `p6-scale-50k-v1`, 생성 시드 `9050`, 학습 시드 `896`을 쓴다. 두 모델은 각각 학습 **35,000건(정상·의심 각 17,500)**, 검증 **5,000건(각 2,500)**, 시험 **10,000건(각 5,000)**으로 나눈다. 검증·시험 사건은 두 모델에서 바이트까지 같게 만든다. 기존 #896·후속 실험·1만 건 시험 사건은 이번 선택에 사용하지 않는다. 새 시험셋도 아래 설계 전에 결과를 확인하지 않았다.

XGBoost 기준 파라미터는 두 arm에서 동일하게 고정한다: `max_depth=2`, `min_child_weight=1`, `reg_lambda=1`, `learning_rate=0.1`, `n_estimators=40`, `subsample=1`, `colsample_bytree=1`, `tree_method=hist`, `missing=np.nan`, 임계값 `0.5`. 튜닝은 하지 않는다.

## 학습 원형과 사전 배분

기존 6개는 `synthetic_config.json`, 추가 6개는 `data_improvement_config.json`의 행동·라벨·라벨 이유를 그대로 쓴다. 기준선에서는 각 클래스의 세 원형에 `5,834/5,833/5,833`건을 배정한다. 확장 arm에서는 각 클래스의 기존 세 원형에 `2,917`건씩(8,751), 추가 세 원형에 `2,917/2,916/2,916`건(8,749)을 배정한다. 따라서 각 클래스가 17,500건이다. 학습 행의 원형별 반복 횟수가 두 arm에서 다르다는 점을 비교 해석에 포함한다.

| 학습 원형 | 라벨 | 기준선 | 확장 |
|---|---:|---:|---:|
| `normal_single_transfer` | 0 | 5,834 | 2,917 |
| `repeated_transfer_without_behavioral_hesitation` | 0 | 5,833 | 2,917 |
| `normal_long_confirmation` | 0 | 5,833 | 2,917 |
| `repeated_transfer_with_manual_reconsideration_and_late_committed_success` | 1 | 5,834 | 2,917 |
| `scripted_repeated_revisions` | 1 | 5,833 | 2,917 |
| `scripted_fast_amount_revisions` | 1 | 5,833 | 2,917 |
| `normal_review_then_correct_twice` | 0 | 0 | 2,917 |
| `normal_multiple_review_corrections` | 0 | 0 | 2,916 |
| `normal_long_single_reconsideration` | 0 | 0 | 2,916 |
| `scripted_rapid_double_correction` | 1 | 0 | 2,917 |
| `scripted_fast_multi_visit_revisions` | 1 | 0 | 2,916 |
| `scripted_long_return_revision` | 1 | 0 | 2,916 |

## 새 공통 검증·시험 원형

평가 원형은 앞선 실험의 ID를 바꾼 복사본으로 만들지 않는다. 아래 수취인 확인 초·visible 밀리초·복귀·수정·hidden 밀리초의 조합을 새로 고정한다. 생성 변형은 기존 생성기와 같이 수취인 ±2초, visible ±1,500ms다. 정상·의심의 작성된 행동 묘사와 라벨 이유는 설정 JSON에 적는다. 외부 동기나 실제 사기 여부는 이벤트에 없어 알 수 없다.

| 분할 | 원형 | 라벨 | 수취인/visible/복귀/수정/hidden | 건수 |
|---|---|---:|---|---:|
| 검증 | `volume_val_careful_double_fix` | 0 | 31/27000/1/2/0 | 1,250 |
| 검증 | `volume_val_rushed_double_fix` | 1 | 5/28000/1/2/0 | 1,250 |
| 검증 | `volume_val_careful_long_return` | 0 | 33/76000/1/1/0 | 1,250 |
| 검증 | `volume_val_rushed_long_return` | 1 | 6/99000/1/1/0 | 1,250 |
| 시험 | `volume_test_careful_double_fix` | 0 | 38/28000/1/2/0 | 1,250 |
| 시험 | `volume_test_rushed_double_fix` | 1 | 4/23000/1/2/0 | 1,250 |
| 시험 | `volume_test_careful_long_return` | 0 | 37/88000/1/1/0 | 1,250 |
| 시험 | `volume_test_rushed_long_return` | 1 | 4/112000/1/1/0 | 1,250 |
| 시험 | `volume_test_hidden_confirmation` | 0 | 19/34000/0/0/72000 | 1,250 |
| 시험 | `volume_test_multi_visit_revisions` | 1 | 5/24000/2/4/0 | 1,250 |
| 시험 | `volume_test_missing_active_review` | 0 | 29/null/1/1/0 | 1,250 |
| 시험 | `volume_test_missing_active_revisions` | 1 | 8/null/1/2/0 | 1,250 |

각 원형은 하나의 분할에만 속한다. 다만 이 원형들은 기존 원형과 유사한 행동 계열에 속하므로 완전히 새로운 독립 행동 유형이라고 주장하지 않는다.

## 평가·선택·검증 규칙

검증에서 TP·FP·FN·TN, Precision·Recall·F1·PR-AUC·FPR, 원형별 오류를 계산한다. 확장 모델은 **검증 FPR이 기준선 이하이고 F1이 엄격히 높을 때만** 개선으로 선택한다. 임계값과 파라미터는 고정한다. 선택을 마친 뒤 시험 CSV를 처음 읽어 두 모델을 최종 비교한다. 시험 결과로 다시 선택하지 않는다. 정상 오탐·의심 행동 미탐의 절대 건수와 기준선 대비 감소율을 보고한다.

피처 다섯 값의 정확한 조합(결측 포함)의 고유 수와 중복률을 분할·원형별로 계산한다. 같은 시드로 두 출력 경로에 생성·학습하고 결정적 파일의 SHA-256을 대조한다. JSONL↔CSV 사건·피처·라벨 일치, 결측 처리, 원형·flow ID 누출, 모델 재로드를 검증한다. 생성 시간·최대 프로세스 메모리·산출물 크기를 측정한다. 이 행들은 작성된 합성 행동 변형으로 서로 상관될 수 있으며 실제 사기 탐지 성능을 나타내지 않는다.
