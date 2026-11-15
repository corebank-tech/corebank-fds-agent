#!/usr/bin/env bash
set -euo pipefail

image="corebank-fds-agent:local"
container_name="corebank-fds-agent-local-check"
host_port=18080

usage() {
  cat <<'EOF'
Usage: scripts/verify_docker_image.sh [options]
  --image IMAGE              Image tag (default: corebank-fds-agent:local)
  --container-name NAME      Validation container name
  --host-port PORT           Host loopback port (default: 18080)
EOF
}

while (($#)); do
  case "$1" in
    --image) image="$2"; shift 2 ;;
    --container-name) container_name="$2"; shift 2 ;;
    --host-port) host_port="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

score_token='O1-SYNTHETIC-SCORE'
investigation_token='O1-SYNTHETIC-INVESTIGATION'
agent_token='O1-SYNTHETIC-AGENT'
base_url="http://127.0.0.1:$host_port"
created_container_id=""
python_bin="${PYTHON_BIN:-./.venv/Scripts/python.exe}"
[[ -x "$python_bin" ]] || python_bin="${PYTHON_BIN:-python}"
git_sha="${GIT_SHA:-$(git rev-parse HEAD)}"

find_container_id() {
  # Pass the anchored Docker name filter without Git Bash path rewriting.
  MSYS_NO_PATHCONV=1 docker container ls --all --quiet --no-trunc \
    --filter "name=^/${1}$" | head -n 1
}

cleanup() {
  if [[ -n "$created_container_id" ]]; then
    local current_id
    current_id="$(find_container_id "$container_name")"
    if [[ -n "$current_id" && "$current_id" == "$created_container_id" ]]; then
      docker rm --force "$created_container_id" >/dev/null
    fi
  fi
}
trap cleanup EXIT

existing_container_id="$(find_container_id "$container_name")"
if [[ -n "$existing_container_id" ]]; then
  echo "container '$container_name' already exists; refusing to replace or delete it" >&2
  exit 1
fi

assert_equal() {
  local actual="$1" expected="$2" label="$3"
  [[ "$actual" == "$expected" ]] || {
    echo "$label expected=$expected actual=$actual" >&2
    exit 1
  }
  echo "PASS $label"
}

request() {
  local path="$1" token="$2" body="$3" body_file
  body_file="$(mktemp)"
  HTTP_STATUS="$(curl --silent --show-error --output "$body_file" --write-out '%{http_code}' \
    --request POST --header "Authorization: Bearer $token" \
    --header 'Content-Type: application/json' --data "$body" "$base_url$path")"
  HTTP_BODY="$(cat "$body_file")"
  rm -f "$body_file"
}

# Build the exact local image that will be inspected below.
docker build --build-arg "GIT_SHA=$git_sha" --tag "$image" .

revision="$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')"
assert_equal "$revision" "$git_sha" 'oci-git-revision'

python_version="$(docker run --rm "$image" python --version 2>&1)"
[[ "$python_version" =~ ^Python\ 3\.11\. ]] || { echo "unexpected Python version: $python_version" >&2; exit 1; }
echo "PASS python-version $python_version"

uid="$(docker run --rm "$image" id -u)"
assert_equal "$uid" '10001' 'non-root-user'

# The CPU runtime must have a consistent dependency graph and the selected XGBoost version.
docker run --rm "$image" python -m pip check
xgboost_version="$(docker run --rm "$image" python -c 'import xgboost; print(xgboost.__version__)')"
assert_equal "$xgboost_version" '3.2.0' 'xgboost-version'

# Verify both configured digests against the files packaged in the image.
hash_result="$(docker run --rm "$image" python -c "import hashlib,json,pathlib; p=pathlib.Path('/app/fds_agent'); c=json.loads((p/'inference_config.json').read_text()); m=p/c['modelPath']; f=p/c['featureSchemaPath']; assert hashlib.sha256(m.read_bytes()).hexdigest()==c['modelSha256']; assert hashlib.sha256(f.read_bytes()).hexdigest()==c['featureSchemaSha256']; print(c['modelVersion'], c['featureVersion'])")"
echo "PASS artifact-hashes $hash_result"

# Explicit copies plus this inspection prevent experiments and source-only files entering /app.
docker run --rm "$image" python -c "import pathlib; p=pathlib.Path('/app'); assert (p/'fds_agent/api.py').is_file(); assert (p/'fds_agent/data/scale_50k_v1/expanded/model.json').is_file(); assert all(not (p/x).exists() for x in ('.git','.venv','docs','tests')); files=[x for x in p.rglob('*') if x.is_file()]; assert not any(x.suffix in ('.csv','.jsonl') or x.name=='.env' for x in files); assert len([x for x in (p/'fds_agent/data').rglob('*') if x.is_file()])==2"
echo 'PASS image-content-allowlist'

