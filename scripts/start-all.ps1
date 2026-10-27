# 启动 i2magoGeo 本地开发所需的三个进程
# 用法：powershell -ExecutionPolicy Bypass -File scripts/start-all.ps1
# 关掉窗口即停止。每个进程各开一个新窗口，便于单独看日志。

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = "D:\python310\python.exe"
$pgBin = "E:\Program Files\PostgreSQL\17\bin"
$logDir = Join-Path $root ".local"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

Write-Host "==> 1/4 检查 Postgres (5433)"
$pgStatus = & "$pgBin\pg_ctl.exe" -D (Join-Path $root ".local\pg") status 2>&1
if ($pgStatus -notmatch "server is running") {
    & "$pgBin\pg_ctl.exe" -D (Join-Path $root ".local\pg") -o "-p 5433" -l (Join-Path $logDir "pg.log") start -w
    Write-Host "    Postgres 已启动"
} else {
    Write-Host "    Postgres 已在运行"
}

Write-Host "==> 2/4 检查 Redis (6379)"
$redis = Get-Process -Name "redis-server" -ErrorAction SilentlyContinue
if (-not $redis) { Write-Warning "    Redis 未运行，请先启动 redis-server" } else { Write-Host "    Redis 已在运行" }

Write-Host "==> 3/4 启动 API (8000)"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
Start-Process -FilePath $python `
    -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000" `
    -WorkingDirectory (Join-Path $root "apps\api") `
    -RedirectStandardOutput (Join-Path $logDir "api.out.log") `
    -RedirectStandardError (Join-Path $logDir "api.err.log")
Write-Host "    已启动，日志 .local\api.out.log"

Write-Host "==> 4/4 启动 Worker 与 Web (3000)"
Start-Process -FilePath $python `
    -ArgumentList "-m","app.worker" `
    -WorkingDirectory (Join-Path $root "apps\api") `
    -RedirectStandardOutput (Join-Path $logDir "worker.out.log") `
    -RedirectStandardError (Join-Path $logDir "worker.err.log")
Start-Process -FilePath "cmd.exe" `
    -ArgumentList "/c","npm run start > `"$logDir\web.out.log`" 2>&1" `
    -WorkingDirectory (Join-Path $root "apps\web")

Start-Sleep -Seconds 6
Write-Host ""
Write-Host "API  http://127.0.0.1:8000/docs"
Write-Host "Web  http://127.0.0.1:3000"
Write-Host ""
Write-Host "提示：Worker 必须运行，否则检测会一直停在「排队中」。"
