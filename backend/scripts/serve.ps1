# 服务启动/环境同步脚本（API KEY 使用规则的执行入口，权威细则见 docs/deployment.md）。
#
# 解决的根因（真实前科 T-30 / T-52，2026-12-10）：IDE/终端进程可能继承**失效旧密钥副本**，
# 与主机用户级环境变量（Windows 注册表 HKCU:\Environment，由使用者维护的权威值）不一致，
# 导致模型调用 401 auth 阻塞。本脚本启动前强制把用户级值同步到当前进程（用户级为准）。
#
# 用法：
#   启动服务（后台/前台均可）：powershell -ExecutionPolicy Bypass -File backend\scripts\serve.ps1
#   只刷新当前会话（跑 pytest 真实冒烟 / 临时脚本前执行）：
#       . backend\scripts\serve.ps1 -RefreshOnly
#   指定端口：... serve.ps1 -Port 8020
#
# 换 KEY 流程：只改主机用户级 DASHSCOPE_API_KEY → 重启服务（跑本脚本即可），不改代码。
param([switch]$RefreshOnly, [int]$Port = 8010)

$ErrorActionPreference = "Stop"

# ---- 1) 同步主机用户级环境变量（权威来源）到当前进程 ----
# 同步范围：模型接入相关前缀 DASHSCOPE_ / LLM_，以及本项目 MEDTECH_ 配置。
$prefixes = @('DASHSCOPE_', 'LLM_', 'MEDTECH_')
$synced = @()
try {
    $userEnv = Get-Item -Path 'HKCU:\Environment' -ErrorAction Stop
    foreach ($name in $userEnv.Property) {
        if (-not ($prefixes | Where-Object { $name.StartsWith($_) })) { continue }
        $val = (Get-ItemProperty -Path 'HKCU:\Environment' -Name $name).$name
        if ($val) {
            Set-Item -Path "Env:$name" -Value $val
            $synced += $name
        }
    }
} catch {
    Write-Host "警告：读取主机用户级环境变量失败（$($_.Exception.Message)），沿用当前进程环境"
}

if ($synced.Count -gt 0) {
    Write-Host ("已从主机用户级环境变量同步: " + ($synced -join ', '))
}
if (-not $env:DASHSCOPE_API_KEY) {
    Write-Host "警告：DASHSCOPE_API_KEY 未配置（用户级与进程环境均无）——模型调用将报 config 错误，请先在主机环境变量中配置"
}
if ($env:DASHSCOPE_BASE_URL) {
    Write-Host "接入地址（环境变量）: $env:DASHSCOPE_BASE_URL"
} else {
    Write-Host "接入地址（代码默认）: https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
}

# -RefreshOnly：只同步环境，供当前会话后续命令（pytest 等）使用
if ($RefreshOnly) { return }

# ---- 2) 启动服务 ----
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # backend/scripts -> backend -> 项目根
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = 'python'
}
Set-Location (Join-Path $root 'backend')
Write-Host "执行数据库幂等迁移（首次建表 / 旧库升级 / 数据保留）..."
& $python -m app.db.migrate
if ($LASTEXITCODE -ne 0) {
    throw "数据库迁移失败（退出码 $LASTEXITCODE），已中止启动"
}
Write-Host "启动 uvicorn：http://127.0.0.1:$Port（工作目录 backend/）"
& $python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
