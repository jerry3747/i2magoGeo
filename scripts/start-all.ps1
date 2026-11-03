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

# 并发单位是任务，不是进程：每个 worker 进程内同时跑 MAX_CONCURRENT_TASKS 个任务。
# WORKER_COUNT 只影响 CPU 并行度（大块 JSON 解析），默认 1 个就够。
$workerCount = 1
$taskConcurrency = 8
$envFile = Join-Path $root ".env"
if (Test-Path $envFile) {
    $m = Select-String -Path $envFile -Pattern '^WORKER_COUNT=(\d+)' | Select-Object -First 1
    if ($m) { $workerCount = [int]$m.Matches[0].Groups[1].Value }
    $m = Select-String -Path $envFile -Pattern '^MAX_CONCURRENT_TASKS=(\d+)' | Select-Object -First 1
    if ($m) { $taskConcurrency = [int]$m.Matches[0].Groups[1].Value }
}
Write-Host "==> 4/4 启动 $workerCount 个 Worker（每个并发 $taskConcurrency 个任务）与 Web (3000)"
for ($i = 1; $i -le $workerCount; $i++) {
    Start-Process -FilePath $python `
        -ArgumentList "-m","app.worker" `
        -WorkingDirectory (Join-Path $root "apps\api") `
        -RedirectStandardOutput (Join-Path $logDir "worker.$i.out.log") `
        -RedirectStandardError (Join-Path $logDir "worker.$i.err.log")
    Write-Host "    worker $i 已启动，日志 .local\worker.$i.out.log"
}
Start-Process -FilePath "cmd.exe" `
    -ArgumentList "/c","npm run start > `"$logDir\web.out.log`" 2>&1" `
    -WorkingDirectory (Join-Path $root "apps\web")

Start-Sleep -Seconds 6
Write-Host ""
Write-Host "API  http://127.0.0.1:8000/docs"
Write-Host "Web  http://127.0.0.1:3000"
Write-Host ""
Write-Host "提示：Worker 必须运行，否则检测会一直停在「排队中」。同时并发数见 .env 的 MAX_CONCURRENT_TASKS。"
