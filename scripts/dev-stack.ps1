[CmdletBinding()]
param(
    [ValidateSet('up', 'down', 'status', 'verify', 'config')]
    [string]$Action = 'status',

    [string[]]$Targets = @('core'),

    [ValidateSet('', 'core', 'text', 'vision', 'all')]
    [string]$Suite = '',

    [switch]$Gpu,
    [switch]$Obs,
    [switch]$CpuProducts,
    [switch]$LocalGpuProducts,
    [switch]$Build,
    [switch]$NoBuild
)

$ErrorActionPreference = 'Stop'

$WorkspaceRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$CoreRepo = Join-Path $WorkspaceRoot 'ai-core-service'
$NetworkName = 'ai-core-net'

if ($Suite) {
    switch ($Suite) {
        'core'   { $Targets = @('core') }
        'text'   { $Targets = @('core', 'portfolio', 'mytask') }
        'vision' { $Targets = @('core', 'sentinel', 'vision') }
        'all'    { $Targets = @('all') }
    }
}

# Normalize comma-separated or array Targets
$NormalizedTargets = New-Object System.Collections.Generic.List[string]
foreach ($item in $Targets) {
    foreach ($part in ($item -split ',')) {
        $trimmed = $part.Trim().ToLowerInvariant()
        if ($trimmed) {
            if ($trimmed -eq 'all') {
                foreach ($t in @('core', 'portfolio', 'mytask', 'sentinel', 'vision')) {
                    if (-not $NormalizedTargets.Contains($t)) {
                        $NormalizedTargets.Add($t)
                    }
                }
            } else {
                if (-not $NormalizedTargets.Contains($trimmed)) {
                    $NormalizedTargets.Add($trimmed)
                }
            }
        }
    }
}

$ValidTargets = @('core', 'portfolio', 'mytask', 'sentinel', 'vision')
foreach ($t in $NormalizedTargets) {
    if ($ValidTargets -notcontains $t) {
        throw "Unknown target '$t'. Valid values: core, portfolio, mytask, sentinel, vision, all"
    }
}

# Ensure core comes first when included
$OrderedTargets = New-Object System.Collections.Generic.List[string]
if ($NormalizedTargets.Contains('core')) {
    $OrderedTargets.Add('core')
}
foreach ($t in $NormalizedTargets) {
    if ($t -ne 'core') {
        $OrderedTargets.Add($t)
    }
}

