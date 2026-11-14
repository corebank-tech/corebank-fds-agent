# P6 행동 피처·고정 사건 구현 근거 (#894)

## 범위와 계약

이 문서는 [행동 피처 명세](../../fds_agent/feature_schema.json)와 [고정 사건](../../fds_agent/fixtures/) 세 개의 선택·계산·기대 판정 근거를 설명한다. 서버 A/B 정책의 정본은 corebank-server의 `docs/phase2/`에 있다. 아래 링크는 이 저장소의 작업용 복사본이며, 작성 시점에 로컬 정본의 해당 파일과 SHA-256 해시가 일치함을 확인했다. 계약을 변경할 때는 정본을 먼저 수정한다.

- [P6 명세서](../reference/p6_fds_ai_agent_spec.md): 7종 행동 이벤트, visible 체류, 망설임 및 정책 A/B 정의
- [API 명세](../reference/p6_fds_api_spec.md): 이벤트 필드·순서·수신 시각·최종 배치 검증
- [연동 계약](../reference/p6_fds_integration_contract.md): FE·BE·AI의 책임 경계
- [정책 사례표](../reference/p6_fds_policy_cases.md): C01·C05·C11의 입력과 기대 판정

이 산출물은 행동 피처와 고정 사건의 **계약 검증 자료**다. XGBoost 학습, FastAPI 추론, 서버의 훅 C 구현 완료를 뜻하지 않는다. `behaviorModelLabel`은 작성한 현재 흐름의 행동 시나리오 라벨이며 사기 확정이나 정책 보류 결과가 아니다.

## 피처 명세의 선택과 계산

`featureVersion=p6-behavior-v1`을 고정하고 모델 입력을 `backCount`, `amountRevisionCount`, `confirmActiveSeconds`, `recipientConfirmSeconds`, `totalFlowSeconds` 순서로 둔다. 앞의 세 피처는 망설임 규칙의 근거이고, 뒤의 두 피처는 흐름의 경과 시간을 나타내는 참고 입력이다. 이름·형식·단위·계산·결측 규칙의 기계 판독 원본은 [행동 피처 명세](../../fds_agent/feature_schema.json)다.

| 피처 | 계산 근거 | 고정 사건에서의 값 |
|---|---|---|
| `backCount` | 확인 단계에서 입력 단계로 돌아간 완료된 `STEP_BACK` 수 | C01=0, C05=0, C11=1 |
| `amountRevisionCount` | 최초 확정 금액 이후 완료된 `AMOUNT_EDITED` 수. 최초 입력과 연속 키 입력은 제외 | C01=0, C05=0, C11=2 |
| `confirmActiveSeconds` | FE가 보이는 확인 화면 구간의 `performance.now()` 밀리초를 모두 더한 뒤 마지막에만 1000으로 나누고 소수 초를 버린 값 | C01=10, C05=10, C11=`floor((4200+5800)/1000)=10` |
| `recipientConfirmSeconds` | `RECIPIENT_CONFIRMED.occurredAt - TRANSFER_ENTER.occurredAt`을 정수 초로 내림 | 모두 10 |
| `totalFlowSeconds` | `SUBMIT_REQUESTED.occurredAt - TRANSFER_ENTER.occurredAt`을 정수 초로 내림 | C01=40, C05=40, C11=50 |

`occurredAt` 차이로 visible 체류를 재계산하지 않는다. 예를 들어 C11의 두 확인 화면 활성 구간은 4.2초와 5.8초이며 합계 10초다. 59.999초와 60.000초는 각각 제출값 59초와 60초가 되는 계산 경계이며 별도 시나리오 원형이 아니다. 망설임은 `backCount >= 2`, `amountRevisionCount >= 2`, `confirmActiveSeconds >= 60` 가운데 **확인된 참이 둘 이상**일 때만 성립한다. 이 정책 규칙을 행동 모델 라벨의 자동 공식으로 사용하지 않는다.

## 사건 본문과 수신 시각

