<#
.SYNOPSIS
    Start NEXUS Private SearXNG instance

.DESCRIPTION
    Starts a private SearXNG instance for use with NEXUS search tools.
    Avoids CAPTCHAs from public instances by using your own IP reputation.

    Every docker invocation is exit-code checked: a failed `docker compose up`
    used to be reported as "SearXNG started in background.", which left the
    operator with a search tool that silently returned nothing.
#>

param(
    [switch]$Detach,
    [switch]$Build,
    [switch]$Logs,
    [switch]$Stop,
    [switch]$Restart
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
$composeFile = Join-Path $scriptDir "docker-compose.yml"
$searchUrl = "http://localhost:8080/search?q=healthcheck&format=json"

if (-not (Test-Path $composeFile)) {
    Write-Error "docker-compose.yml not found at $composeFile"
    exit 1
}

function Test-Docker {
    <# True when the docker daemon is actually reachable. #>
    & docker version --format '{{.Server.Version}}' | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Invoke-Compose {
    <# Runs docker compose and throws when it fails. #>
    param(
        [Parameter(Mandatory = $true, Position = 0)]
        [string[]]$ComposeArgs
    )
    & docker compose -f $composeFile @ComposeArgs
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose $($ComposeArgs -join ' ') failed with exit code $LASTEXITCODE"
    }
}

function Wait-SearxngReady {
    <# Poll the json search endpoint until it answers 200. #>
    param([int]$TimeoutSeconds = 60)

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $searchUrl -UseBasicParsing -TimeoutSec 5
            if ($response.StatusCode -eq 200) {
                return $true
            }
        } catch {
            # not up yet
        }
        Start-Sleep -Seconds 2
    }
    return $false
}

if (-not (Test-Docker)) {
    Write-Error "Docker is not running or not installed. Please start Docker Desktop."
    exit 1
}

if ($Stop) {
    Write-Host "Stopping SearXNG..." -ForegroundColor Yellow
    try {
        Invoke-Compose @("down")
    } catch {
        Write-Error $_.Exception.Message
        exit 1
    }
    Write-Host "SearXNG stopped." -ForegroundColor Green
    exit 0
}

if ($Restart) {
    Write-Host "Restarting SearXNG..." -ForegroundColor Yellow
    try {
        Invoke-Compose @("restart")
    } catch {
        Write-Error $_.Exception.Message
        exit 1
    }
    if (-not (Wait-SearxngReady)) {
        Write-Error "SearXNG restarted but the search endpoint did not become ready. Check 'docker compose logs searxng'."
        exit 1
    }
    Write-Host "SearXNG is ready at http://localhost:8080" -ForegroundColor Green
    if ($Logs) {
        Invoke-Compose @("logs", "-f", "searxng")
    }
    exit 0
}

if ($Build) {
    Write-Host "Building SearXNG image..." -ForegroundColor Cyan
    try {
        Invoke-Compose @("build", "--pull")
    } catch {
        Write-Error $_.Exception.Message
        exit 1
    }
}

Write-Host "Starting NEXUS Private SearXNG..." -ForegroundColor Green
if ($Detach) {
    try {
        Invoke-Compose @("up", "-d")
    } catch {
        Write-Error $_.Exception.Message
        Write-Error "SearXNG was NOT started. Run 'docker compose -f $composeFile logs searxng' for details."
        exit 1
    }

    if (-not (Wait-SearxngReady)) {
        Write-Error "SearXNG started but the search endpoint did not become ready within 60s."
        Write-Error "Check 'docker compose -f $composeFile logs searxng' for details."
        exit 1
    }

    Write-Host "SearXNG started in background." -ForegroundColor Green
    Write-Host "Access at: http://localhost:8080" -ForegroundColor Cyan
    Write-Host "API endpoint: http://localhost:8080/search?q=test&format=json" -ForegroundColor Cyan
    Write-Host "Point NEXUS at it with: SEARXNG_URL=http://localhost:8080" -ForegroundColor Cyan
} else {
    try {
        Invoke-Compose @("up")
    } catch {
        Write-Error $_.Exception.Message
        exit 1
    }
}

if ($Logs -and $Detach) {
    Write-Host "Following logs (Ctrl+C to stop following)..." -ForegroundColor Yellow
    Invoke-Compose @("logs", "-f", "searxng")
}
