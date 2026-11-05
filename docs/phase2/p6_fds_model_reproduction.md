# P6 행동 모델 학습·평가 재현 (#896)

## 입력과 선택 규칙

[사전 평가 계획](./p6_fds_model_evaluation_plan.md)에 기록한 기준 모델, 후보 범위와 선택 기준을 사용했다. [#895 산출물](../../fds_agent/data/synthetic/)의 300건과 train 120·validation 80·test 100 원형별 분할을 변경하지 않았다. 입력 피처는 [명세](../../fds_agent/feature_schema.json)의 5개만 지정 순서로 사용한다. CSV 빈 필드는 pandas의 `NaN`, XGBoost의 `missing=np.nan`으로 처리하며 0으로 대체하지 않는다. 원형·flow ID·라벨 이유·정책 결과는 모델 입력에 넣지 않는다.

정본 계약은 corebank-server의 `docs/phase2/`를 따른다. 현지 서버 체크아웃은 `docs/795-uat-results` 브랜치라 P6 문서가 작업 트리에 없지만, 이 저장소의 [참고 문서](../reference/) 네 파일의 Git blob 해시는 README에 적힌 정본 커밋 `e8acdf2e05a71bd6e5903c68c3607050e16a5991`과 일치한다. 계약은 변경하지 않았다.

## 설치와 재실행

Python 3.11 환경의 저장소 루트에서 실행한다. 검증 환경은 Python 3.11.7, NumPy 2.4.6, pandas 3.1.0, scikit-learn 1.9.1, XGBoost 3.2.0이다.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m fds_agent.train --data fds_agent/data/synthetic --output fds_agent/data/model
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

학습 코드는 [train.py](../../fds_agent/train.py)다. 산출물은 [baseline_model.json](../../fds_agent/data/model/baseline_model.json), [model.json](../../fds_agent/data/model/model.json), [training_config.json](../../fds_agent/data/model/training_config.json), [evaluation.json](../../fds_agent/data/model/evaluation.json)이다. 설정에는 생성 시드 895, 학습 시드 896, 데이터·고정 사건·피처 명세 해시, 피처 순서·버전·결측 규칙, 모델 파라미터·임계값·패키지 버전이 남는다. 매니페스트 해시와 JSONL·CSV의 라벨·피처 일치도 검사한다. 시험 CSV는 후보와 임계값 선택이 완료된 뒤 연다.

## 검증 결과와 오류 분석

기준 모델은 train 120건에서 TP 60·FP 0·FN 0·TN 60이었다. validation 80건에서는 TP 20·FP 20·FN 20·TN 20, Precision 0.50, Recall 0.50, F1 0.50, PR-AUC 0.50, 오탐률 0.50이었다. 오류 사건 ID와 원형별 점수는 [evaluation.json](../../fds_agent/data/model/evaluation.json)의 `validationErrors`와 `validationByPrototype`에 있다.

검증의 합법적 금액 재수정 원형 20건 모두 오탐이었고, 의심 원형 `scripted_return_long_confirmation` 20건 모두 미탐이었다. 반면 정상적인 긴 확인 20건과 망설임 없는 반복 송금 20건은 train에 있으며 모두 정상으로 분류했다. 이 둘은 학습 원형이므로 새 원형에 대한 일반화 근거가 아니다. 시험의 체류값 누락 정상 20건·의심 20건은 모두 맞췄다. 결측은 두 원형에서 각각 `NaN`으로 모델에 전달했다. [evaluation.json](../../fds_agent/data/model/evaluation.json)의 `specialCases`에 별도 결과를 남겼다.

제한된 후보 16개 × 임계값 5개를 검증셋에서만 비교했다. 검증 오탐률 25% 이하 후보는 32개였지만 모두 F1 0이었다. 따라서 사전 규칙상 기준 모델을 최종 모델로 유지했다. **선택 모델도 오탐률 25% 조건은 충족하지 못한다.** 개선 성공이나 실무 적용 가능성을 주장하지 않는다. 원형별 피처 패턴이 좁고 서로 다른 라벨에 유사한 패턴이 있어, 현재 다섯 피처·원형 구성에서는 이 오류를 단순 파라미터 변경으로 해소하지 못했다.

| 합성 시험셋 100건 | 기준 모델 | 선택 모델 |
|---|---:|---:|
| TP / FP / FN / TN | 40 / 0 / 0 / 60 | 40 / 0 / 0 / 60 |
| Precision / Recall / F1 | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 |
| PR-AUC / 오탐률 | 1.00 / 0.00 | 1.00 / 0.00 |
| 정상 오탐 / 의심 미탐 | 0 / 0건 | 0 / 0건 |

저장한 `model.json`을 다시 읽어 C01은 행동 점수 약 0.02024·정책 `CONTINUE`, C11은 약 0.97976·정책 `HOLD(A)`, C05는 약 0.02024·정책 `HOLD(B)`로 확인했다. 정책 A/B는 모델 점수와 무관한 서버 판정이며, C05처럼 정책 B 보류와 행동 라벨 0이 함께 가능하다.

같은 입력으로 두 임시 디렉터리에 재학습한 `baseline_model.json`, `model.json`, `training_config.json`, `evaluation.json`의 바이트별 SHA-256이 각각 일치했다. 전체 8개 테스트가 통과했다.

## 해석과 다음 실험

포트폴리오에 쓸 수 있는 실측 문장: **“합성 시험셋 100건에서 XGBoost의 F1은 1.00→1.00, 정상 오탐은 0→0건, 의심 행동 미탐은 0→0건이었다. 검증셋의 원형별 오류는 개선되지 않았고 파라미터 튜닝만으로 성능 개선을 입증하지 못했다.”**

시험 원형은 5개뿐이고 각 원형의 변형 20건은 서로 독립된 표본이 아니다. 시험셋의 완벽한 점수는 이번 분할의 제한된 합성 원형에 대한 결과일 뿐 실제 사기 탐지 성능이나 사기 확률을 뜻하지 않는다. 후속 실험에서는 금액 재수정의 정상·의심 맥락을 구분할 행동 근거와 다양한 원형을 설계하고 별도의 독립 시험셋을 마련해야 한다. 기존 시험셋의 오류를 보고 학습 데이터를 바꾸면 이 시험셋을 최종 평가에 재사용하지 않는다. 이번 #896의 생성 데이터와 분할은 변경하지 않았다.
