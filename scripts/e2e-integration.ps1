[CmdletBinding()]
param(
    [ValidateSet('core', 'text', 'vision', 'all')]
    [string]$Suite = 'core',

    [string]$MgmtUrl = 'http://127.0.0.1:8093',
    [string]$GatewayDirectUrl = 'http://127.0.0.1:8088',
    [string]$ConsoleUrl = 'http://127.0.0.1:8092'
)

$ErrorActionPreference = 'Stop'

$WorkspaceRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$CoreRepo = Join-Path $WorkspaceRoot 'ai-core-service'
$NetworkName = 'ai-core-net'

$Results = New-Object System.Collections.Generic.List[object]

function Add-Check {
    param([string]$Name, [string]$Status, [string]$Detail)
    $color = 'Gray'
    if ($Status -eq 'PASS') { $color = 'Green' }
    elseif ($Status -eq 'FAIL') { $color = 'Red' }
    elseif ($Status -eq 'SKIP') { $color = 'Yellow' }
    Write-Host ("[{0}] {1} - {2}" -f $Status, $Name, $Detail) -ForegroundColor $color
    $Results.Add([PSCustomObject]@{ Check = $Name; Status = $Status; Detail = $Detail })
}

function Read-EnvValue {
    param([string]$Path, [string]$Key)
    if (-not (Test-Path $Path)) { return '' }
    foreach ($line in (Get-Content $Path -Encoding UTF8)) {
        if ($line -match ("^\s*{0}\s*=\s*(.+?)\s*$" -f [regex]::Escape($Key))) {
            return ($Matches[1] -split ',')[0].Trim().Trim('"').Trim("'")
        }
    }
    return ''
}

function Invoke-HttpRaw {
    param(
        [string]$Method,
        [string]$Uri,
        [hashtable]$Headers = @{},
        [object]$Body = $null
    )
    $params = @{
        Method      = $Method
        Uri         = $Uri
        Headers     = $Headers
        TimeoutSec  = 30
        ErrorAction = 'Stop'
    }
    if ($null -ne $Body) {
        $params.ContentType = 'application/json'
        $params.Body = ($Body | ConvertTo-Json -Depth 6 -Compress)
    }
    try {
        $resp = Invoke-WebRequest @params -UseBasicParsing
        $parsed = $null
        if ($resp.Content) {
            try { $parsed = $resp.Content | ConvertFrom-Json } catch { $parsed = $resp.Content }
        }
        return @{ Status = [int]$resp.StatusCode; Body = $parsed; Raw = $resp.Content }
    } catch {
        $exResp = $_.Exception.Response
        if ($null -ne $exResp) {
            $code = [int]$exResp.StatusCode
            $rawBody = ''
            try {
                $stream = $exResp.GetResponseStream()
                if ($stream) {
                    $reader = New-Object System.IO.StreamReader($stream)
                    $rawBody = $reader.ReadToEnd()
                    $reader.Close()
                }
            } catch { }
            return @{ Status = $code; Body = $rawBody; Raw = $rawBody }
        }
        return @{ Status = 0; Body = $_.Exception.Message; Raw = $_.Exception.Message }
    }
}

function New-TestPngBase64 {
    try {
        Add-Type -AssemblyName System.Drawing -ErrorAction Stop
        $bmp = New-Object System.Drawing.Bitmap 64, 64
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.Clear([System.Drawing.Color]::FromArgb(40, 120, 200))
        $g.FillRectangle([System.Drawing.Brushes]::White, 16, 16, 32, 32)
        $g.Dispose()
        $ms = New-Object System.IO.MemoryStream
        $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        $bmp.Dispose()
        $b64 = [Convert]::ToBase64String($ms.ToArray())
        $ms.Dispose()
        return $b64
    } catch {
        # Fallback 1x1 PNG
        return 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
    }
}

$adminKey = Read-EnvValue -Path (Join-Path $CoreRepo '.env') -Key 'CORE_API_KEYS'
if (-not $adminKey) { $adminKey = 'dev-key-change-me' }
$adminHeaders = @{ 'X-API-Key' = $adminKey }