function Get-CoreAdminKey {
    $envFile = Join-Path $CoreRepo '.env'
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

function Get-StackSpec {
    param([string]$Target)

    switch ($Target) {
        'core' {
            $files = @(
                'deploy/docker-compose.yml',
                'deploy/docker-compose.face.yml'
            )
            if ($Gpu) { $files += 'deploy/docker-compose.face.gpu.yml' }
            $files += 'deploy/docker-compose.vision.yml'
            if ($Gpu) { $files += 'deploy/docker-compose.vision.gpu.yml' }
            $files += 'deploy/docker-compose.registry.yml'
            if ($Gpu) {
                $files += 'deploy/docker-compose.registry.gpu.yml'
                $files += 'deploy/docker-compose.registry.minio.yml'
            }
            $files += @(
                'deploy/docker-compose.mgmt.yml',
                'deploy/docker-compose.console.yml',
                'deploy/docker-compose.shared-net.yml'
            )
            if ($Obs) {
                $files += 'deploy/docker-compose.obs.yml'
            }
            return @{
                Name        = 'core'
                ProjectName = 'ai-core'
                Repo        = $CoreRepo
                Files       = $files
            }
        }
        'portfolio' {
            return @{
                Name        = 'portfolio'
                ProjectName = 'ai-portfolio'
                Repo        = Join-Path $WorkspaceRoot 'AI_Portfolio'
                Files       = @('docker-compose.yml', 'docker-compose.ai-core.yml')
            }
        }
        'mytask' {
            return @{
                Name        = 'mytask'
                ProjectName = 'mytask'
                Repo        = Join-Path $WorkspaceRoot 'myTask'
                Files       = @('docker-compose.yml', 'docker-compose.ai-core.yml')
            }
        }
        'sentinel' {
            $files = @('docker-compose.yml', 'docker-compose.ai-core.yml')
            if (($Gpu -or $CpuProducts) -and (-not $LocalGpuProducts)) {
                $files += 'docker-compose.cpu.yml'
            }
            return @{
                Name        = 'sentinel'
                ProjectName = 'sentinelvision'
                Repo        = Join-Path $WorkspaceRoot 'SentinelVision'
                Files       = $files
            }
        }
        'vision' {
            $files = @('docker-compose.yml', 'docker-compose.ai-core.yml')
            if (($Gpu -or $CpuProducts) -and (-not $LocalGpuProducts)) {
                $files += 'docker-compose.worker-cpu.yml'
            }
            return @{
                Name        = 'vision'
                ProjectName = 'ai-vision'
                Repo        = Join-Path $WorkspaceRoot 'AI_VISION'
                Files       = $files
            }
        }
    }
}

function Invoke-Compose {
    param(
        [hashtable]$Spec,
        [string[]]$ComposeArgs
    )

    $cmdArgs = @('compose')
    $baseEnv = Join-Path $Spec.Repo '.env'
    $aiCoreEnv = Join-Path $Spec.Repo '.env.ai-core'
    if ($Spec.Name -eq 'core') {
        if (Test-Path $baseEnv) {
            $cmdArgs += @('--env-file', $baseEnv)
        }
        $cmdArgs += @('-p', $Spec.ProjectName)
    } else {
        if (Test-Path $baseEnv) {
            $cmdArgs += @('--env-file', $baseEnv)
        }
        if (Test-Path $aiCoreEnv) {
            $cmdArgs += @('--env-file', $aiCoreEnv)
        }
    }
    foreach ($f in $Spec.Files) {
        $cmdArgs += @('-f', (Join-Path $Spec.Repo $f))
    }
    $cmdArgs += $ComposeArgs

    Write-Host ("[{0}] docker {1}" -f $Spec.Name, ($cmdArgs -join ' ')) -ForegroundColor Cyan
    Push-Location $Spec.Repo
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & docker @cmdArgs
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
        Pop-Location
    }
    if ($code -ne 0) {
        throw "docker compose failed for target '$($Spec.Name)' with exit code $code"
    }
}

function Ensure-SharedNetwork {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $existing = & docker network ls --filter "name=^${NetworkName}$" --format "{{.Name}}"
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if (-not ($existing -contains $NetworkName)) {
        Write-Host "Creating external Docker network '$NetworkName'..." -ForegroundColor Yellow
        & docker network create $NetworkName | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create Docker network '$NetworkName'"
        }
    }
}

function Resolve-Port8088Collision {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $adminerPorts = & docker ps --filter "name=^/manday-adminer$" --format "{{.Ports}}"
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if ($adminerPorts -and ($adminerPorts -match '8088->')) {
        Write-Warning "manday-adminer is currently bound to host port 8088 (conflicts with ai-core gateway:8088). Stopping manday-adminer..."
        & docker rm -f manday-adminer | Out-Null
    }
}

function Wait-CoreHealth {
    Write-Host "Waiting for ai-core mgmt BFF at http://127.0.0.1:8093/health ..." -ForegroundColor Yellow
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:8093/health' -TimeoutSec 3
            if ($resp.status -eq 'ok') {
                Write-Host "ai-core mgmt BFF is healthy." -ForegroundColor Green
                return
            }
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    throw "Timed out waiting for http://127.0.0.1:8093/health"
}

