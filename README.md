# corebank-fds-agent
Python-based FDS investigation agent for Corebank

# P6 계약 문서 복사본
정본 저장소: https://github.com/corebank-tech/corebank-server
원본 경로: docs/phase2/
가져온 커밋: e8acdf2e05a71bd6e5903c68c3607050e16a5991
복사 날짜: 2026-11-04 (KST)

이 디렉터리의 문서는 VS Code 작업을 위한 참고용 복사본이다.
계약을 변경할 때는 corebank-server의 정본을 먼저 수정하고,
복사본을 새 커밋 기준으로 다시 갱신한다.

## #895 합성 행동 데이터

Python 3.11 이상에서 표준 라이브러리만으로 사건 JSONL과 flow별 피처 CSV를 생성한다. 기본 시드·원형·건수·분할은 [설정 파일](fds_agent/synthetic_config.json), 생성 방법과 산출물 경로는 [재현 문서](docs/phase2/p6_synthetic_data_reproduction.md)에 있다. pandas 결측 디코딩 검증까지 실행하려면 테스트 환경에 pandas를 설치한다(검증 버전 3.1.0).

```powershell
.venv/Scripts/python.exe -m pip install pandas==3.1.0  # 선택: 결측 디코딩 검증용
.venv/Scripts/python.exe -m fds_agent.synthetic --config fds_agent/synthetic_config.json --output fds_agent/data/synthetic
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

기본 산출물은 `fds_agent/data/synthetic/cases.jsonl`, `features_train.csv`, `features_validation.csv`, `features_test.csv`, `generation_config.json`, `manifest.json`이다. 모델 학습·평가와 `model.json`·`training_config.json`·`evaluation.json` 생성은 후속 #896 범위이며 아직 실행 명령이 없다. 기존 기본 실행 확인은 `.venv/Scripts/python.exe -m fds_agent`다.