$projectFiles = @{
    'ai-portfolio'   = Join-Path $WorkspaceRoot 'AI_Portfolio\.env.ai-core'
    'mytask'         = Join-Path $WorkspaceRoot 'myTask\.env.ai-core'
    'sentinelvision' = Join-Path $WorkspaceRoot 'SentinelVision\.env.ai-core'
    'ai-vision'      = Join-Path $WorkspaceRoot 'AI_VISION\.env.ai-core'
    'multi-agent'    = Join-Path $WorkspaceRoot 'multi-agent\.env.ai-core'
}
$keys = @{}
foreach ($p in $projectFiles.Keys) {
    $keys[$p] = Read-EnvValue -Path $projectFiles[$p] -Key 'AI_CORE_API_KEY'
}

Write-Host "=== AI Core Cross-Repo E2E Integration Suite (Suite=$Suite) ===" -ForegroundColor Cyan

# 1. Core readiness & Ops Console & Redis Job Worker
$consoleRes = Invoke-HttpRaw -Method 'GET' -Uri "$ConsoleUrl/"
if ($consoleRes.Status -eq 200) { Add-Check 'Core.Console' 'PASS' 'HTTP 200' }
else { Add-Check 'Core.Console' 'FAIL' "HTTP $($consoleRes.Status)" }

$statusRes = Invoke-HttpRaw -Method 'GET' -Uri "$MgmtUrl/v1/mgmt/status" -Headers $adminHeaders
$geminiLive = $false
if ($statusRes.Status -eq 200 -and $statusRes.Body.ok -eq $true) {
    $procs = @($statusRes.Body.processes | ForEach-Object { "$($_.id)=$($_.ok)" }) -join ', '
    $gwProc = $statusRes.Body.processes | Where-Object { $_.id -eq 'gateway' } | Select-Object -First 1
    if ($gwProc -and $gwProc.ready -and $gwProc.ready.providers -and $gwProc.ready.providers.gemini -eq $true) {
        $geminiLive = $true
    }
    Add-Check 'Core.MgmtStatus' 'PASS' $procs
} else {
    Add-Check 'Core.MgmtStatus' 'FAIL' "HTTP $($statusRes.Status)"
}

$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$workerStatus = & docker inspect -f "{{.State.Health.Status}}" ai-core-job-worker-1 2>$null
$ErrorActionPreference = $prevEap
if ($LASTEXITCODE -eq 0 -and ($workerStatus -eq 'healthy' -or $workerStatus -eq 'starting')) {
    Add-Check 'Core.RedisJobWorker' 'PASS' "ai-core-job-worker-1 state=$workerStatus"
} else {
    Add-Check 'Core.RedisJobWorker' 'FAIL' "ai-core-job-worker-1 state=$workerStatus"
}

# Verify keys bootstrapped
$missingKeys = @($keys.Keys | Where-Object { -not $keys[$_] })
if ($missingKeys.Count -gt 0) {
    Add-Check 'Auth.BootstrappedKeys' 'FAIL' ("Missing .env.ai-core keys for: {0}. Run .\scripts\bootstrap-projects.ps1" -f ($missingKeys -join ','))
} else {
    Add-Check 'Auth.BootstrappedKeys' 'PASS' 'All 4 .env.ai-core keys present'
}

# 2. Security: Proxy Key Isolation (direct upstream must reject client and admin keys with 401)
if ($keys['ai-portfolio']) {
    $bypassClient = Invoke-HttpRaw -Method 'POST' -Uri "$GatewayDirectUrl/v1/embeddings" -Headers @{ 'X-API-Key' = $keys['ai-portfolio'] } -Body @{ texts = @('bypass check') }
    if ($bypassClient.Status -eq 401) { Add-Check 'Security.BypassProductKey' 'PASS' 'Direct upstream rejected product key with 401' }
    else { Add-Check 'Security.BypassProductKey' 'FAIL' "Expected 401, got $($bypassClient.Status)" }
}
$bypassAdmin = Invoke-HttpRaw -Method 'POST' -Uri "$GatewayDirectUrl/v1/embeddings" -Headers $adminHeaders -Body @{ texts = @('bypass admin check') }
if ($bypassAdmin.Status -eq 401) { Add-Check 'Security.BypassAdminKey' 'PASS' 'Direct upstream rejected admin key with 401 (PROXY_API_KEY isolation)' }
else { Add-Check 'Security.BypassAdminKey' 'FAIL' "Expected 401, got $($bypassAdmin.Status)" }

