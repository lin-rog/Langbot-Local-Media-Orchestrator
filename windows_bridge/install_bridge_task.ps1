param(
    [Parameter(Mandatory = $true)]
    [string]$BridgeDirectory,
    [Parameter(Mandatory = $true)]
    [string]$Pythonw
)

$bridge = Join-Path $BridgeDirectory "bridge_worker.py"
$config = Join-Path $BridgeDirectory "bridge_config.json"
if (-not (Test-Path -LiteralPath $Pythonw -PathType Leaf)) { throw "pythonw.exe not found: $Pythonw" }
if (-not (Test-Path -LiteralPath $bridge -PathType Leaf)) { throw "bridge_worker.py not found: $bridge" }
if (-not (Test-Path -LiteralPath $config -PathType Leaf)) { throw "bridge_config.json not found: $config" }

$action = New-ScheduledTaskAction -Execute $Pythonw -Argument ('"{0}" --config "{1}"' -f $bridge, $config) -WorkingDirectory $BridgeDirectory
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "LangBot-ComfyUI-Bridge" -Action $action -Trigger $trigger -Settings $settings -Description "Starts the hidden LangBot to ComfyUI bridge at sign-in." -Force | Out-Null
Start-ScheduledTask -TaskName "LangBot-ComfyUI-Bridge"
Write-Host "Installed and started scheduled task: LangBot-ComfyUI-Bridge"
