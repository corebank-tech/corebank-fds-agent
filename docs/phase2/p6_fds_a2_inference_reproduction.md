# A2-2 저장 모델 추론 재현

## 선택 모델과 계약

`fds_agent/data/challenge_training_v1/evaluation.json`의 `selected`는 `baseline`이다. 따라서 A2-2 기본 모델은 난도 사례 추가 학습 모델이 아니라 12원형 50k 확장 모델 `fds_agent/data/scale_50k_v1/expanded/model.json`이다. 모델 버전 `p6-scale-50k-expanded-v1`은 배포 식별자로 `fds_agent/inference_config.json`에 고정했다. 같은 설정에 모델·피처 명세 SHA-256과 피처 버전을 기록하고, 로딩 시 학습 설정의 모델 해시·피처 순서와 대조한다. 파일 해시와 학습 기록이 다르면 추론을 시작하지 않는다.

추론 입력은 정본 API 계약 §12의 `transferHoldId`, `flowId`, `featureVersion`, `features` 다섯 피처다. 순서는 `feature_schema.json`의 `modelInputOrder`를 따른다. `confirmActiveSeconds`와 `recipientConfirmSeconds`의 `null`만 `np.nan`으로 바꾼다. 나머지 필수 피처가 없거나 flow ID가 유효하지 않으면 점수를 계산하지 않는다. 이 모듈은 점수만 반환하며 HTTP 상태·인증·시간 제한은 A2-3에서 구현한다.

## 실행

저장소 루트에서:

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-model.txt
.venv/Scripts/python.exe -m unittest discover -s tests -p test_inference.py -v
```

Python 호출 예:

```python
from fds_agent.inference import BehaviorScorer

scorer = BehaviorScorer()
result = scorer.predict({
    "transferHoldId": 123,
    "flowId": "3f1c2b7e-8a4d-4f0e-9c1a-2b6d5e7f8a90",
    "featureVersion": "p6-behavior-v1",
    "features": {
        "backCount": 1, "amountRevisionCount": 2,
        "confirmActiveSeconds": 71, "recipientConfirmSeconds": 15,
        "totalFlowSeconds": 100,
    },
})
```

고정 사건 세 건의 기준 점수(C01·C05 `0.008967091329395771`, C11 `0.9911045432090759`)는 선택된 50k 모델을 직접 로드해 A1 피처로 계산한 값이며 테스트에 고정했다. 테스트는 이 값 및 별도 재로딩 결과와 추론 모듈의 점수를 비교한다. 키 순서 변경, `null`과 0, 경계값, 표현할 수 없을 만큼 큰 정수, 형식·범위 오류, 모델 부재·해시 불일치·손상을 검사한다. 이 점수는 합성 행동 모델의 보조 신호이며 실제 사기 확률이 아니다.
