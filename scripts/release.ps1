<#
.SYNOPSIS
    内网目标机一键发布编排（AUD9-02/AUD9-03）：备份 → database phase → 启动 → service phase。
    任一步非零退出立即停止；database phase 失败绝不启动应用，service phase 失败立即下线应用。
.DESCRIPTION
    机器级失败即停（AC-R9-04）：每个 docker/脚本步骤后立即检查退出码，非零 throw，
    不依赖 $ErrorActionPreference 对原生命令的默认行为（它不会把非零退出码变成异常）。

    用法（在原 Compose 项目目录、迁移包已解包后）:
        .\scripts\release.ps1                          # 全流程（含 build；联机机）
        .\scripts\release.ps1 -SkipBuild               # 离线目标机：镜像已 docker load
        .\scripts\release.ps1 -Phase service           # 只重跑 service 阶段

    身份绑定（AC-R9-05）：-BuildCommit 默认从 migration_package/manifest.json 读取，
    两阶段报告与 /about/release-identity 都必须与它一致。
#>

param(
    [ValidateSet("all", "database", "service")]
    [string]$Phase = "all",
    [switch]$SkipBuild,
    [string]$ManifestPath = "",
    [string]$BuildCommit = "",
    [string]$ReportDir = ""
)

$ErrorActionPreference = "Stop"
$Start = Get-Date
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ProjectRoot

function Assert-LastExit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "FAIL-STOP at step '$Step' (exit code $LASTEXITCODE)" }
}

if (-not $ManifestPath) { $ManifestPath = Join-Path $ProjectRoot "migration_package\manifest.json" }
if (-not $ReportDir)    { $ReportDir = Join-Path $ProjectRoot "release-reports" }
New-Item -ItemType Directory -Force -Path $ReportDir | Out-Null
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"

# --- 身份：commit 必须显式可得（AUD9-03，空值拒绝） ---
if (-not $BuildCommit) {
    if (Test-Path $ManifestPath) {
        $manifest = Get-Content $ManifestPath -Raw | ConvertFrom-Json
        $BuildCommit = $manifest.build_commit
    }
}
if (-not $BuildCommit) {
    $gitCommit = (git rev-parse HEAD 2>$null)
    if ($LASTEXITCODE -eq 0 -and $gitCommit) { $BuildCommit = $gitCommit.Trim() }
}
if (-not $BuildCommit) { throw "no build identity: pass -BuildCommit or provide manifest.json (AUD9-03)" }
Write-Host "[release] build commit: $BuildCommit"

# --- 目标实例：从本机 .env 读（不用开发机 .env） ---
$envFile = Join-Path $ProjectRoot ".env"
if (-not (Test-Path $envFile)) { throw ".env not found: $envFile" }
$envMap = @{}
Get-Content $envFile | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') { $envMap[$Matches[1]] = $Matches[2] }
}
$DbName = $envMap["POSTGRES_DB"]
if (-not $DbName) { throw "POSTGRES_DB missing in .env; refusing to guess the target database" }
Write-Host "[release] target database: $DbName"

if ($Phase -in @("all", "database")) {
    # --- 1. 停业务写入 ---
    Write-Host "[release] 1/5 stopping backend/frontend..."
    docker compose stop backend frontend
    Assert-LastExit "stop backend/frontend"

    # --- 2. 备份并核验 ---
    Write-Host "[release] 2/5 database backup..."
    $backupPath = Join-Path $ReportDir "before-upgrade-$Stamp.sql"
    & (Join-Path $ProjectRoot "scripts\backup.ps1") -OutputPath $backupPath
    Assert-LastExit "backup.ps1"
    if (-not (Test-Path $backupPath) -or (Get-Item $backupPath).Length -lt 1024) {
        throw "FAIL-STOP at step 'backup verification': backup missing or suspiciously small"
    }

    # --- 3. 构建（离线目标机 -SkipBuild：镜像已 load） ---
    if (-not $SkipBuild) {
        Write-Host "[release] 3/5 building images..."
        docker compose build
        Assert-LastExit "docker compose build"
    } else {
        Write-Host "[release] 3/5 skipped build (-SkipBuild; image must be loaded already)"
    }

    # --- 4. database phase（失败绝不启动应用） ---
    Write-Host "[release] 4/5 release-check --phase database..."
    docker compose run --rm --no-deps --pull never release-check uv run python scripts/release_check.py `
        --phase database --expect-database $DbName --confirm-backup-taken `
        --build-commit $BuildCommit `
        --report-file /reports/release-database-$Stamp.json
    Assert-LastExit "release-check --phase database (the application has NOT been started)"
}

if ($Phase -in @("all", "service")) {
    # --- 5a. 启动应用 ---
    Write-Host "[release] 5/5 starting backend/frontend..."
    docker compose up -d --no-build backend frontend
    Assert-LastExit "docker compose up -d"

    # --- 5b. service phase（只读探针；失败立即下线应用，不开放流量） ---
    Write-Host "[release] release-check --phase service..."
    docker compose run --rm --no-deps --pull never release-check uv run python scripts/release_check.py `
        --phase service --expect-database $DbName --build-commit $BuildCommit `
        --base-url http://backend:8000/api/v1 `
        --report-file /reports/release-service-$Stamp.json
    if ($LASTEXITCODE -ne 0) {
        $serviceExit = $LASTEXITCODE
        Write-Host "[release] service phase FAILED - taking backend/frontend back offline (no traffic)"
        docker compose stop backend frontend
        Assert-LastExit "stop backend/frontend (after failed service phase)"
        throw "FAIL-STOP at step 'release-check --phase service' (exit code $serviceExit); application stopped"
    }
}

$Elapsed = (Get-Date) - $Start
Write-Host ""
Write-Host "[release] DONE in $($Elapsed.TotalSeconds.ToString('F1'))s"
Write-Host "[release] reports: $ReportDir"
