<#
.SYNOPSIS
    Register the NEXUS MCP server with Claude Desktop.

.DESCRIPTION
    Claude Desktop talks to local MCP servers over stdio, configured in
    %APPDATA%\Claude\claude_desktop_config.json under "mcpServers".

    This script writes (or updates) the "nexus" entry in that file without
    touching any other server the user already configured, and points it at
    this checkout's scripts\nexus_mcp.py using an absolute Python path -
    Claude Desktop does not inherit a login shell's PATH reliably.

    The NEXUS backend itself must be running for the brain tools
    (nexus_chat, nexus_web_search, nexus_memory_search) to answer. The
    coordination tools work without it.

.PARAMETER ServerName
    Key to use under "mcpServers". Defaults to "nexus".

.PARAMETER ApiUrl
    Base URL of the running NEXUS backend. Defaults to http://127.0.0.1:8000.

.PARAMETER ApiKey
    API key for the backend. Must match one of the keys in NEXUS_API_KEYS
    (.env). Defaults to the local development key.

.PARAMETER Verify
    Run an MCP handshake against the server after writing the config.

.PARAMETER Print
    Print the resulting config instead of writing it.

.EXAMPLE
    .\scripts\install_claude_desktop_mcp.ps1 -Verify
#>
[CmdletBinding()]
param(
    [string]$ServerName = "nexus",
    [string]$ApiUrl = "http://127.0.0.1:8000",
    [string]$ApiKey = "sk-local-dev",
    [switch]$Verify,
    [switch]$Print
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$serverScript = Join-Path $PSScriptRoot "nexus_mcp.py"

if (-not (Test-Path $serverScript)) {
    throw "MCP server script not found: $serverScript"
}

# Absolute python path - Claude Desktop spawns the server without a shell.
$python = $null
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCmd) {
    $python = $pythonCmd.Source
} else {
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $python = $pyCmd.Source
    }
}
if (-not $python) {
    throw "python was not found on PATH. Install Python 3.11+ or pass the path explicitly."
}

$configDir = Join-Path $env:APPDATA "Claude"
$configPath = Join-Path $configDir "claude_desktop_config.json"

$config = [pscustomobject]@{}
if (Test-Path $configPath) {
    $raw = Get-Content $configPath -Raw
    if (-not [string]::IsNullOrWhiteSpace($raw)) {
        try {
            $config = $raw | ConvertFrom-Json
        } catch {
            throw "Claude Desktop config is not valid JSON: $($_.Exception.Message)`nFix $configPath by hand and re-run."
        }
    }
}

if (-not ($config.PSObject.Properties.Name -contains "mcpServers")) {
    $config | Add-Member -NotePropertyName "mcpServers" -NotePropertyValue ([pscustomobject]@{}) -Force
}

$servers = $config.mcpServers

# The MCP server is a Python process, and Python on Windows needs SystemRoot:
# `import asyncio` loads the Winsock extension `_overlapped`, which resolves
# its DLLs through %SystemRoot%\System32. Without it the server dies at import
# time with "OSError: [WinError 10106] The requested service provider could
# not be loaded or initialized" - and Claude Desktop shows nothing but a dead
# server. Pass the essentials through, so the server starts even when the
# desktop app's own environment is stripped down.
$inherit = @(
    "SystemRoot", "windir", "SystemDrive", "COMSPEC", "PATHEXT",
    "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PATH"
)
$serverEnv = [ordered]@{
    NEXUS_API_URL = $ApiUrl
    NEXUS_API_KEY = $ApiKey
}
foreach ($name in $inherit) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($value) {
        $serverEnv[$name] = $value
    }
}

$entry = [pscustomobject]@{
    command = $python
    args    = @($serverScript)
    env     = [pscustomobject]$serverEnv
}

if ($servers.PSObject.Properties.Name -contains $ServerName) {
    $servers.$ServerName = $entry
} else {
    $servers | Add-Member -NotePropertyName $ServerName -NotePropertyValue $entry -Force
}

