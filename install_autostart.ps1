# Register the logon task that keeps the 画师收集器 backend running for scheduled refreshes,
# and (re)create the desktop / Start-menu shortcuts that open the native desktop window.
# Default entry: 画师收集器.exe (WinExe, no console window; it starts pythonw app\desktop.py hidden).
# 画师收集器.vbs is kept only for backward compatibility and is no longer referenced here.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $root '画师收集器.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    Write-Host "Launcher not found: $exe"
    Write-Host 'Build it first with: python tools\build_launcher.py'
    exit 1
}
$taskName = 'ArtistArchive-AutoStart'
$taskArgs = '--backend-only'
try {
    $action = New-ScheduledTaskAction -Execute $exe -Argument $taskArgs -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Description 'Artist Archive: keep local backend running for scheduled auto-sync at logon (画师收集器.exe --backend-only)' -Force | Out-Null
    Write-Host "Registered logon task '$taskName' for $env:USERDOMAIN\$env:USERNAME"
} catch {
    Write-Host "Register-ScheduledTask failed: $($_.Exception.Message). Falling back to schtasks..."
    $tr = '"' + $exe + '" --backend-only'
    & schtasks.exe /Create /TN $taskName /SC ONLOGON /RL LIMITED /TR $tr /F
    if ($LASTEXITCODE -ne 0) { exit 1 }
    Write-Host "Registered logon task '$taskName' via schtasks"
}
$t = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($t) {
    Write-Host ("Task state: " + $t.State + "; action: " + $t.Actions[0].Execute + " " + $t.Actions[0].Arguments)
} else {
    Write-Host 'Task was not found after registration.'
    exit 1
}

# Desktop and Start-menu shortcuts -> 画师收集器.exe (WinExe, no console window)
$icon = Join-Path $root 'app\assets\artist.ico'
$shell = New-Object -ComObject WScript.Shell
$targets = @()
$targets += (Join-Path ([Environment]::GetFolderPath('Desktop')) '画师收集器.lnk')
$targets += (Join-Path ([Environment]::GetFolderPath('Programs')) '画师收集器.lnk')
foreach ($lnk in $targets) {
    $sc = $shell.CreateShortcut($lnk)
    $sc.TargetPath = $exe
    $sc.Arguments = ''
    $sc.WorkingDirectory = $root
    $sc.Description = '画师收集器 · 独立桌面版'
    if (Test-Path -LiteralPath $icon) { $sc.IconLocation = $icon + ',0' } else { $sc.IconLocation = $exe + ',0' }
    $sc.WindowStyle = 1
    $sc.Save()
    Write-Host "Shortcut ready: $lnk -> $exe"
}
