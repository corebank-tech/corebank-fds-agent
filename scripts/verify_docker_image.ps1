param(
    [string]$Image = "corebank-fds-agent:local",
    [string]$ContainerName = "corebank-fds-agent-local-check",
    [int]$HostPort = 18080
)

$ErrorActionPreference = "Stop"
$scoreToken = "O1-SYNTHETIC-SCORE"
$investigationToken = "O1-SYNTHETIC-INVESTIGATION"
$agentToken = "O1-SYNTHETIC-AGENT"
$baseUrl = "http://127.0.0.1:$HostPort"
$createdContainerId = $null

function Invoke-Api {
    param([string]$Path, [string]$Token, [string]$Body)
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$baseUrl$Path" `
            -Headers @{ Authorization = "Bearer $Token" } -ContentType "application/json" `
            -Body $Body -TimeoutSec 10
        return @{ Status = [int]$response.StatusCode; Body = $response.Content }
    } catch {
        if ($null -eq $_.Exception.Response) { throw }
        $status = [int]$_.Exception.Response.StatusCode
        $body = $_.ErrorDetails.Message
        return @{ Status = $status; Body = $body }
    }
}

function Assert-Equal {
    param($Actual, $Expected, [string]$Label)
    if ($Actual -ne $Expected) { throw "$Label expected=$Expected actual=$Actual" }
    Write-Host "PASS $Label"
}

function Find-ContainerId {
    param([string]$Name)
    $identifier = docker container ls --all --quiet --no-trunc --filter "name=^/$Name$"
    if ($LASTEXITCODE -ne 0) { throw "could not inspect Docker containers" }
    return ($identifier | Select-Object -First 1)
}

$existingContainerId = Find-ContainerId $ContainerName
if ($existingContainerId) {
    throw "container '$ContainerName' already exists; refusing to replace or delete it"
}

try {
    # Build the exact local image that will be inspected below.
    docker build --tag $Image .
    if ($LASTEXITCODE -ne 0) { throw "docker build failed" }

    $pythonVersion = docker run --rm $Image python --version
    if ($LASTEXITCODE -ne 0 -or $pythonVersion -notmatch '^Python 3\.11\.') {
        throw "unexpected Python version: $pythonVersion"
    }
    Write-Host "PASS python-version $pythonVersion"

    $uid = docker run --rm $Image id -u
    Assert-Equal $uid.Trim() "10001" "non-root-user"

    # The CPU runtime must have a consistent dependency graph and the selected XGBoost version.
    docker run --rm $Image python -m pip check
    if ($LASTEXITCODE -ne 0) { throw "pip check failed" }
    $xgboostVersion = docker run --rm $Image python -c "import xgboost; print(xgboost.__version__)"
    if ($LASTEXITCODE -ne 0) { throw "XGBoost import failed" }
    Assert-Equal $xgboostVersion.Trim() "3.2.0" "xgboost-version"

    # Verify both configured digests against the files packaged in the image.
    $hashResult = docker run --rm $Image python -c "import hashlib,json,pathlib; p=pathlib.Path('/app/fds_agent'); c=json.loads((p/'inference_config.json').read_text()); m=p/c['modelPath']; f=p/c['featureSchemaPath']; assert hashlib.sha256(m.read_bytes()).hexdigest()==c['modelSha256']; assert hashlib.sha256(f.read_bytes()).hexdigest()==c['featureSchemaSha256']; print(c['modelVersion'], c['featureVersion'])"
    if ($LASTEXITCODE -ne 0) { throw "model or feature hash mismatch" }
    Write-Host "PASS artifact-hashes $hashResult"

    # Explicit copies plus this inspection prevent experiments and source-only files entering /app.
    docker run --rm $Image python -c "import pathlib; p=pathlib.Path('/app'); assert (p/'fds_agent/api.py').is_file(); assert (p/'fds_agent/data/scale_50k_v1/expanded/model.json').is_file(); assert all(not (p/x).exists() for x in ('.git','.venv','docs','tests')); files=[x for x in p.rglob('*') if x.is_file()]; assert not any(x.suffix in ('.csv','.jsonl') or x.name=='.env' for x in files); assert len([x for x in (p/'fds_agent/data').rglob('*') if x.is_file()])==2"
    if ($LASTEXITCODE -ne 0) { throw "image content allowlist failed" }
    Write-Host "PASS image-content-allowlist"

    $createdContainerId = docker run --detach --rm --name $ContainerName `
        --publish "127.0.0.1:${HostPort}:8000" `
        --env "FDS_SCORE_SERVICE_TOKEN=$scoreToken" `
        --env "FDS_INVESTIGATION_SERVICE_TOKEN=$investigationToken" `
        --env "FDS_AGENT_SERVICE_TOKEN=$agentToken" `
        --env "FDS_BE_INTERNAL_BASE_URL=http://synthetic-be.invalid" $Image
    if ($LASTEXITCODE -ne 0) { throw "container start failed" }
    $createdContainerId = $createdContainerId.Trim()

    # Wait for Uvicorn by polling an authenticated endpoint with an invalid body.
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Seconds 1
        try {
            $probe = Invoke-Api "/internal/fds/behavior-score/predict" $scoreToken "{}"
            if ($probe.Status -eq 400) { $ready = $true; break }
        } catch { }
    }
    if (-not $ready) { throw "Uvicorn did not become ready on port 8000" }
    Write-Host "PASS uvicorn-ready"

    # Keep the internal Swagger contract page available for integration checks.
    $swagger = Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/docs" -TimeoutSec 10
    Assert-Equal ([int]$swagger.StatusCode) 200 "swagger-docs"

    $openApi = Invoke-RestMethod -Uri "$baseUrl/openapi.json" -TimeoutSec 10
    foreach ($path in @("/internal/fds/behavior-score/predict",
                         "/internal/fds/investigations/run")) {
        $operation = $openApi.paths.$path.post
        if ($null -eq $operation.requestBody) { throw "OpenAPI requestBody missing: $path" }
        if ($operation.responses.PSObject.Properties.Name -contains "422") {
            throw "OpenAPI unexpectedly exposes 422: $path"
        }
        if ($null -eq $operation.responses."200".content."application/json".schema) {
            throw "OpenAPI success schema missing: $path"
        }
    }
    Write-Host "PASS openapi-contracts"

    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/redoc" -TimeoutSec 10 | Out-Null
        throw "ReDoc unexpectedly enabled"
    } catch {
        if ($null -eq $_.Exception.Response -or
                [int]$_.Exception.Response.StatusCode -ne 404) { throw }
    }
    Write-Host "PASS redoc-disabled"

    try {
        $cors = Invoke-WebRequest -UseBasicParsing -Method Options `
            -Uri "$baseUrl/internal/fds/behavior-score/predict" `
            -Headers @{ Origin = "https://example.invalid";
                        "Access-Control-Request-Method" = "POST" } -TimeoutSec 10
    } catch {
        if ($null -eq $_.Exception.Response) { throw }
        $cors = $_.Exception.Response
    }
    if ($cors.Headers["Access-Control-Allow-Origin"]) { throw "CORS unexpectedly enabled" }
    Write-Host "PASS cors-disabled"

    $scoreBody = '{"transferHoldId":123,"flowId":"00000000-0000-4000-8000-000000000001","featureVersion":"p6-behavior-v1","features":{"backCount":0,"amountRevisionCount":0,"confirmActiveSeconds":10,"recipientConfirmSeconds":10,"totalFlowSeconds":40}}'
    $investigationBody = '{"investigationId":"inv-docker-check"}'

    Assert-Equal (Invoke-Api "/internal/fds/behavior-score/predict" "" $scoreBody).Status 401 "score-no-auth"
    Assert-Equal (Invoke-Api "/internal/fds/investigations/run" "" $investigationBody).Status 401 "investigation-no-auth"
    Assert-Equal (Invoke-Api "/internal/fds/behavior-score/predict" $investigationToken $scoreBody).Status 401 "investigation-token-on-score"
    Assert-Equal (Invoke-Api "/internal/fds/behavior-score/predict" $agentToken $scoreBody).Status 401 "agent-token-on-score"
    Assert-Equal (Invoke-Api "/internal/fds/investigations/run" $scoreToken $investigationBody).Status 401 "score-token-on-investigation"
    Assert-Equal (Invoke-Api "/internal/fds/investigations/run" $agentToken $investigationBody).Status 401 "agent-token-on-investigation"

    $scoreResponse = Invoke-Api "/internal/fds/behavior-score/predict" $scoreToken $scoreBody
    Assert-Equal $scoreResponse.Status 200 "stored-model-score"
    $scoreData = $scoreResponse.Body | ConvertFrom-Json
    Assert-Equal $scoreData.data.modelVersion "p6-scale-50k-expanded-v1" "selected-model-version"
    if ($scoreData.data.behaviorRiskScore -lt 0 -or $scoreData.data.behaviorRiskScore -gt 1) {
        throw "behaviorRiskScore is outside [0,1]"
    }
    if ([Math]::Abs($scoreData.data.behaviorRiskScore - 0.008967091329395771) -gt 0.0000001) {
        throw "fixed C01 score changed: $($scoreData.data.behaviorRiskScore)"
    }
    Write-Host "PASS fixed-c01-score"

    # Runtime-only secrets must never become image metadata or build layers.
    $history = docker history --no-trunc $Image | Out-String
    foreach ($forbidden in @($scoreToken, $investigationToken, $agentToken, "synthetic-be.invalid")) {
        if ($history.Contains($forbidden)) { throw "docker history contains forbidden runtime value" }
    }
    Write-Host "PASS docker-history-secret-scan"

    $size = docker image inspect $Image --format '{{.Size}}'
    Write-Host "IMAGE_SIZE_BYTES=$size"
    docker history $Image
    if ($LASTEXITCODE -ne 0) { throw "docker history failed" }
} finally {
    # Remove only the exact container created by this invocation.
    if ($createdContainerId) {
        $currentContainerId = Find-ContainerId $ContainerName
        if ($currentContainerId -and
                $currentContainerId.Trim() -eq $createdContainerId) {
            docker rm --force $createdContainerId 2>$null | Out-Null
        }
    }
}
