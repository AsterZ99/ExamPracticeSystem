<#
.SYNOPSIS
    内网目标机一键发布编排（AUD9-02/03 + AUD10-01/02/03）：包校验 → 备份 → database phase
    → 启动 backend → service phase → 开放 frontend。任一步非零退出立即停止。
.DESCRIPTION
    机器级失败即停：每个 docker/脚本步骤后立即检查退出码，非零 throw，
    不依赖 $ErrorActionPreference 对原生命令的默认行为（它不会把非零退出码变成异常）。

    AUD10-01：构建前显式设置 $env:RELEASE_BUILD_COMMIT（compose 的 build arg 读的是
    环境变量），并在 finally 恢复原值——否则联机构建烧录的恒为 development。
    AUD10-02：manifest 成为可执行门禁——发布前校验结构、worktree_dirty 拒绝、
    全部 artifact 的 SHA-256；-SkipBuild（离线目标机）还必须比对镜像 ID；
    load/build 完成后读取镜像内 baked commit 必须等于 manifest 的 build_commit。
    AUD10-03：manifest 路径显式可得（-ManifestPath / -PackageDir），不再回退
    本机 git 提交查询；-ReportDir 通过 RELEASE_REPORTS_DIR 传给 compose，
    报告目录与 Compose volume 严格一致；流量门禁——service 探针通过前只启动
    backend（探针走 Compose 内网），frontend 在验收通过后才启动/对局域网开放。

    用法（在原 Compose 项目目录、迁移包已解包后）:
        .\scripts\release.ps1                                          # 全流程（含 build；联机机）
        .\scripts\release.ps1 -SkipBuild                               # 离线目标机：镜像已 docker load
        .\scripts\release.ps1 -Phase service                           # 只重跑 service 阶段
        .\scripts\release.ps1 -PackageDir D:\pkg\migration_package     # 外置迁移包目录
#>