created_container_id="$(docker run --detach --rm --name "$container_name" \
  --publish "127.0.0.1:${host_port}:8000" \
  --env "FDS_SCORE_SERVICE_TOKEN=$score_token" \
  --env "FDS_INVESTIGATION_SERVICE_TOKEN=$investigation_token" \
  --env "FDS_AGENT_SERVICE_TOKEN=$agent_token" \
  --env 'FDS_BE_INTERNAL_BASE_URL=http://synthetic-be.invalid' "$image")"

# Wait for the container readiness endpoint used by Compose.
ready=false
for _ in {1..30}; do
  sleep 1
  if [[ "$(curl --silent --output /dev/null --write-out '%{http_code}' "$base_url/health" || true)" == 200 ]]; then
    ready=true
    break
  fi
done
[[ "$ready" == true ]] || { echo 'Uvicorn did not become ready on port 8000' >&2; exit 1; }
echo 'PASS uvicorn-ready'
for _ in {1..30}; do
  health_status="$(docker inspect "$created_container_id" --format '{{.State.Health.Status}}')"
  [[ "$health_status" == healthy ]] && break
  sleep 1
done
assert_equal "$health_status" healthy docker-healthcheck

assert_equal "$(curl --silent --output /dev/null --write-out '%{http_code}' "$base_url/docs")" 200 swagger-docs

openapi_file="$(mktemp)"
curl --silent --show-error --fail "$base_url/openapi.json" --output "$openapi_file"
"$python_bin" - "$openapi_file" <<'PY'
import json
import sys

document = json.load(open(sys.argv[1], encoding="utf-8"))
expected = {
    "/internal/fds/behavior-score/predict": {"200", "400", "401", "409", "500", "503", "504"},
    "/internal/fds/investigations/run": {"200", "400", "401", "500", "502", "503", "504"},
}
for path, statuses in expected.items():
    operation = document["paths"][path]["post"]
    assert operation.get("requestBody", {}).get("required") is True
    assert set(operation["responses"]) == statuses
    assert "422" not in operation["responses"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]
PY
rm -f "$openapi_file"
echo 'PASS openapi-contracts'

assert_equal "$(curl --silent --output /dev/null --write-out '%{http_code}' "$base_url/redoc")" 404 redoc-disabled
cors_headers="$(curl --silent --dump-header - --output /dev/null --request OPTIONS \
  --header 'Origin: https://example.invalid' \
  --header 'Access-Control-Request-Method: POST' \
  "$base_url/internal/fds/behavior-score/predict")"
if grep -qi '^access-control-allow-origin:' <<< "$cors_headers"; then
  echo 'CORS unexpectedly enabled' >&2
  exit 1
fi
echo 'PASS cors-disabled'

score_body='{"transferHoldId":123,"flowId":"00000000-0000-4000-8000-000000000001","featureVersion":"p6-behavior-v1","features":{"backCount":0,"amountRevisionCount":0,"confirmActiveSeconds":10,"recipientConfirmSeconds":10,"totalFlowSeconds":40}}'
investigation_body='{"investigationId":"inv-docker-check"}'

request /internal/fds/behavior-score/predict '' "$score_body"; assert_equal "$HTTP_STATUS" 401 score-no-auth
request /internal/fds/investigations/run '' "$investigation_body"; assert_equal "$HTTP_STATUS" 401 investigation-no-auth
request /internal/fds/behavior-score/predict "$investigation_token" "$score_body"; assert_equal "$HTTP_STATUS" 401 investigation-token-on-score
request /internal/fds/behavior-score/predict "$agent_token" "$score_body"; assert_equal "$HTTP_STATUS" 401 agent-token-on-score
request /internal/fds/investigations/run "$score_token" "$investigation_body"; assert_equal "$HTTP_STATUS" 401 score-token-on-investigation
request /internal/fds/investigations/run "$agent_token" "$investigation_body"; assert_equal "$HTTP_STATUS" 401 agent-token-on-investigation

request /internal/fds/behavior-score/predict "$score_token" "$score_body"
assert_equal "$HTTP_STATUS" 200 stored-model-score
score_file="$(mktemp)"
printf '%s' "$HTTP_BODY" > "$score_file"
"$python_bin" - "$score_file" <<'PY'
import json
import math
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))["data"]
assert data["modelVersion"] == "p6-scale-50k-expanded-v1"
assert 0 <= data["behaviorRiskScore"] <= 1
assert math.isclose(data["behaviorRiskScore"], 0.008967091329395771, abs_tol=1e-7)
PY
rm -f "$score_file"
echo 'PASS selected-model-version'
echo 'PASS fixed-c01-score'

# Runtime-only secrets must never become image metadata or build layers.
history="$(docker history --no-trunc "$image")"
for forbidden in "$score_token" "$investigation_token" "$agent_token" synthetic-be.invalid; do
  [[ "$history" != *"$forbidden"* ]] || { echo 'docker history contains forbidden runtime value' >&2; exit 1; }
done
echo 'PASS docker-history-secret-scan'

size="$(docker image inspect "$image" --format '{{.Size}}')"
echo "IMAGE_SIZE_BYTES=$size"
docker history "$image"
