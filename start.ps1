param(
    [switch]$NoBrowser,
    [switch]$BackendOnly,
    [switch]$OpenApp
)
# 画师收集器 · 兼容入口（Windows PowerShell 5.1 / 7）。
# 默认入口是根目录的 画师收集器.exe（WinExe，无黑窗）；本脚本只把旧的启动命令转发给它。
#   无参数 / -OpenApp : 画师收集器.exe（隐藏启动 pythonw app\desktop.py，复用/拉起后端并打开桌面窗口后立即返回）
#   -BackendOnly / -NoBrowser : 画师收集器.exe --backend-only（只确保后台服务在运行）
# 新增使用请直接双击 画师收集器.exe；日志见 data\logs\launcher-exe.log。
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $root '画师收集器.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    Write-Host "未找到启动器: $exe"
    Write-Host '请确认 画师收集器.exe 与 app\desktop.py 位于项目根目录；可用 python tools\build_launcher.py 重新构建。'
    exit 1
}
$forward = @()
if ($BackendOnly -or $NoBrowser) { $forward += '--backend-only' }
try {
    if ($forward.Count -gt 0) {
        Start-Process -FilePath $exe -ArgumentList $forward -WorkingDirectory $root | Out-Null
        Write-Host '已通过 画师收集器.exe --backend-only 请求确保后台服务（启动器立即返回；就绪情况可用 画师收集器.exe --check 查看，日志 data\logs\launcher-exe.log）。'
    } else {
        Start-Process -FilePath $exe -WorkingDirectory $root | Out-Null
        Write-Host '已通过 画师收集器.exe 请求打开桌面窗口（启动器立即返回；日志 data\logs\launcher-exe.log）。'
    }
} catch {
    Write-Host "启动失败: $($_.Exception.Message)"
    exit 1
}
exit 0