# 3. Scope Enforcement (403 on disallowed services)
if ($keys['ai-portfolio']) {
    $scopeFail1 = Invoke-HttpRaw -Method 'GET' -Uri "$MgmtUrl/v1/core/face/health" -Headers @{ 'X-API-Key' = $keys['ai-portfolio'] }
    if ($scopeFail1.Status -eq 403) { Add-Check 'Scope.PortfolioDenyFace' 'PASS' 'ai-portfolio denied face scope with 403' }
    else { Add-Check 'Scope.PortfolioDenyFace' 'FAIL' "Expected 403, got $($scopeFail1.Status)" }
}
if ($keys['sentinelvision']) {
    $scopeFail2 = Invoke-HttpRaw -Method 'GET' -Uri "$MgmtUrl/v1/core/registry/v1/models" -Headers @{ 'X-API-Key' = $keys['sentinelvision'] }
    if ($scopeFail2.Status -eq 403) { Add-Check 'Scope.SentinelDenyRegistry' 'PASS' 'sentinelvision denied registry scope with 403' }
    else { Add-Check 'Scope.SentinelDenyRegistry' 'FAIL' "Expected 403, got $($scopeFail2.Status)" }
}

# 4. Functional Core Checks
# 4a. AI_Portfolio: Gateway embeddings + RAG pgvector ingest & query
if ($keys['ai-portfolio']) {
    $pHeaders = @{ 'X-API-Key' = $keys['ai-portfolio'] }
    $embRes = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/gateway/v1/embeddings" -Headers $pHeaders -Body @{ texts = @('ai-core pgvector test') }
    if ($embRes.Status -eq 200 -and $embRes.Body.dims -gt 0) {
        Add-Check 'Func.Portfolio.Embeddings' 'PASS' ("provider={0} dims={1}" -f $embRes.Body.provider, $embRes.Body.dims)
    } else {
        Add-Check 'Func.Portfolio.Embeddings' 'FAIL' "HTTP $($embRes.Status)"
    }

    $docRes = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/rag/documents" -Headers $pHeaders -Body @{
        title = 'E2E Architecture Note'
        text  = 'Shared ai-core-service provides pgvector RAG, Redis job queue, and InsightFace/YOLO routing.'
    }
    if ($docRes.Status -eq 200 -and $docRes.Body.document_id) {
        $docId = [string]$docRes.Body.document_id
        $qryRes = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/rag/query" -Headers $pHeaders -Body @{
            query = 'pgvector Redis job queue'
            top_k = 3
        }
        if ($qryRes.Status -eq 200 -and @($qryRes.Body.matches).Count -ge 1) {
            Add-Check 'Func.Portfolio.RagPgvector' 'PASS' ("index={0} matches={1}" -f $qryRes.Body.index, @($qryRes.Body.matches).Count)
        } else {
            Add-Check 'Func.Portfolio.RagPgvector' 'FAIL' "Query HTTP $($qryRes.Status)"
        }
        $null = Invoke-HttpRaw -Method 'DELETE' -Uri "$MgmtUrl/v1/core/rag/documents/$docId" -Headers $pHeaders
    } else {
        Add-Check 'Func.Portfolio.RagPgvector' 'FAIL' "Create doc HTTP $($docRes.Status)"
    }
}

# 4b. myTask: OCR + Async Redis Job processed by job-worker
if ($keys['mytask']) {
    $tHeaders = @{ 'X-API-Key' = $keys['mytask'] }
    $ocrRes = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/ocr" -Headers $tHeaders -Body @{
        text     = 'Sprint 42 Man-day Scorecard E2E Check'
        filename = 'e2e.txt'
    }
    $ocrText = if ($ocrRes.Body -and $ocrRes.Body.pages -and @($ocrRes.Body.pages).Count -gt 0) { [string]$ocrRes.Body.pages[0].text } else { '' }
    if ($ocrRes.Status -eq 200 -and ($ocrText -match 'Scorecard')) {
        Add-Check 'Func.MyTask.Ocr' 'PASS' ("engine={0}" -f $ocrRes.Body.engine)
    } else {
        Add-Check 'Func.MyTask.Ocr' 'FAIL' "HTTP $($ocrRes.Status)"
    }

    $jobRes = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/jobs" -Headers $tHeaders -Body @{
        type    = 'ocr'
        payload = @{ text = 'Async Redis Worker Job E2E'; filename = 'async.txt' }
    }
    if ($jobRes.Status -eq 202 -and $jobRes.Body.job_id) {
        $jobId = [string]$jobRes.Body.job_id
        $finalState = ''
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Milliseconds 500
            $poll = Invoke-HttpRaw -Method 'GET' -Uri "$MgmtUrl/v1/core/jobs/$jobId" -Headers $tHeaders
            if ($poll.Status -eq 200) {
                $finalState = [string]$poll.Body.status
                if ($finalState -in @('succeeded', 'failed')) { break }
            }
        }
        if ($finalState -eq 'succeeded') {
            Add-Check 'Func.RedisAsyncJob' 'PASS' "job_id=$jobId status=succeeded"
        } else {
            Add-Check 'Func.RedisAsyncJob' 'FAIL' "job_id=$jobId status=$finalState"
        }
    } else {
        Add-Check 'Func.RedisAsyncJob' 'FAIL' "Enqueue HTTP $($jobRes.Status)"
    }
}