$json = $config | ConvertTo-Json -Depth 10

if ($Print) {
    Write-Host $json
    exit 0
}

New-Item -ItemType Directory -Force -Path $configDir | Out-Null
# UTF-8 without BOM - Claude Desktop's JSON parser dislikes a BOM.
[System.IO.File]::WriteAllText($configPath, $json, (New-Object System.Text.UTF8Encoding $false))

Write-Host "Wrote Claude Desktop MCP config: $configPath"
Write-Host "  server name : $ServerName"
Write-Host "  command     : $python"
Write-Host "  script      : $serverScript"
Write-Host "  backend url : $ApiUrl"

$claudeInstalled = Test-Path $configDir
if (-not $claudeInstalled) {
    Write-Warning "Claude Desktop was not found on this machine yet ($configDir was just created). Install Claude Desktop, then re-run this script - the config is already in place."
} else {
    Write-Host "Restart Claude Desktop to pick up the new server."
}

Write-Host ""
Write-Host "Claude Code (already installed here) can use the same server:"
Write-Host "  claude mcp add $ServerName -- $python `"$serverScript`""

if ($Verify) {
    Write-Host ""
    Write-Host "Verifying the MCP handshake..."
    $env:NEXUS_MCP_SCRIPT = $serverScript
    # NOTE: do not name this $verify - PowerShell variables are case-insensitive,
    # so $verify is the [switch]$Verify parameter and assigning a string to it
    # throws a SwitchParameter conversion error.
    $verifyCode = @'
import json, os, subprocess, sys

script = os.environ["NEXUS_MCP_SCRIPT"]
request = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "clientInfo": {"name": "installer-verify", "version": "1.0"},
    },
}
proc = subprocess.Popen(
    [sys.executable, script],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
)
out, err = proc.communicate(json.dumps(request) + "\n", timeout=60)
line = (out or "").strip().splitlines()[0] if (out or "").strip() else ""
if not line:
    print("VERIFY FAILED: the server closed stdout without answering")
    print(err)
    sys.exit(1)
result = json.loads(line).get("result", {})
print(
    "VERIFY OK: protocolVersion=%s server=%s"
    % (result.get("protocolVersion"), result.get("serverInfo", {}).get("name"))
)
'@
    $verifyCode | & $python -
    if ($LASTEXITCODE -ne 0) {
        throw "MCP handshake verification failed."
    }

    Write-Host ""
    Write-Host "Verifying the server starts with a minimal environment..."
    $strippedCode = @'
import json, os, subprocess, sys

script = os.environ["NEXUS_MCP_SCRIPT"]
# Only what the installer writes into the config: no inherited PATH, no
# SystemRoot from the parent shell unless it was passed through.
env = {"NEXUS_API_URL": "http://127.0.0.1:8000", "NEXUS_API_KEY": "sk-local-dev"}
for name in (
    "SystemRoot", "windir", "SystemDrive", "COMSPEC", "PATHEXT",
    "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PATH",
):
    value = os.environ.get(name)
    if value:
        env[name] = value

request = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "clientInfo": {"name": "installer-verify-stripped", "version": "1.0"},
    },
}
proc = subprocess.Popen(
    [sys.executable, script],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    env=env,
)
out, err = proc.communicate(json.dumps(request) + "\n", timeout=60)
line = (out or "").strip().splitlines()[0] if (out or "").strip() else ""
if not line:
    print("STRIPPED ENV FAILED: the server did not answer")
    print(err)
    sys.exit(1)
result = json.loads(line).get("result", {})
print("STRIPPED ENV OK: protocolVersion=%s" % result.get("protocolVersion"))
'@
    $strippedCode | & $python -
    if ($LASTEXITCODE -ne 0) {
        throw "The MCP server does not start with the environment the config provides."
    }
}
