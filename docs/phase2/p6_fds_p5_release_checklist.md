# P5 Python FDS Agent O1 릴리즈 체크리스트

## 배포 전

- [ ] PR 리뷰·승인 및 이슈 #13 연결
- [ ] 최종 전체 Git SHA와 로컬 전체 테스트 결과 확인
- [ ] 이미지 build·`pip check`·모델/피처 SHA·OCI revision 확인
- [ ] Registry repository와 push 권한 확인
- [ ] BE와 Agent의 Compose 파일 및 비공개 env file을 각각 백업
- [ ] `docker inspect corebank-server --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^SPRING_PROFILES_ACTIVE='`로 현재 프로필 기록
- [ ] 현재 값이 `prod,qa-seed`이면 변경안에도 그대로 유지
- [ ] 세 운영 토큰이 서로 다르고 CR/LF가 없는지 비밀 저장소에서 확인
- [ ] 기존 서버/Agent 이미지 태그와 digest 기록

## 이미지 릴리즈

- [ ] 전체 SHA를 `GIT_SHA` build arg와 image tag에 사용
- [ ] Registry push 및 digest 기록
- [ ] OCI `org.opencontainers.image.revision`이 전체 SHA와 일치
- [ ] `docker history --no-trunc`에 토큰·내부 주소가 없음

## O1 배포

- [ ] [Agent Compose](../../deploy/o1/docker-compose.fds-agent.yml)가 독립 프로젝트인지 확인
- [ ] BE Compose에서 Agent 서비스 정의와 `depends_on`이 없는지 확인
- [ ] `corebank-fds-shared` external network를 한 번 생성
- [ ] BE와 Agent가 공용 network에 각각 연결되고 Agent에 `ports`가 없는지 확인
- [ ] 각 프로젝트 비공개 env file 권한이 최소 권한인지 확인
- [ ] 양쪽 `docker compose config`에서 SHA tag·profile·세 URL 확인

```bash
export FDS_AGENT_IMAGE='<REGISTRY>/<NAMESPACE>/corebank-fds-agent'
export FDS_AGENT_TAG='<FULL_VERIFIED_GIT_SHA>'
export FDS_AGENT_ENV_FILE='<PRIVATE_AGENT_ENV_FILE>'
docker network inspect corebank-fds-shared >/dev/null 2>&1 || \
  docker network create corebank-fds-shared

cd /home/ubuntu/corebank-fds-agent
docker compose -f deploy/o1/docker-compose.fds-agent.yml config --quiet
docker compose -f deploy/o1/docker-compose.fds-agent.yml pull corebank-fds-agent
docker compose -f deploy/o1/docker-compose.fds-agent.yml up -d corebank-fds-agent
```

BE는 BE 저장소에서 `docker-compose.yml`과 `docker-compose.fds.yml`만 병합한다. Agent Compose를 BE 명령에
추가하지 않는다. 실제 배치 경로는 P5가 O1에서 확인한다.
- [ ] Agent 프로젝트에서 `docker compose pull`과 `up -d` 실행
- [ ] BE 프로젝트는 Agent와 독립적으로 기동되는지 확인
- [ ] 컨테이너 내부에서 `http://corebank-fds-agent:8000/health` 200 확인
- [ ] 점수·조사·Tool·callback 스모크 테스트
- [ ] 조사 `PENDING → RUNNING → COMPLETED`, snapshot·보고서 저장 확인

## 외부 차단·로그 보안

- [ ] Agent 프로젝트에서 `docker compose port corebank-fds-agent 8000`이 빈 결과
- [ ] 외부에서 Agent API, `/docs`, `/openapi.json`, `/health` 접근 실패
- [ ] reverse proxy에 `/internal/fds/**`, Agent Swagger 경로가 없음
- [ ] Python·Uvicorn·BE·proxy 로그에서 토큰, `Authorization`, 원문 계좌, 전체 본문, `Traceback` 검색 결과 없음

## 자원과 지연 측정

```bash
docker stats --no-stream corebank-fds-agent corebank-server
docker inspect corebank-fds-agent --format '{{.RestartCount}} {{.State.OOMKilled}} {{.State.Health.Status}}'
docker system df
vmstat 1 60
```

- [ ] Agent CPU 지속 70% 미만, host CPU 여유 20% 이상
- [ ] Agent 메모리 사용 후 host available memory 20% 이상
- [ ] OOM 0회, 비계획 재시작 0회
- [ ] 점수 Python 3초·BE 전체 5초 미만
- [ ] 조사 60초 미만, timeout/error 비율 1% 미만
- [ ] 기존 Spring 주요 API p95가 배포 전 대비 20% 넘게 악화되지 않음

하나라도 반복 초과하거나 Agent 장애가 Spring에 전파되면 Agent 전용 EC2 분리 후속 이슈를 만든다. 이번 릴리즈에서 새 EC2를 만들지 않는다.

## 롤백

- [ ] Agent 프로젝트에서 `docker compose stop corebank-fds-agent`
- [ ] Agent의 이전 Compose·env file과 이전 image tag 복원
- [ ] Agent 프로젝트 `docker compose config` 재검증 후 이전 이미지 기동
- [ ] BE 프로젝트와 기존 DB·Redis 컨테이너가 계속 실행 중인지 확인
- [ ] Spring health와 HELD 사건 상태 확인
- [ ] PENDING/RUNNING 작업이 임대 만료 후 재선점되는지 확인
- [ ] 승인·거절·원장 변경이 자동 발생하지 않았는지 확인
- [ ] 롤백 사유·시각·이전/복원 digest 기록

