#!/usr/bin/env bash
set -euo pipefail

agent_base_url="http://127.0.0.1:8000"
be_base_url=""
external_base_url=""
log_paths=()
failures=0

usage() {
  cat <<'EOF'
Usage: scripts/verify_a3_o1.sh [options]
  --agent-base-url URL       Python Agent URL (default: http://127.0.0.1:8000)
  --be-base-url URL          Optional BE URL for Agent token checks
  --external-base-url URL    Optional public URL for proxy exposure checks
  --log-path PATHS           Log file path; repeat or separate paths with ';' or ','
EOF
}

while (($#)); do
  case "$1" in
    --agent-base-url) agent_base_url="$2"; shift 2 ;;
    --be-base-url) be_base_url="$2"; shift 2 ;;
    --external-base-url) external_base_url="$2"; shift 2 ;;
    --log-path)
      IFS=';,' read -r -a values <<< "$2"
      log_paths+=("${values[@]}")
      shift 2
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

result() { printf '[%s] %s\n' "$1" "$2"; }
assert_result() {
  if eval "$1"; then result PASS "$2"; else result FAIL "$2"; ((failures += 1)); fi
}

request() {
  local method="$1" url="$2" token="$3" body="${4:-}" body_file
  body_file="$(mktemp)"
  if [[ -n "$body" ]]; then
    HTTP_STATUS="$(curl --silent --show-error --output "$body_file" --write-out '%{http_code}' \
      --request "$method" --header "Authorization: Bearer $token" \
      --header 'Content-Type: application/json' --data "$body" "$url")" || {
        rm -f "$body_file"
        return 1
      }
  else
    HTTP_STATUS="$(curl --silent --show-error --output "$body_file" --write-out '%{http_code}' \
      --request "$method" --header "Authorization: Bearer $token" "$url")" || {
        rm -f "$body_file"
        return 1
      }
  fi
  HTTP_BODY="$(cat "$body_file")"
  rm -f "$body_file"
}

score_token="${FDS_SCORE_SERVICE_TOKEN:-}"
investigation_token="${FDS_INVESTIGATION_SERVICE_TOKEN:-}"
agent_token="${FDS_AGENT_SERVICE_TOKEN:-}"

tokens_ready=false
if [[ -n "$score_token" && -n "$investigation_token" && -n "$agent_token" \
      && "$score_token" != "$investigation_token" \
      && "$score_token" != "$agent_token" \
      && "$investigation_token" != "$agent_token" ]]; then
  tokens_ready=true
fi
assert_result "$tokens_ready" "세 서비스 토큰이 존재하고 서로 다름"
[[ "$tokens_ready" == true ]] || exit 1

invalid_investigation='{"investigationId":"o1-log-mask-test","transferHoldId":123,"policyCode":"A","policyEvidence":{"count10m":3,"amount10m":1500000},"behaviorSummary":{"backCount":1,"amountRevisionCount":2,"confirmActiveSeconds":71,"behaviorScoreStatus":"UNAVAILABLE","behaviorRiskScore":null,"modelVersion":null,"featureVersion":null},"transferSummary":{"amount":500000,"recipientAccountMasked":"123456789012"},"marker":"O1-REQUEST-BODY-MARKER"}'

# 교차 토큰이 Python의 다른 내부 기능을 호출하지 못하는지 확인한다.
request POST "$agent_base_url/internal/fds/behavior-score/predict" "$investigation_token" '{}'
assert_result "[[ '$HTTP_STATUS' == 401 ]]" "조사 토큰의 점수 API 교차 사용 거부"
request POST "$agent_base_url/internal/fds/investigations/run" "$score_token" "$invalid_investigation"
assert_result "[[ '$HTTP_STATUS' == 401 ]]" "점수 토큰의 조사 API 교차 사용 거부"
request POST "$agent_base_url/internal/fds/investigations/run" "$agent_token" "$invalid_investigation"
assert_result "[[ '$HTTP_STATUS' == 401 ]]" "Agent 토큰의 조사 API 교차 사용 거부"

request POST "$agent_base_url/internal/fds/investigations/run" "$investigation_token" "$invalid_investigation"
assert_result "[[ '$HTTP_STATUS' == 400 ]]" "잘못된 조사 입력의 안전한 400 응답"

forbidden=("$score_token" "$investigation_token" "$agent_token" '123456789012' \
  'O1-REQUEST-BODY-MARKER' 'Traceback')
response_safe=true
for value in "${forbidden[@]}"; do
  [[ -z "$value" || "$HTTP_BODY" != *"$value"* ]] || response_safe=false
done
assert_result "$response_safe" "오류 응답에 비밀값·원문 계좌·본문 marker·스택 없음"

if [[ -n "$be_base_url" ]]; then
  request GET "$be_base_url/api/v1/internal/fds/holds/123/history" "$investigation_token"
  assert_result "[[ '$HTTP_STATUS' == 401 || '$HTTP_STATUS' == 403 ]]" \
    "조사 토큰의 BE Agent Tool 교차 사용 거부"
else
  result SKIPPED "BE 주소 미지정: Python→BE 인증 교차 검증"
fi

if ((${#log_paths[@]})); then
  logs_exist=true
  for path in "${log_paths[@]}"; do [[ -f "$path" ]] || logs_exist=false; done
  assert_result "$logs_exist" "지정한 로그 파일이 모두 존재함"
  if [[ "$logs_exist" == true ]]; then
    logs_safe=true
    for value in "${forbidden[@]}"; do
      [[ -z "$value" ]] || ! grep -Fq -- "$value" "${log_paths[@]}" || logs_safe=false
    done
    assert_result "$logs_safe" "로그에 비밀값·원문 계좌·본문 marker·스택 없음"
  fi
else
  result SKIPPED "로그 경로 미지정: Uvicorn·BE·프록시 로그 검사"
fi

if [[ -n "$external_base_url" ]]; then
  # 외부 프록시는 내부 경로를 애플리케이션까지 전달하지 않아야 한다.
  for path in /internal/fds/investigations/run /internal/fds/behavior-score/predict \
      /api/v1/internal/fds/holds/123/history; do
    request POST "$external_base_url$path" 'O1-SYNTHETIC-EXTERNAL' '{}'
    assert_result "[[ '$HTTP_STATUS' == 403 || '$HTTP_STATUS' == 404 ]]" "외부 경로 차단: $path"
  done
else
  result SKIPPED "외부 주소 미지정: 프록시 내부 경로 차단 검사"
fi

((failures == 0))
