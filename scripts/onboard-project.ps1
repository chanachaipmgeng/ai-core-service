[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectId,

    [string]$Name = '',

    [Parameter(Mandatory = $true)]
    [string[]]$Scopes,

    [int]$RateLimitPerMin = 300,
    [int]$TokenQuota = 1000000,

    [Parameter(Mandatory = $true)]
    [string]$EnvOutPath,

    [string]$MgmtUrl = 'http://127.0.0.1:8093',
    [string]$InDockerMgmtUrl = 'http://ai-core-mgmt:8093',
    [string]$KeyName = 'local-dev',
    [switch]$Rotate
)

$ErrorActionPreference = 'Stop'

# Normalize comma-separated or array Scopes
$NormalizedScopes = New-Object System.Collections.Generic.List[string]
foreach ($item in $Scopes) {
    foreach ($part in ($item -split ',')) {
        $trimmed = $part.Trim().ToLowerInvariant()
        if ($trimmed -and (-not $NormalizedScopes.Contains($trimmed))) {
            $NormalizedScopes.Add($trimmed)
        }
    }
}
if ($NormalizedScopes.Count -eq 0) {
    throw "At least one scope must be provided."
}
$ScopeArray = $NormalizedScopes.ToArray()

if (-not $Name) {
    $Name = $ProjectId
}

function Get-CoreAdminKey {
    $repoRoot = Split-Path -Parent $PSScriptRoot
    $envFile = Join-Path $repoRoot '.env'
    if (Test-Path $envFile) {
        foreach ($line in (Get-Content $envFile -Encoding UTF8)) {
            if ($line -match '^\s*CORE_API_KEYS\s*=\s*(.+?)\s*$') {
                $first = ($Matches[1] -split ',')[0].Trim().Trim('"').Trim("'")
                if ($first) { return $first }
            }
        }
    }
    return 'dev-key-change-me'
}

function Invoke-MgmtJson {
    param(
        [string]$Method,
        [string]$Path,
        [hashtable]$Headers,
        [object]$Body = $null
    )
    $uri = ($MgmtUrl.TrimEnd('/')) + $Path
    $params = @{
        Method      = $Method
        Uri         = $uri
        Headers     = $Headers
        TimeoutSec  = 10
        ErrorAction = 'Stop'
    }
    if ($null -ne $Body) {
        $params.ContentType = 'application/json'
        $params.Body = ($Body | ConvertTo-Json -Depth 5 -Compress)
    }
    try {
        $data = Invoke-RestMethod @params
        return @{ Status = 200; Data = $data }
    } catch {
        $resp = $_.Exception.Response
        if ($null -ne $resp) {
            $code = [int]$resp.StatusCode
            return @{ Status = $code; Error = $_.Exception.Message }
        }
        throw
    }
}

$adminKey = Get-CoreAdminKey
$adminHeaders = @{ 'X-API-Key' = $adminKey }

# 1. Ensure project exists in Postgres OpsStore (idempotent)
$createRes = Invoke-MgmtJson -Method 'POST' -Path '/v1/mgmt/projects' -Headers $adminHeaders -Body @{
    projectId       = $ProjectId
    name            = $Name
    rateLimitPerMin = $RateLimitPerMin
    tokenQuota      = $TokenQuota
}

if ($createRes.Status -eq 409) {
    $patchRes = Invoke-MgmtJson -Method 'PATCH' -Path "/v1/mgmt/projects/$ProjectId" -Headers $adminHeaders -Body @{
        name            = $Name
        rateLimitPerMin = $RateLimitPerMin
        tokenQuota      = $TokenQuota
    }
    if ($patchRes.Status -ge 400) {
        throw "Failed to patch existing project '$ProjectId' (HTTP $($patchRes.Status)): $($patchRes.Error)"
    }
} elseif ($createRes.Status -ge 400) {
    throw "Failed to create project '$ProjectId' (HTTP $($createRes.Status)): $($createRes.Error)"
}

# 2. Check existing .env.ai-core key validity + scope parity unless -Rotate is set
$existingKey = ''
if (Test-Path $EnvOutPath) {
    foreach ($line in (Get-Content $EnvOutPath -Encoding UTF8)) {
        if ($line -match '^\s*AI_CORE_API_KEY\s*=\s*(.+?)\s*$') {
            $existingKey = $Matches[1].Trim().Trim('"').Trim("'")
            break
        }
    }
}