# 4c. SentinelVision: Face + Vision detect
$pngB64 = New-TestPngBase64
if ($keys['sentinelvision']) {
    $sHeaders = @{ 'X-API-Key' = $keys['sentinelvision'] }
    $faceRes = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/face/v1/vision/face/detect" -Headers $sHeaders -Body @{ imageBase64 = $pngB64 }
    if ($faceRes.Status -eq 200 -and $faceRes.Body.width -gt 0) {
        Add-Check 'Func.Sentinel.FaceDetect' 'PASS' ("{0}x{1}" -f $faceRes.Body.width, $faceRes.Body.height)
    } else {
        Add-Check 'Func.Sentinel.FaceDetect' 'FAIL' "HTTP $($faceRes.Status)"
    }

    $visRes = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/vision/v1/vision/detect" -Headers $sHeaders -Body @{ imageBase64 = $pngB64 }
    if ($visRes.Status -eq 200 -and $null -ne $visRes.Body.detections) {
        Add-Check 'Func.Sentinel.VisionDetect' 'PASS' ("modelId={0}" -f $visRes.Body.modelId)
    } else {
        Add-Check 'Func.Sentinel.VisionDetect' 'FAIL' "HTTP $($visRes.Status)"
    }
}

# 4d. AI_VISION: Ready-Model Lifecycle (register v1 & v2 -> deploy v1 -> deploy v2 -> rollback to v1)
if ($keys['ai-vision']) {
    $vHeaders = @{ 'X-API-Key' = $keys['ai-vision'] }
    $modelKey = 'e2e-ppe-' + ([guid]::NewGuid().ToString('N').Substring(0, 8))
    $artifactB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes('mock-weights-payload'))

    $reg1 = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/registry/v1/models/register" -Headers $vHeaders -Body @{
        modelKey       = $modelKey
        version        = 'v1'
        framework      = 'ultralytics'
        task           = 'detect'
        classList      = @('helmet', 'vest')
        artifactBase64 = $artifactB64
    }
    $reg2 = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/registry/v1/models/register" -Headers $vHeaders -Body @{
        modelKey       = $modelKey
        version        = 'v2'
        framework      = 'ultralytics'
        task           = 'detect'
        classList      = @('helmet', 'vest', 'gloves')
        artifactBase64 = $artifactB64
    }
    $dep1 = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/registry/v1/models/$modelKey/deploy" -Headers $vHeaders -Body @{ version = 'v1'; activate = $true }
    $dep2 = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/registry/v1/models/$modelKey/deploy" -Headers $vHeaders -Body @{ version = 'v2'; activate = $true }
    $rb   = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/registry/v1/models/$modelKey/rollback" -Headers $vHeaders -Body @{}

    if ($reg1.Status -eq 201 -and $reg2.Status -eq 201 -and $dep1.Status -eq 200 -and $dep2.Status -eq 200 -and $rb.Status -eq 200 -and $rb.Body.version -eq 'v1') {
        Add-Check 'Func.AiVision.RegistryRollback' 'PASS' "$modelKey v1->v2->rollback(v1) reloadNotified=$($rb.Body.reloadNotified)"
    } else {
        Add-Check 'Func.AiVision.RegistryRollback' 'FAIL' "reg1=$($reg1.Status) reg2=$($reg2.Status) dep1=$($dep1.Status) dep2=$($dep2.Status) rb=$($rb.Status)"
    }
}

