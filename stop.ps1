# Stop the 画师收集器 local backend (does NOT touch Chrome or any browser).
$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $root 'data\server.pid'
$stopped = 0
if (Test-Path $pidFile) {
    $serverPid = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$serverPid" -ErrorAction SilentlyContinue
    if ($p -and $p.CommandLine -match 'app[\\/]server\.py') {
        Stop-Process -Id ([int]$serverPid) -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped backend PID $serverPid"
        $stopped++
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}
$procs = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'app[\\/]server\.py' })
foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped backend PID $($p.ProcessId)"
    $stopped++
}
if ($stopped -eq 0) { Write-Host 'No running backend found.' }
Write-Host 'Done. Close the desktop window separately if it is open; no browser was touched.'