세 사건의 `rawBehavior.finalBatch`에는 FE가 보내는 이벤트가 있고, `rawBehavior.serverReceipt`에는 검증을 재현하기 위한 서버 수신 시각을 별도로 둔다. `serverReceipt`는 API 요청 본문 필드가 아니다. 모든 이벤트는 해당 사건의 `flowId`를 공유하고 `seqNo`가 1부터 빈 번호 없이 시간 순서대로 증가한다. 첫 서버 수신 시각부터 최종 배치 수신 시각까지 30분 이내이고, 이벤트 `occurredAt`은 수신 시각 기준 과거 30분부터 미래 5분 사이여야 한다. 이 조건은 API 입력 검증이며 A/B 보류 임계값이나 모델 라벨의 근거가 아니다.

`syntheticSeed`가 `null`인 것은 세 사건이 #894의 수작업 고정 기준 사례이기 때문이다. 난수 시드를 가진 변형 사건의 생성은 후속 #895 범위다. 토큰으로 표기한 고객·계좌·수취인 및 고정 시각은 실제 고객 정보가 아니다.

## 세 사건의 선택과 판정 근거

| 사건 | 현재 행동과 라벨 | 10분 집계와 정책 판정 |
|---|---|---|
| [C01 정상 단건](../../fds_agent/fixtures/normal_transfer.json) | 복귀·금액 수정이 없고 visible 체류 10초다. 현재 행동 라벨 0은 정상 단건이라는 작성 시나리오의 주석이다. | 커밋된 SUCCESS 0건에 현재 미실행 50만 원 요청을 **한 번** 더해 `1건/500,000원`. A와 B 모두 거짓이므로 `CONTINUE`. |
| [C11 의심 행동 반복 송금](../../fds_agent/fixtures/suspicious_behavior_transfer.json) | 복귀 1회와 완료된 금액 수정 2회 중 수정 신호만 참이다. 라벨 1은 작성된 행동 패턴에 대한 주석이며 정책 A 판정이 아니다. | `3건/1,500,000원`이지만 망설임 신호가 하나뿐이라 A와 B가 모두 성립하지 않아 `CONTINUE`. |
| [C05 망설임 없는 반복 송금](../../fds_agent/fixtures/repeated_without_hesitation_transfer.json) | 현재 흐름은 복귀·금액 수정이 없고 visible 체류 10초다. 현재 행동 라벨은 **0**이다. | 12:55·12:57의 SUCCESS 각 100만 원과 현재 100만 원을 합쳐 `3건/3,000,000원`. A는 거짓이고 거래 이력만으로 B가 참이어서 `HOLD(B)`. |

집계 시작은 세 사건 모두 현재 요청의 `requestedAt=13:00:00.000`에서 10분을 뺀 `12:50:00.000`이며 그 시각을 **포함**한다. 훅 C 조회 때 보이는 커밋된 성공 거래를 세므로 종료 시각 상한을 두지 않는다. C11의 13:00:00.080 성공 거래는 현재 요청의 `requestedAt`보다 늦지만 조회 시각 13:00:00.100에는 이미 커밋됐으므로 포함한다. 현재 요청은 아직 실행되지 않아 조회 결과에 없으며 마지막에 한 번만 가산한다. A가 성립하면 A를 우선하고, B는 행동 라벨·모델 점수 없이 독립적으로 성립할 수 있다. 따라서 C05의 `HOLD(B)`를 라벨 1로 바꾸지 않는다.

## 검증과 한계

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests -p 'test_fixture_receipt.py' -v
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

수신 시각 경계 테스트는 과거 30분·미래 5분 및 흐름 30분의 포함 경계를 확인한다. 세 JSON은 파싱 가능해야 하고, 기대 피처와 A/B 판정은 위 명세·정책 사례표의 계산과 일치해야 한다. 이들은 전체 정책 사례표를 사건 JSON으로 옮긴 목록이 아니라 정상, A, B의 대표 고정 기준이다. 서버 오류·재전송·정책 경계의 나머지 행은 별도 검증 대상이다. 합성 라벨 또는 모델 점수는 실제 금융사기 확률이나 탐지 성능을 입증하지 않는다.

