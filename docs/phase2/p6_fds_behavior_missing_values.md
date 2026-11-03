# P6 행동 모델 입력의 결측값 처리

> **범위:** Python 행동 모델의 피처 입력과 학습·추론 직렬화 규칙. 서버의 A/B 보류 판정 기준은 [P6 명세서 §4–6](../../fds_agent/docs/reference/p6_fds_ai_agent_spec.md)와 [정책 사례표](../../fds_agent/docs/reference/p6_fds_policy_cases.md)를 따른다. 이 문서는 FastAPI나 모델 학습의 구현 완료를 뜻하지 않는다.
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

예시: `backCount=1`, `amountRevisionCount=2`, `confirmActiveSeconds=null`인 사건은 CSV에서 세 번째 피처 칸을 비워 둔다. pandas와 API 추론 입력에서는 그 칸만 `np.nan`이다. 확인된 참이 앞의 두 조건에 있으므로 서버의 `hesitationWarning`은 여전히 `true`다([정책 사례 C27](../../fds_agent/docs/reference/p6_fds_policy_cases.md#행동연결오류-사례)). `backCount=1`, `amountRevisionCount=1`, 체류값 미확인인 C28은 망설임 근거가 성립하지 않는다. 이 정책 계산에 모델의 결측값 처리나 점수를 사용하지 않는다.

## 3. 구현 시 고정할 입력 경계

1. 모델 입력 피처의 이름·순서는 Python 저장소의 버전 있는 `feature_schema.json`을 따른다. 학습·추론에서 열 이름과 순서를 검증하고, 없는 필수 열이나 알 수 없는 값을 임의로 채우지 않는다.
2. CSV를 읽을 때는 빈 필드만 결측으로 인정하도록 `pd.read_csv(path, keep_default_na=False, na_values=[""])`를 사용한다. 모델 입력 열에는 `pd.to_numeric(..., errors="raise")`을 적용한다. CSV의 메타데이터 열(시나리오 원형·라벨 이유 등)은 모델 피처와 분리한다.
3. `XGBClassifier`를 쓰면 `missing=np.nan`을 명시하고, 이 설정·피처 버전·열 순서·CSV 결측 표기를 `training_config.json`에 남긴다. API 추론도 같은 설정으로 준비한 숫자형 입력을 사용한다.
4. 흐름 자체가 없거나 유효한 피처 벡터를 만들 수 없으면 임의의 전부-`NaN` 벡터로 점수를 만들지 않고 `behaviorRiskScore`를 **제공 불가**로 둔다. 선택 체류값 하나만 미확인인 유효한 흐름은 위 결측 인코딩을 적용할 수 있다.
5. 서버의 A/B 정책은 점수와 무관하다. 행동 정보가 정상 조회됐으나 없을 때 A의 망설임을 추정하지 않고 B는 계속 검사한다. 훅 C의 필수 DB 조회 자체가 실패한 경우의 `ERROR`는 [정책 사례 C24](../../fds_agent/docs/reference/p6_fds_policy_cases.md#행동연결오류-사례)를 따른다.

## 4. 재현 검증

- `0`과 미확인 `null`을 각각 JSON → CSV → pandas → 추론 입력으로 변환해 서로 구별되는지 확인한다.
- `confirmActiveSeconds`가 없는 C27·C28 형태에서 `np.nan` 변환과 서버 망설임 판정이 서로 독립적인지 확인한다.
- 같은 `feature_schema.json` 버전·열 순서·설정으로 학습과 추론의 입력 배열을 대조한다. 피처 수나 순서가 다르면 점수 계산을 거부한다.
- 모델이 없거나 추론이 실패해도 정책 B가 모델 없이 성립하는 [C05·C23](../../fds_agent/docs/reference/p6_fds_policy_cases.md#행동연결오류-사례) 결과를 유지한다.

이 결정을 [feature_schema.json](../../fds_agent/feature_schema.json)의 `modelMissingValueEncoding`에 반영했다. 생성기·학습·추론을 구현할 때 이 필드와 동일한 변환 규칙을 적용하고, 학습 설정에도 기록한다. 정본 문서와 작업용 복사본의 커밋 차이는 임의로 합치지 않는다.