$keysRes = Invoke-MgmtJson -Method 'GET' -Path "/v1/mgmt/projects/$ProjectId/keys" -Headers $adminHeaders
if ($keysRes.Status -ge 400) {
    throw "Failed to list keys for '$ProjectId' (HTTP $($keysRes.Status)): $($keysRes.Error)"
}
$activeKeys = @($keysRes.Data.items | Where-Object { $_.source -eq 'store' -and (-not $_.revokedAt) })

$reuseExisting = $false
$reusedPrefix = ''
if ((-not $Rotate) -and $existingKey) {
    # Verify existing key actually resolves against Mgmt BFF if gateway scope exists,
    # and verify matching active prefix + exact scopes in DB.
    $matchedRecord = $null
    foreach ($k in $activeKeys) {
        if ($k.prefix -and $existingKey.StartsWith([string]$k.prefix)) {
            $matchedRecord = $k
            break
        }
    }
    if ($null -ne $matchedRecord) {
        $dbScopes = (@($matchedRecord.scopes) | Sort-Object) -join ','
        $wantedScopes = ($ScopeArray | Sort-Object) -join ','
        if ($dbScopes -eq $wantedScopes) {
            if ($ScopeArray -contains 'gateway') {
                $probe = Invoke-MgmtJson -Method 'GET' -Path '/v1/core/gateway/health' -Headers @{ 'X-API-Key' = $existingKey }
                if ($probe.Status -eq 200) {
                    $reuseExisting = $true
                    $reusedPrefix = [string]$matchedRecord.prefix
                }
            } else {
                $reuseExisting = $true
                $reusedPrefix = [string]$matchedRecord.prefix
            }
        }
    }
}

if ($reuseExisting) {
    # Ensure AI_CORE_MGMT_URL is synced even when key is reused
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $outDir = Split-Path -Parent $EnvOutPath
    if ($outDir -and (-not (Test-Path $outDir))) {
        New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    }
    $content = @(
        "# Auto-generated by ai-core-service/scripts/onboard-project.ps1 (untracked)"
        "AI_CORE_MGMT_URL=$InDockerMgmtUrl"
        "AI_CORE_API_KEY=$existingKey"
    )
    [System.IO.File]::WriteAllLines($EnvOutPath, $content, $utf8NoBom)
    Write-Host ("[{0}] reused active key (prefix={1}, scopes={2}) -> {3}" -f $ProjectId, $reusedPrefix, ($ScopeArray -join ','), $EnvOutPath) -ForegroundColor Green
    return
}

# 3. Revoke stale local-dev keys on rotate or scope drift, then issue fresh scoped key
foreach ($k in $activeKeys) {
    if ($k.name -eq $KeyName -and $k.keyId) {
        $null = Invoke-MgmtJson -Method 'POST' -Path "/v1/mgmt/projects/$ProjectId/keys/$($k.keyId)/revoke" -Headers $adminHeaders
    }
}

$issueRes = Invoke-MgmtJson -Method 'POST' -Path "/v1/mgmt/projects/$ProjectId/keys" -Headers $adminHeaders -Body @{
    name   = $KeyName
    scopes = $ScopeArray
}
if ($issueRes.Status -ge 400 -or (-not $issueRes.Data.key)) {
    throw "Failed to issue key for '$ProjectId' (HTTP $($issueRes.Status)): $($issueRes.Error)"
}

$issuedKey = [string]$issueRes.Data.key
$issuedPrefix = [string]$issueRes.Data.prefix

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$outDir = Split-Path -Parent $EnvOutPath
if ($outDir -and (-not (Test-Path $outDir))) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
}
$envLines = @(
    "# Auto-generated by ai-core-service/scripts/onboard-project.ps1 (untracked)"
    "AI_CORE_MGMT_URL=$InDockerMgmtUrl"
    "AI_CORE_API_KEY=$issuedKey"
)
[System.IO.File]::WriteAllLines($EnvOutPath, $envLines, $utf8NoBom)

Write-Host ("[{0}] issued scoped key (prefix={1}, scopes={2}) -> {3}" -f $ProjectId, $issuedPrefix, ($ScopeArray -join ','), $EnvOutPath) -ForegroundColor Green
