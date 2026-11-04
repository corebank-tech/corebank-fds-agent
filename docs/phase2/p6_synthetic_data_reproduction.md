# P6 합성 행동 데이터 재현 (#895)

## 범위와 계약

이 데이터는 합성 행동 시나리오를 구분하는 후속 모델 작업을 위한 입력이다. 정책 A/B의 정본은 corebank-server의 `docs/phase2/p6_fds_policy_cases.md`이며, 이 저장소의 [참고 복사본](../reference/p6_fds_policy_cases.md)은 정본과 해시를 대조해 사용한다. [피처 명세](../../fds_agent/feature_schema.json)의 `p6-behavior-v1` 순서·단위·결측 처리와 [결측값 결정](./p6_fds_behavior_fixture_rationale.md#결측값-처리-결정-전문)을 따른다. #894의 [고정 사건](../../fds_agent/fixtures/) 세 개는 수정하지 않는다.

정책 판정은 현재 요청과 커밋된 거래 이력 및 현재·과거 행동 연결을 함께 본다. 행동 모델 라벨은 **현재 flow에 작성한 행동 시나리오**를 뜻한다. C04의 과거 망설임으로 현재 요청이 `HOLD(A)`여도 현재 행동 라벨은 0이다. C05·C18의 `HOLD(B)`도 라벨 1로 자동 변환하지 않는다. 서버 오류, 이벤트 재전송, 스위치 off는 학습 사건이 아니라 서버·API 테스트 대상이다. 이 데이터의 점수·평가 결과는 실제 사기 확률이나 탐지 성능이 아니다.

## 원형과 건수

[설정 파일](../../fds_agent/synthetic_config.json)에 고정 시드 `895`, 원형당 `20`건, 목표 `300`건을 명시했다. **15×20은 이번 작업에서 선택한 초기 규모이며 통계적으로 필요한 표본 수라는 근거는 없다.** 고정 사건 세 개는 각 원형의 0번 사건으로 원본 이벤트·피처·정책 입력·판정·라벨 값을 재현한다. 생성 산출물의 라벨 이유는 설정 파일의 한글 `reason`을 사용하며 고정 사건 원본의 영문 이유는 수정하지 않는다. 나머지 사건은 같은 원형의 이벤트 시각과 visible 밀리초를 고정 시드로 변형한다.

| 분할 | 원형과 행동 라벨 | 건수 |
|---|---|---:|
| train | `normal_single_transfer`(0), `repeated_transfer_with_manual_reconsideration_and_late_committed_success`(1), `repeated_transfer_without_behavioral_hesitation`(0), `normal_long_confirmation`(0), `scripted_repeated_revisions`(1), `scripted_fast_amount_revisions`(1) | 120 |
| validation | `legitimate_amount_correction`(0), `normal_hidden_confirmation`(0), `scripted_step_oscillation`(1), `scripted_return_long_confirmation`(1) | 80 |
| test | `normal_current_with_prior_hesitation`(0), `normal_familiar_split_transfer`(0), `normal_missing_active_seconds`(0), `scripted_missing_active_seconds`(1), `scripted_fast_revisions_after_return`(1) | 100 |

원형은 분할 하나에만 배정한다. 각 분할에 정상과 의심 라벨을 모두 넣고, 정상인데 망설임 조건 두 개가 참인 정당한 금액 정정과 망설임 조건 한 개만 참인 작성된 빠른 재수정을 넣었다. 따라서 라벨은 망설임 3개 중 2개 공식으로 계산되지 않는다. 각 원형의 더 자세한 라벨 이유와 행동 생성 조건은 설정 파일의 `reason`·`behavior`에 있다. C04·C18·C27·C28은 **정책 맥락 템플릿**이며, 생성된 매 사건이 정책 사례표의 정확한 원본 행이라는 뜻은 아니다.

## 설치·생성·검증

생성기는 Python 3.11 표준 라이브러리만 사용한다. 저장소의 `.venv/Scripts/python.exe`를 사용할 수 있으며, 다른 Python 3.11 이상 환경도 가능하다. 모델 학습과 FastAPI는 이 단계에서 실행하지 않는다. pandas 결측 디코딩 테스트까지 실행하려면 해당 환경에 pandas를 설치한다. 이 작업의 검증 환경은 pandas 3.1.0이었다.

```powershell
# 저장소 루트
.venv/Scripts/python.exe -m pip install pandas==3.1.0  # 선택: 결측 디코딩 검증용
.venv/Scripts/python.exe -m fds_agent.synthetic --config fds_agent/synthetic_config.json --output fds_agent/data/synthetic
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

기본 설정이면 다음 산출물이 생긴다.

| 파일 | 내용 |
|---|---|
| `fds_agent/data/synthetic/cases.jsonl` | flow당 JSON 한 줄: 원본 행동 이벤트, visible 구간 근거, 원형·시드·라벨 이유·피처 버전, 별도의 정책 입력과 A/B 기대 판정 |
| `fds_agent/data/synthetic/features_train.csv` | train 120행 |
| `fds_agent/data/synthetic/features_validation.csv` | validation 80행 |
| `fds_agent/data/synthetic/features_test.csv` | test 100행 |
| `fds_agent/data/synthetic/manifest.json` | 설정·피처·고정 사건·산출물 해시와 분할별 원형·건수 |
| `fds_agent/data/synthetic/generation_config.json` | 생성에 사용한 설정 파일의 바이트 단위 복사본 |

CSV는 `flowId`·원형·라벨 등의 메타데이터와 모델 입력 다섯 열을 함께 저장한다. **모델 입력은 `modelInputOrder`에 나열된 다섯 열만 그 순서로 선택**한다. `confirmActiveSeconds` 누락은 JSON에서 `null`, CSV에서 빈 필드다. pandas로 읽을 때는 `pd.read_csv(path, keep_default_na=False, na_values=[""])`를 사용하고 피처 열을 `pd.to_numeric(..., errors="raise")`로 변환한다. 학습·추론 모델 입력에서는 `np.nan`으로 통일하되, 정책 계산에는 JSON의 미확인 상태를 그대로 적용한다. 값 0은 결측이 아니다.

같은 설정·시드로 두 출력 디렉터리에 생성해 파일 바이트와 `manifest.json`이 같은지 테스트한다. 59.999초와 60.000초의 차이, visible 구간 합산 뒤 한 번만 버림, API 수신 시각 제한, 고정 사건 재현, CSV 결측 디코딩, 원형 간 분할 누출, C04·C18의 라벨/정책 분리를 테스트한다.

## 후속 작업

이 300건은 학습 성능을 입증하는 크기가 아니다. #896에서 모델을 학습·평가할 때 원형별 예측과 불균형, 규칙 대비 결과를 보고하고, 필요하면 설정의 건수·원형 설계를 변경한 뒤 시드·버전·해시를 새로 기록한다. 실제 서비스 판정의 A/B는 계속 서버가 독립 수행한다.
