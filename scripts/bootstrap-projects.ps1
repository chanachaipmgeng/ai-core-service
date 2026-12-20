[CmdletBinding()]
param(
    [string]$MgmtUrl = 'http://127.0.0.1:8093',
    [string]$InDockerMgmtUrl = 'http://ai-core-mgmt:8093',
    [switch]$Rotate
)

$ErrorActionPreference = 'Stop'

$WorkspaceRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$OnboardScript = Join-Path $PSScriptRoot 'onboard-project.ps1'

$Catalog = @(
    @{
        ProjectId = 'ai-portfolio'
        Name      = 'AI Portfolio'
        Scopes    = @('gateway', 'rag')
        EnvFile   = Join-Path $WorkspaceRoot 'AI_Portfolio\.env.ai-core'
    },
    @{
        ProjectId = 'mytask'
        Name      = 'myTask Man-day Scorecard'
        Scopes    = @('gateway', 'ocr')
        EnvFile   = Join-Path $WorkspaceRoot 'myTask\.env.ai-core'
    },
    @{
        ProjectId = 'sentinelvision'
        Name      = 'SentinelVision'
        Scopes    = @('gateway', 'face', 'vision', 'ocr')
        EnvFile   = Join-Path $WorkspaceRoot 'SentinelVision\.env.ai-core'
    },
    @{
        ProjectId = 'ai-vision'
        Name      = 'AI Vision (IVAP)'
        Scopes    = @('gateway', 'face', 'vision', 'registry', 'stream', 'guardrails')
        EnvFile   = Join-Path $WorkspaceRoot 'AI_VISION\.env.ai-core'
    },
    @{
        ProjectId = 'multi-agent'
        Name      = 'Enterprise Multi-Agent Workspace'
        Scopes    = @('gateway')
        EnvFile   = Join-Path $WorkspaceRoot 'multi-agent\.env.ai-core'
    }
)

Write-Host "Bootstrapping projects and scoped keys via $MgmtUrl ..." -ForegroundColor Cyan
foreach ($entry in $Catalog) {
    $params = @{
        ProjectId       = $entry.ProjectId
        Name            = $entry.Name
        Scopes          = $entry.Scopes
        EnvOutPath      = $entry.EnvFile
        MgmtUrl         = $MgmtUrl
        InDockerMgmtUrl = $InDockerMgmtUrl
    }
    if ($Rotate) {
        $params.Rotate = $true
    }
    & $OnboardScript @params
}

Write-Host "Bootstrap complete. Keys are stored hashed in Postgres and written to untracked .env.ai-core files." -ForegroundColor Green