# 4e. Live Gemini LLM check (SKIP cleanly if GOOGLE_API_KEY is not configured)
if ($geminiLive -and $keys['mytask']) {
    $llmRes = Invoke-HttpRaw -Method 'POST' -Uri "$MgmtUrl/v1/core/gateway/v1/llm/generate" -Headers @{ 'X-API-Key' = $keys['mytask'] } -Body @{
        messages = @(@{ role = 'user'; content = 'Reply with exactly: OK' })
        mode     = 'light'
    }
    if ($llmRes.Status -eq 200 -and $llmRes.Body.text) {
        Add-Check 'Func.Gateway.GeminiLive' 'PASS' ("model={0}" -f $llmRes.Body.model)
    } else {
        Add-Check 'Func.Gateway.GeminiLive' 'FAIL' "HTTP $($llmRes.Status)"
    }
} else {
    Add-Check 'Func.Gateway.GeminiLive' 'SKIP' 'GOOGLE_API_KEY not set in ai-core-service/.env'
}

# 5. Live Container-to-Container checks on ai-core-net
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$netContainers = & docker network inspect $NetworkName --format "{{range .Containers}}{{.Name}}{{println}}{{end}}" 2>$null
$ErrorActionPreference = $prevEap
$consumerCount = 0
foreach ($c in $netContainers) {
    if (-not $c -or ($c -like 'ai-core-*')) { continue }
    $consumerCount++
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & docker exec $c sh -lc "command -v node >/dev/null 2>&1" 2>$null
    $hasNode = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $prevEap
    if ($hasNode) {
        $out = & docker exec $c node -e "fetch('http://ai-core-mgmt:8093/v1/core/gateway/health',{headers:{'X-API-Key':process.env.AI_CORE_API_KEY||''}}).then(async r=>{if(!r.ok)process.exit(1);console.log(r.status, await r.text())}).catch(e=>{console.error(e);process.exit(1)})"
    } else {
        $out = & docker exec $c python -c "import os, urllib.request; req=urllib.request.Request('http://ai-core-mgmt:8093/v1/core/gateway/health', headers={'X-API-Key': os.environ.get('AI_CORE_API_KEY','')}); r=urllib.request.urlopen(req, timeout=5); print(r.status, r.read().decode())"
    }
    if ($LASTEXITCODE -eq 0) {
        Add-Check "Container.$c" 'PASS' ($out -join ' ')
    } else {
        Add-Check "Container.$c" 'FAIL' "Failed calling http://ai-core-mgmt:8093/v1/core/gateway/health"
    }
}
if ($consumerCount -eq 0) {
    Add-Check 'Container.Consumers' 'SKIP' 'No product containers currently running on ai-core-net'
}

# 6. Usage & Audit verification
$usageRes = Invoke-HttpRaw -Method 'GET' -Uri "$MgmtUrl/v1/mgmt/usage" -Headers $adminHeaders
$auditRes = Invoke-HttpRaw -Method 'GET' -Uri "$MgmtUrl/v1/mgmt/audit?limit=50" -Headers $adminHeaders
if ($usageRes.Status -eq 200 -and $auditRes.Status -eq 200) {
    $seenProjects = @($usageRes.Body.items | ForEach-Object { $_.projectId })
    $expected = @('ai-portfolio', 'mytask', 'sentinelvision', 'ai-vision', 'multi-agent')
    $missing = @($expected | Where-Object { $seenProjects -notcontains $_ })
    if ($missing.Count -eq 0) {
        Add-Check 'Governance.UsageAndAudit' 'PASS' ("usage tracked for all 4 projects; audit_items={0}" -f @($auditRes.Body.items).Count)
    } else {
        Add-Check 'Governance.UsageAndAudit' 'FAIL' ("Missing usage rows for: {0}" -f ($missing -join ','))
    }
} else {
    Add-Check 'Governance.UsageAndAudit' 'FAIL' "usage=$($usageRes.Status) audit=$($auditRes.Status)"
}

Write-Host ""
Write-Host "=== Summary ===" -ForegroundColor Cyan
$Results | Format-Table -AutoSize

$failed = @($Results | Where-Object { $_.Status -eq 'FAIL' })
if ($failed.Count -gt 0) {
    throw "$($failed.Count) E2E check(s) failed."
}
Write-Host "E2E Integration Suite passed with 0 failures." -ForegroundColor Green