switch ($Action) {
    'config' {
        Ensure-SharedNetwork
        foreach ($t in $OrderedTargets) {
            $spec = Get-StackSpec -Target $t
            Invoke-Compose -Spec $spec -ComposeArgs @('config', '-q')
        }
        Write-Host "All selected compose configs are valid." -ForegroundColor Green
    }

    'up' {
        Ensure-SharedNetwork
        if ($OrderedTargets.Contains('core')) {
            Resolve-Port8088Collision
        }
        foreach ($t in $OrderedTargets) {
            $spec = Get-StackSpec -Target $t
            $upArgs = @('up', '-d')
            if ($Build -and (-not $NoBuild)) {
                $upArgs += '--build'
            } elseif ($NoBuild) {
                $upArgs += '--no-build'
            }
            Invoke-Compose -Spec $spec -ComposeArgs $upArgs
            if ($t -eq 'core') {
                Wait-CoreHealth
            }
        }
        Write-Host ""
        Write-Host "=== Shared AI Core Endpoints ===" -ForegroundColor Green
        Write-Host "Ops Console : http://127.0.0.1:8092"
        Write-Host "Mgmt BFF    : http://127.0.0.1:8093  (in-docker: http://ai-core-mgmt:8093)"
        if ($Obs) {
            Write-Host "Prometheus  : http://127.0.0.1:9095"
            Write-Host "Jaeger UI   : http://127.0.0.1:16687"
        }
        Write-Host "Next        : .\scripts\bootstrap-projects.ps1  then  .\scripts\e2e-integration.ps1"
    }

    'down' {
        $rev = @($OrderedTargets.ToArray())
        [array]::Reverse($rev)
        foreach ($t in $rev) {
            $spec = Get-StackSpec -Target $t
            Invoke-Compose -Spec $spec -ComposeArgs @('down')
        }
    }

    'status' {
        Write-Host "=== Running containers ===" -ForegroundColor Cyan
        & docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
        Write-Host ""
        Write-Host "=== Containers on '$NetworkName' ===" -ForegroundColor Cyan
        & docker network inspect $NetworkName --format "{{range .Containers}}{{.Name}} ({{.IPv4Address}}){{println}}{{end}}" 2>$null
    }

    'verify' {
        $adminKey = Get-CoreAdminKey
        $adminHeaders = @{ 'X-API-Key' = $adminKey }

        Write-Host "1) Checking Ops Console (:8092)..." -ForegroundColor Cyan
        $consoleResp = Invoke-WebRequest -Uri 'http://127.0.0.1:8092/' -UseBasicParsing -TimeoutSec 5
        Write-Host ("   Console HTTP {0}" -f $consoleResp.StatusCode) -ForegroundColor Green

        Write-Host "2) Checking Mgmt Status (:8093/v1/mgmt/status)..." -ForegroundColor Cyan
        $status = Invoke-RestMethod -Uri 'http://127.0.0.1:8093/v1/mgmt/status' -Headers $adminHeaders -TimeoutSec 10
        $status | ConvertTo-Json -Depth 4

        Write-Host "3) Checking Registered Projects (:8093/v1/mgmt/projects)..." -ForegroundColor Cyan
        $projects = Invoke-RestMethod -Uri 'http://127.0.0.1:8093/v1/mgmt/projects' -Headers $adminHeaders -TimeoutSec 10
        $projects.items | Format-Table projectId, rateLimitPerMin, tokenQuota, source -AutoSize

        Write-Host "4) Probing container -> http://ai-core-mgmt:8093/v1/core/gateway/health ..." -ForegroundColor Cyan
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $netContainers = & docker network inspect $NetworkName --format "{{range .Containers}}{{.Name}}{{println}}{{end}}"
        } finally {
            $ErrorActionPreference = $prevEap
        }
        foreach ($c in $netContainers) {
            if (-not $c -or ($c -like 'ai-core-*')) { continue }
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            & docker exec $c sh -lc "command -v node >/dev/null 2>&1" 2>$null
            $hasNode = ($LASTEXITCODE -eq 0)
            $ErrorActionPreference = $prevEap
            if ($hasNode) {
                $out = & docker exec $c node -e "fetch('http://ai-core-mgmt:8093/v1/core/gateway/health',{headers:{'X-API-Key':process.env.AI_CORE_API_KEY||''}}).then(async r=>console.log(r.status, await r.text())).catch(e=>{console.error(e);process.exit(1)})"
            } else {
                $out = & docker exec $c python -c "import os, urllib.request; req=urllib.request.Request('http://ai-core-mgmt:8093/v1/core/gateway/health', headers={'X-API-Key': os.environ.get('AI_CORE_API_KEY','')}); r=urllib.request.urlopen(req, timeout=5); print(r.status, r.read().decode())"
            }
            if ($LASTEXITCODE -ne 0) {
                throw "Probe from container '$c' failed."
            }
            Write-Host ("   [{0}] -> {1}" -f $c, $out) -ForegroundColor Green
        }

        Write-Host "5) Checking Mgmt Usage (:8093/v1/mgmt/usage)..." -ForegroundColor Cyan
        $usage = Invoke-RestMethod -Uri 'http://127.0.0.1:8093/v1/mgmt/usage' -Headers $adminHeaders -TimeoutSec 10
        $usage.items | Format-Table -AutoSize
    }
}