param(
    [ValidateSet("all", "database", "service")]
    [string]$Phase = "all",
    [switch]$SkipBuild,
    [string]$PackageDir = "",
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

# 读取镜像内烧录的构建 commit（AUD10-01/02）。
function Get-BakedCommit([string]$Image) {
    $value = docker run --rm --entrypoint /bin/sh $Image -c "cat /app/release_build_commit.txt"
    if ($LASTEXITCODE -ne 0) { return "" }
    return ("$value").Trim()
}

if (-not $PackageDir) { $PackageDir = Join-Path $ProjectRoot "migration_package" }
if (-not $ManifestPath) { $ManifestPath = Join-Path $PackageDir "manifest.json" }
if (-not $ReportDir) { $ReportDir = Join-Path $ProjectRoot "release-reports" }
New-Item -ItemType Directory -Force -Path $ReportDir | Out-Null
# AUD10-03：compose 的 /reports 卷由该变量驱动，报告目录与 volume 严格一致。
$env:RELEASE_REPORTS_DIR = ($ReportDir -replace '\\', '/')
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"

# --- 0. 包身份门禁（AUD10-02）：manifest 强制、SHA-256 全量校验，先于任何停机/写库 ---
if (-not (Test-Path $ManifestPath)) {
    throw "FAIL-STOP: manifest not found: $ManifestPath - the release lane refuses to guess the build identity (AUD10-02)"
}
$manifest = Get-Content $ManifestPath -Raw | ConvertFrom-Json
if (-not $manifest.build_commit) { throw "FAIL-STOP: manifest has no build_commit (AUD10-02)" }
if ($manifest.worktree_dirty) {
    throw "FAIL-STOP: the package manifest says worktree_dirty=true; a dirty-worktree export is never a production candidate (AUD10-02)"
}
if ($BuildCommit -and $BuildCommit -ne $manifest.build_commit) {
    throw "FAIL-STOP: -BuildCommit $BuildCommit does not match manifest build_commit $($manifest.build_commit) (AUD10-02)"
}
$BuildCommit = $manifest.build_commit
foreach ($prop in $manifest.artifacts.PSObject.Properties) {
    $artifactPath = Join-Path (Split-Path -Parent $ManifestPath) $prop.Name
    if (-not (Test-Path $artifactPath)) {
        throw "FAIL-STOP: manifest artifact missing: $($prop.Name) (AUD10-02)"
    }
    $actual = (Get-FileHash $artifactPath -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne ($prop.Value).ToLower()) {
        throw "FAIL-STOP: SHA-256 mismatch for $($prop.Name); the package is corrupted or was tampered with (AUD10-02)"
    }
}
Write-Host "[release] 0/5 package verified against manifest ($($manifest.artifacts.PSObject.Properties.Name.Count) artifacts)"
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

# --- 镜像身份（AUD10-01/02）：镜像存在、镜像内 baked commit == manifest commit；
#     离线目标机（-SkipBuild，镜像来自 load）还必须比对镜像 ID ---
$ImageTag = if ($env:RELEASE_IMAGE_TAG) { $env:RELEASE_IMAGE_TAG } else { "latest" }
$BackendImage = "exampracticesystem-backend:$ImageTag"
$null = docker image inspect $BackendImage
if ($LASTEXITCODE -ne 0) { throw "FAIL-STOP: image $BackendImage not present; build or docker load it first" }
if ($SkipBuild -and $manifest.backend_image_id) {
    $imageId = docker image inspect --format "{{.Id}}" $BackendImage
    Assert-LastExit "docker image inspect $BackendImage"
    if ($imageId.Trim() -ne $manifest.backend_image_id) {
        throw "FAIL-STOP: loaded image id $imageId does not match manifest backend_image_id $($manifest.backend_image_id) (AUD10-02)"
    }
}
$BakedCommit = Get-BakedCommit $BackendImage
if ($BakedCommit -ne $BuildCommit) {
    throw "FAIL-STOP: image $BackendImage was baked for commit '$BakedCommit' but the manifest names '$BuildCommit'; refusing to release a stale/wrong image (AUD10-01)"
}
Write-Host "[release] image identity verified: $BackendImage @ $BakedCommit"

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

    # --- 3. 构建（离线目标机 -SkipBuild：镜像已 load 并已校验） ---
    if (-not $SkipBuild) {
        Write-Host "[release] 3/5 building images (baking commit $BuildCommit)..."
        # AUD10-01：compose 的 build arg 读环境变量；不设置就会烧录 development，
        # database phase 的写前身份 guard 会拒绝它。
        $previousCommit = $env:RELEASE_BUILD_COMMIT
        try {
            $env:RELEASE_BUILD_COMMIT = $BuildCommit
            docker compose build
            Assert-LastExit "docker compose build"
        } finally {
            if ($null -eq $previousCommit) {
                Remove-Item Env:RELEASE_BUILD_COMMIT -ErrorAction SilentlyContinue
            } else {
                $env:RELEASE_BUILD_COMMIT = $previousCommit
            }
        }
    } else {
        Write-Host "[release] 3/5 skipped build (-SkipBuild; image identity already verified)"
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
    # --- 5a. 只启动 backend（AUD10-03 流量门禁：探针走 Compose 内网，
    #         frontend 在 service 验收通过前不对局域网开放） ---
    Write-Host "[release] 5/5 starting backend only (frontend stays offline until the service probe passes)..."
    docker compose up -d --no-build backend
    Assert-LastExit "docker compose up -d backend"

    # --- 5b. service phase（只读探针；失败立即下线 backend，frontend 从未启动） ---
    Write-Host "[release] release-check --phase service..."
    docker compose run --rm --no-deps --pull never release-check uv run python scripts/release_check.py `
        --phase service --expect-database $DbName --build-commit $BuildCommit `
        --base-url http://backend:8000/api/v1 `
        --report-file /reports/release-service-$Stamp.json
    if ($LASTEXITCODE -ne 0) {
        $serviceExit = $LASTEXITCODE
        Write-Host "[release] service phase FAILED - taking backend back offline (frontend was never started)"
        docker compose stop backend frontend
        Assert-LastExit "stop backend (after failed service phase)"
        throw "FAIL-STOP at step 'release-check --phase service' (exit code $serviceExit); application stopped"
    }

    # --- 5c. 验收通过后才开放 frontend（局域网流量入口） ---
    Write-Host "[release] service probe passed - starting frontend..."
    docker compose up -d --no-build frontend
    Assert-LastExit "docker compose up -d frontend"
}

$Elapsed = (Get-Date) - $Start
Write-Host ""
Write-Host "[release] DONE in $($Elapsed.TotalSeconds.ToString('F1'))s"
Write-Host "[release] reports: $ReportDir"