## 결측값 처리 결정 전문

아래는 기존 결측값 처리 문서의 전문을 통합한 내용이다. #894 피처 명세의 결측 표현과 후속 CSV 학습·API 추론 입력을 연결하는 결정이므로 함께 보존한다.

# P6 행동 모델 입력의 결측값 처리

> **범위:** Python 행동 모델의 피처 입력과 학습·추론 직렬화 규칙. 서버의 A/B 보류 판정 기준은 [P6 명세서 §4–6](../reference/p6_fds_ai_agent_spec.md)와 [정책 사례표](../reference/p6_fds_policy_cases.md)를 따른다. 이 문서는 FastAPI나 모델 학습의 구현 완료를 뜻하지 않는다.
>
> **문서 위치:** 이 저장소의 Python 작업 결정이다. 상대 링크는 참고용 복사본이며 P6 계약의 정본은 [corebank-server](https://github.com/corebank-tech/corebank-server/tree/e8acdf2e05a71bd6e5903c68c3607050e16a5991/docs/phase2)다.
>
> **관련 작업:** 행동 피처 명세·고정 사건 #894, 합성 데이터 생성·분할 #895, 모델 학습·평가 #896.

## 1. 선택과 근거

**모델에 들어가는 결측값은 `numpy.nan`(`np.nan`)으로 통일한다.** XGBoost Python API는 `missing` 값으로 `numpy.nan`을 기본 지원한다. 따라서 이 값을 명시적으로 사용하면 별도의 0 대체나 평균 대체 없이 XGBoost의 자체 결측값 처리를 적용할 수 있고, 학습과 추론에서 같은 입력 의미를 유지하기 쉽다. pandas도 CSV의 빈 필드를 결측값으로 읽을 수 있다. [XGBoost Python API](https://xgboost.readthedocs.io/en/stable/python/python_api.html), [pandas `read_csv`](https://pandas.pydata.org/docs/reference/api/pandas.read_csv.html).

이 선택의 근거는 **지원되는 기본 결측값 경로와 전처리의 단순성**이다. `np.nan` 방식이 모든 데이터·환경에서 가장 빠르다는 실측 결과는 없으므로 속도 우위를 보장하지 않는다. 성능이 필요한 경우 같은 조건에서 별도로 측정한다.

`0`은 복귀·재수정이 없거나 측정된 체류가 0초일 때의 유효한 값이다. 결측을 0으로 대체하면 **확인하지 못한 값**과 **확인된 0**을 구별할 수 없으므로 사용하지 않는다. `-1` 같은 별도 센티널도 이 계약에서는 사용하지 않는다.

## 2. 형식별 대응

| 단계 | 결측 표현 | 적용 규칙 |
|---|---|---|
| 원본 사건 JSON 및 피처 JSON | JSON `null` | 선택 `confirmActiveSeconds`가 최종 `SUBMIT_REQUESTED` 배치에서 빠지면 미확인으로 확정한다. 값을 0초 또는 60초로 추정하지 않는다. |
| flow별 학습·검증·시험 CSV | 빈 필드 | 숫자 `0`과 구별한다. 문자 `"null"`, `"NaN"`, `"-1"`을 피처값으로 출력하지 않는다. 모든 피처 열은 고정된 순서로 유지한다. |
| pandas 학습 입력 | `np.nan` | 빈 필드만 결측으로 읽고, 모델 입력 열을 명시된 순서로 선택한 뒤 숫자형으로 변환한다. 숫자가 아닌 비어 있지 않은 값은 오류로 처리한다. |
| API 추론 입력 | `np.nan` | 유효한 흐름의 nullable 피처 `null`을 모델 입력 구성 시 `np.nan`으로 변환한다. 학습과 같은 피처 순서·버전을 확인한다. |
| XGBoost | `missing=np.nan` | 학습과 추론 모두 동일하게 지정한다. |

예시: `backCount=2`, `amountRevisionCount=2`, `confirmActiveSeconds=null`인 C27 사건은 CSV에서 세 번째 피처 칸을 비워 두며, 앞의 두 조건으로 서버의 `hesitationWarning=true`가 성립한다. `backCount=1`, `amountRevisionCount=2`, 체류값 미확인인 C28은 확인된 참이 하나뿐이므로 `hesitationWarning=false`다. pandas와 API 추론 입력에서는 두 사건 모두 결측 칸만 `np.nan`으로 처리한다. 이 정책 계산에 모델의 결측값 처리나 점수를 사용하지 않는다.

### 모델 재학습 여부

이번 변경은 Spring Boot 정책 A가 사용하는 파생 신호의 `backCount` 임계값만 1에서 2로 올린다. XGBoost 입력은 기존과 동일한 정수형 `backCount` 원값이며 합성 행동 라벨도 망설임 3개 중 2개 규칙으로 생성하지 않는다. 따라서 `backCount=1`인 기존 정상·의심 행동 시나리오는 유효한 모델 학습 사례로 유지하고 모델은 재학습하지 않는다. 피처 순서·자료형·허용 범위와 모델 파일은 바뀌지 않으며, 파생 정책 설명이 바뀐 `feature_schema.json`의 무결성 해시만 추론 설정에 갱신한다.

## 3. 구현 시 고정할 입력 경계

1. 모델 입력 피처의 이름·순서는 Python 저장소의 버전 있는 `feature_schema.json`을 따른다. 학습·추론에서 열 이름과 순서를 검증하고, 없는 필수 열이나 알 수 없는 값을 임의로 채우지 않는다.
2. CSV를 읽을 때는 빈 필드만 결측으로 인정하도록 `pd.read_csv(path, keep_default_na=False, na_values=[""])`를 사용한다. 모델 입력 열에는 `pd.to_numeric(..., errors="raise")`을 적용한다. CSV의 메타데이터 열(시나리오 원형·라벨 이유 등)은 모델 피처와 분리한다.
3. `XGBClassifier`를 쓰면 `missing=np.nan`을 명시하고, 이 설정·피처 버전·열 순서·CSV 결측 표기를 `training_config.json`에 남긴다. API 추론도 같은 설정으로 준비한 숫자형 입력을 사용한다.
4. 흐름 자체가 없거나 유효한 피처 벡터를 만들 수 없으면 임의의 전부-`NaN` 벡터로 점수를 만들지 않고 `behaviorRiskScore`를 **제공 불가**로 둔다. 선택 체류값 하나만 미확인인 유효한 흐름은 위 결측 인코딩을 적용할 수 있다.
5. 서버의 A/B 정책은 점수와 무관하다. 행동 정보가 정상 조회됐으나 없을 때 A의 망설임을 추정하지 않고 B는 계속 검사한다. 훅 C의 필수 DB 조회 자체가 실패한 경우의 `ERROR`는 [정책 사례 C24](../reference/p6_fds_policy_cases.md#행동연결오류-사례)를 따른다.

## 4. 재현 검증

- `0`과 미확인 `null`을 각각 JSON → CSV → pandas → 추론 입력으로 변환해 서로 구별되는지 확인한다.
- `confirmActiveSeconds`가 없는 C27·C28 형태에서 `np.nan` 변환과 서버 망설임 판정이 서로 독립적인지 확인한다.
- 같은 `feature_schema.json` 버전·열 순서·설정으로 학습과 추론의 입력 배열을 대조한다. 피처 수나 순서가 다르면 점수 계산을 거부한다.
- 모델이 없거나 추론이 실패해도 정책 B가 모델 없이 성립하는 [C05·C23](../reference/p6_fds_policy_cases.md#행동연결오류-사례) 결과를 유지한다.

이 결정을 [feature_schema.json](../../fds_agent/feature_schema.json)의 `modelMissingValueEncoding`에 반영했다. 생성기·학습·추론을 구현할 때 이 필드와 동일한 변환 규칙을 적용하고, 학습 설정에도 기록한다. 정본 문서와 작업용 복사본의 커밋 차이는 임의로 합치지 않는다.
