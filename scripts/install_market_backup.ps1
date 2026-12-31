[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidatePattern('^([01][0-9]|2[0-3]):[0-5][0-9]$')]
    [string] $At = '02:00'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = (Resolve-Path -LiteralPath (Join-Path $root '.venv\Scripts\python.exe')).Path
$script = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'market_backup.py')).Path
$name = 'HarvestHub Daily Market Backup'
if ($PSCmdlet.ShouldProcess($name, "Register daily backup at $At local time")) {
    $action = New-ScheduledTaskAction -Execute $python -Argument ('"{0}" backup' -f $script) -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -Daily -At ([DateTime]::ParseExact($At, 'HH:mm', $null))
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
    $principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal
}
