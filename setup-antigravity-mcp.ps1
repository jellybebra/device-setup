[CmdletBinding()]
param(
    [ValidateSet('Install', 'Check')]
    [string]$Mode = 'Check',
    [string]$ConfigDirectory = (Join-Path $env:USERPROFILE '.gemini\config'),
    [string]$InstallDirectory = (Join-Path $env:LOCALAPPDATA 'AntigravityMCP'),
    [string]$NodeExecutable,
    [string]$PythonExecutable
)

$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'This setup requires Windows.' }
$source = Join-Path $PSScriptRoot 'configs\antigravity\host-command'
$configPath = Join-Path $ConfigDirectory 'mcp_config.json'
$utf8 = New-Object Text.UTF8Encoding($false)
$newline = [Environment]::NewLine

function Set-Property($Object, [string]$Name, $Value) {
    $Object | Add-Member -MemberType NoteProperty -Name $Name -Value $Value -Force
}

function Write-AtomicText([string]$Path, [string]$Text) {
    $previous = $null
    if (Test-Path -LiteralPath $Path) { $previous = [IO.File]::ReadAllText($Path) }
    if ($previous -ceq $Text) { return }
    [void][IO.Directory]::CreateDirectory((Split-Path $Path))
    $temporary = "$Path.$([Guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllText($temporary, $Text, $utf8)
        if ($null -ne $previous) {
            if ([IO.File]::ReadAllText($Path) -cne $previous) {
                throw "Configuration changed during setup: $Path"
            }
            [IO.File]::Replace($temporary, $Path, "$Path.$([Guid]::NewGuid().ToString('N')).bak")
        } else {
            [IO.File]::Move($temporary, $Path)
        }
    } finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
    }
}

$configText = ''
if (Test-Path -LiteralPath $configPath) { $configText = [IO.File]::ReadAllText($configPath) }
$config = [pscustomobject]@{}
if (-not [string]::IsNullOrWhiteSpace($configText)) { $config = $configText | ConvertFrom-Json }

if ($Mode -eq 'Install') {
    if (-not $NodeExecutable) { $NodeExecutable = (Get-Command node.exe -ErrorAction Stop).Source }
    if (-not $PythonExecutable) {
        $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
        if ($launcher) {
            $PythonExecutable = & $launcher.Source -3 -c 'import sys; print(sys.executable)'
            if ($LASTEXITCODE -ne 0) { throw 'Could not locate Python 3 through py.exe.' }
            $PythonExecutable = "$PythonExecutable".Trim()
        } else {
            $PythonExecutable = (Get-Command python.exe -ErrorAction Stop).Source
        }
    }
    $NodeExecutable = (Resolve-Path -LiteralPath $NodeExecutable).Path
    $PythonExecutable = (Resolve-Path -LiteralPath $PythonExecutable).Path
    & $NodeExecutable --check (Join-Path $source 'server.mjs')
    if ($LASTEXITCODE -ne 0) { throw 'Node.js could not validate the MCP server.' }
    & $PythonExecutable -c 'import sys; assert sys.version_info >= (3, 8), "Python 3.8+ is required"'
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.8+ is required.' }

    $agents = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'ANTIGRAVITY.md'))
    $pattern = '(?s)<!-- antigravity-windows:start -->\s*(.*?)\s*<!-- antigravity-windows:end -->'
    $sections = [regex]::Matches($agents, $pattern)
    if ($sections.Count -ne 1) { throw 'Expected one Antigravity instruction block in ANTIGRAVITY.md.' }
    $rule = (@('---', 'trigger: always_on', 'description: "Windows commands through host-command MCP"', '---', '') -join $newline) + $newline
    $rule += $sections[0].Groups[1].Value.Trim() + $newline

    $files = @('server.mjs', 'windows-runner.py', 'open-app.ps1')
    $hashes = $files | ForEach-Object { (Get-FileHash -LiteralPath (Join-Path $source $_) -Algorithm SHA256).Hash }
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $digest = $sha.ComputeHash($utf8.GetBytes(($hashes -join $newline))) } finally { $sha.Dispose() }
    $version = ([BitConverter]::ToString($digest)).Replace('-', '').Substring(0, 12).ToLowerInvariant()
    $runtime = Join-Path ([IO.Path]::GetFullPath($InstallDirectory)) "host-command-$version"
    [void][IO.Directory]::CreateDirectory($runtime)
    foreach ($name in $files) {
        $installed = Join-Path $runtime $name
        $original = Join-Path $source $name
        if (Test-Path -LiteralPath $installed) {
            if ((Get-FileHash -LiteralPath $installed).Hash -ne (Get-FileHash -LiteralPath $original).Hash) {
                throw "An installed runtime file has been modified: $installed"
            }
        } else {
            Copy-Item -LiteralPath $original -Destination $installed
        }
    }

    if (-not $config.mcpServers) { Set-Property $config 'mcpServers' ([pscustomobject]@{}) }
    $server = $config.mcpServers.'host-command'
    if (-not $server) {
        $server = [pscustomobject]@{}
        Set-Property $config.mcpServers 'host-command' $server
    }
    if (-not $server.env) { Set-Property $server 'env' ([pscustomobject]@{}) }
    Set-Property $server 'command' $NodeExecutable
    Set-Property $server 'args' @((Join-Path $runtime 'server.mjs'))
    Set-Property $server 'disabled' $false
    Set-Property $server 'enabledTools' @('run_command', 'open_app')
    $server.PSObject.Properties.Remove('disabledTools')
    Set-Property $server.env 'SERVER_NAME' 'host-command'
    Set-Property $server.env 'SHELL_EXECUTABLE' (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe')
    $shellArgs = @(
        '-NoLogo', '-NonInteractive', '-Command',
        '[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); $OutputEncoding = [Console]::OutputEncoding;'
    )
    Set-Property $server.env 'SHELL_ARGS' (ConvertTo-Json -Compress -InputObject $shellArgs)
    Set-Property $server.env 'MAX_OUTPUT_BYTES' '1048576'
    Set-Property $server.env 'HOST_COMMAND_PYTHON' $PythonExecutable

    # Compare against the configuration read before resolving dependencies.
    $currentText = ''
    if (Test-Path -LiteralPath $configPath) { $currentText = [IO.File]::ReadAllText($configPath) }
    if ($currentText -cne $configText) { throw 'MCP configuration changed during setup; retry the installation.' }
    Write-AtomicText $configPath (($config | ConvertTo-Json -Depth 100) + $newline)
    Write-AtomicText (Join-Path $ConfigDirectory 'rules\windows-local-server.md') $rule
    Write-Output "Installed host-command to $runtime"
}

if (-not $config.mcpServers.'host-command') { throw 'host-command is not configured. Run with -Mode Install.' }
$python = $config.mcpServers.'host-command'.env.HOST_COMMAND_PYTHON
if (-not $python) { throw 'HOST_COMMAND_PYTHON is missing. Run with -Mode Install.' }
& $python (Join-Path $source 'check.py') --config $configPath
if ($LASTEXITCODE -ne 0) { throw 'host-command verification failed.' }
if ($Mode -eq 'Install') {
    Write-Output 'In Antigravity, restart host-command under Customizations > Installed > MCP Servers.'
}
