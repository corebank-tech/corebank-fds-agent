param(
    [string]$AgentBaseUrl = "http://127.0.0.1:8000",
    [string]$BeBaseUrl,
    [string]$ExternalBaseUrl,
    [string[]]$LogPath = @()
)

$ErrorActionPreference = "Stop"
$failures = 0
$normalizedLogPath = @($LogPath | ForEach-Object { $_ -split "[;,]" } |
    Where-Object { -not [string]::IsNullOrWhiteSpace($_) })

function Write-Result([string]$Status, [string]$Name) {
    Write-Host "[$Status] $Name"
}

function Assert-Result([bool]$Condition, [string]$Name) {
    if ($Condition) {
        Write-Result "PASS" $Name
    } else {
        Write-Result "FAIL" $Name
        $script:failures++
    }
}

function Invoke-SafeRequest([string]$Method, [string]$Uri, [string]$Token, [string]$Body = "") {
    $headers = @{ Authorization = "Bearer $Token" }
    try {
        $response = Invoke-WebRequest -Method $Method -Uri $Uri -Headers $headers `
            -ContentType "application/json" -Body $Body -UseBasicParsing
        return @{ Status = [int]$response.StatusCode; Body = [string]$response.Content }
    } catch {
        if ($null -eq $_.Exception.Response) { throw }
        $response = $_.Exception.Response
        $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
        try { $content = $reader.ReadToEnd() } finally { $reader.Dispose() }
        return @{ Status = [int]$response.StatusCode; Body = $content }
    }
}

$scoreToken = $env:FDS_SCORE_SERVICE_TOKEN
$investigationToken = $env:FDS_INVESTIGATION_SERVICE_TOKEN
$agentToken = $env:FDS_AGENT_SERVICE_TOKEN
$tokensReady = $scoreToken -and $investigationToken -and $agentToken -and `
    $scoreToken -ne $investigationToken -and $scoreToken -ne $agentToken -and `
    $investigationToken -ne $agentToken
Assert-Result ([bool]$tokensReady) "세 서비스 토큰이 존재하고 서로 다름"
if (-not $tokensReady) { exit 1 }

$invalidInvestigation = @{
    investigationId = "o1-log-mask-test"
    transferHoldId = 123
    policyCode = "A"
    policyEvidence = @{ count10m = 3; amount10m = 1500000 }
    behaviorSummary = @{
        backCount = 1; amountRevisionCount = 2; confirmActiveSeconds = 71
        behaviorScoreStatus = "UNAVAILABLE"; behaviorRiskScore = $null
        modelVersion = $null; featureVersion = $null
    }
    transferSummary = @{ amount = 500000; recipientAccountMasked = "123456789012" }
    marker = "O1-REQUEST-BODY-MARKER"
} | ConvertTo-Json -Depth 6 -Compress

# 교차 토큰이 Python의 다른 내부 기능을 호출하지 못하는지 확인한다.
$scoreWithInvestigation = Invoke-SafeRequest "POST" "$AgentBaseUrl/internal/fds/behavior-score/predict" $investigationToken "{}"
Assert-Result ($scoreWithInvestigation.Status -eq 401) "조사 토큰의 점수 API 교차 사용 거부"
$investigationWithScore = Invoke-SafeRequest "POST" "$AgentBaseUrl/internal/fds/investigations/run" $scoreToken $invalidInvestigation
Assert-Result ($investigationWithScore.Status -eq 401) "점수 토큰의 조사 API 교차 사용 거부"
$investigationWithAgent = Invoke-SafeRequest "POST" "$AgentBaseUrl/internal/fds/investigations/run" $agentToken $invalidInvestigation
Assert-Result ($investigationWithAgent.Status -eq 401) "Agent 토큰의 조사 API 교차 사용 거부"

$invalidResponse = Invoke-SafeRequest "POST" "$AgentBaseUrl/internal/fds/investigations/run" $investigationToken $invalidInvestigation
Assert-Result ($invalidResponse.Status -eq 400) "잘못된 조사 입력의 안전한 400 응답"
$forbidden = @($scoreToken, $investigationToken, $agentToken, "123456789012", "O1-REQUEST-BODY-MARKER", "Traceback")
$responseSafe = -not ($forbidden | Where-Object { $_ -and $invalidResponse.Body.Contains($_) })
Assert-Result $responseSafe "오류 응답에 비밀값·원문 계좌·본문 marker·스택 없음"

if ($BeBaseUrl) {
    $beCross = Invoke-SafeRequest "GET" "$BeBaseUrl/api/v1/internal/fds/holds/123/history" $investigationToken
    Assert-Result ($beCross.Status -in @(401, 403)) "조사 토큰의 BE Agent Tool 교차 사용 거부"
} else {
    Write-Result "SKIPPED" "BE 주소 미지정: Python→BE 인증 교차 검증"
}

if ($normalizedLogPath.Count -gt 0) {
    $existingLogs = @($normalizedLogPath | Where-Object { Test-Path -LiteralPath $_ })
    Assert-Result ($existingLogs.Count -eq $normalizedLogPath.Count) "지정한 로그 파일이 모두 존재함"
    if ($existingLogs.Count -gt 0) {
        $logText = ($existingLogs | ForEach-Object { Get-Content -Raw -LiteralPath $_ }) -join "`n"
        $logsSafe = -not ($forbidden | Where-Object { $_ -and $logText.Contains($_) })
        Assert-Result $logsSafe "로그에 비밀값·원문 계좌·본문 marker·스택 없음"
    }
} else {
    Write-Result "SKIPPED" "로그 경로 미지정: Uvicorn·BE·프록시 로그 검사"
}

if ($ExternalBaseUrl) {
    # 외부 프록시는 내부 경로를 애플리케이션까지 전달하지 않아야 한다.
    foreach ($path in @("/internal/fds/investigations/run", "/internal/fds/behavior-score/predict", "/api/v1/internal/fds/holds/123/history")) {
        $external = Invoke-SafeRequest "POST" "$ExternalBaseUrl$path" "O1-SYNTHETIC-EXTERNAL" "{}"
        Assert-Result ($external.Status -in @(403, 404)) "외부 경로 차단: $path"
    }
} else {
    Write-Result "SKIPPED" "외부 주소 미지정: 프록시 내부 경로 차단 검사"
}

if ($failures -gt 0) { exit 1 }
exit 0
