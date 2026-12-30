# Run once, under the same Windows user that has connected Google Drive to Codex.
# This script never requests administrator privileges or stores a password.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$name = 'MME-Personal-Assets'
if ((Get-TimeZone).Id -ne 'Taipei Standard Time') {
    throw 'This installation expects a Windows clock in the Asia/Taipei time zone.'
}
if (-not (Test-Path -LiteralPath (Join-Path $root 'data\private\sheet-source.json') -PathType Leaf)) {
    throw 'Configure data/private/sheet-source.json before installing the task.'
}
if (Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue) {
    throw 'This task name already exists. Check its action before changing it.'
}
$python = (Get-Command pythonw.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $python -Argument '-m scripts.sync_personal_assets' -WorkingDirectory $root
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -Daily -At '22:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
    -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Description 'Make Money Easy - read Google Sheets into the local asset snapshot.'
