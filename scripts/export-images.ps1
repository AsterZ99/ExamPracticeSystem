<#
.SYNOPSIS
    导出 Docker 镜像+源码归档，供内网迁移使用。
    在有网络的机器上运行，生成三份 tar（postgres + backend + frontend）+ 源码归档 + manifest 到 migration_package/。
    数据库备份请使用 scripts/backup.ps1 单独执行。
.DESCRIPTION
    迁移包不包含真实 .env，也不包含数据库数据。已有内网实例升级时，必须保留目标机器原有的 .env、Compose 项目名和 pgdata 数据卷。
    该脚本只导出应用镜像和源码，绝不会执行 docker compose down -v 或删除数据库卷。

    AUD9-02：backend 与 release-check 共用同一镜像 tag（compose 单镜像），
    因此导出唯一的 backend tar 即可让目标机 `docker compose run --no-build release-check ...`。
    AUD9-03：构建时把 git commit 烧进镜像（/app/release_build_commit.txt），
    并写入 manifest.json（commit、镜像 ID、各 tar 与源码归档的 SHA-256），
    目标机据此核验包完整性。
.PARAMETER NoBuild
    跳过 docker compose build（使用已有镜像；AUD10-02：必须先读取该镜像内
    baked commit 且等于 HEAD，否则拒绝导出陈旧镜像）
.PARAMETER NoArchive
    跳过 git archive 源码导出
.PARAMETER AllowDirty
    明确允许脏工作树导出：manifest 记录 worktree_dirty=true /
    production_candidate=false，runner 会拒绝该包作为生产候选（AUD10-02）
.EXAMPLE
    .\scripts\export-images.ps1              # 完整流程：build → save → archive → manifest
    .\scripts\export-images.ps1 -NoBuild     # 跳过 build（镜像已存在且身份正确）
    .\scripts\export-images.ps1 -NoArchive   # 跳过源码打包
#>

param(
    [switch]$NoBuild,
    [switch]$NoArchive,
    [switch]$AllowDirty
)

$ErrorActionPreference = "Stop"
$Start = Get-Date

$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$OutputDir   = Join-Path $ProjectRoot "migration_package"

Write-Host "========================================"
Write-Host " Exam Practice System - Export Images   "
Write-Host "========================================"

# --- Step 0: build identity (AUD9-03) ---
Set-Location $ProjectRoot
$BuildCommit = (git rev-parse HEAD).Trim()
if (-not $BuildCommit) { throw "git rev-parse HEAD failed; cannot bake a build identity" }

# AUD10-02：默认拒绝脏工作树——Docker build context 会包含未提交改动，而
# git archive 与 build_commit 只代表已提交内容，镜像与源码归档天然不一致。
$WorktreeDirty = $false
$gitStatus = (git status --porcelain) -join "`n"
if ($gitStatus.Trim()) {
    if (-not $AllowDirty) {
        throw "worktree is dirty; refusing to export a release package (AUD10-02). Commit or stash first, or pass -AllowDirty to produce an explicitly non-production package."
    }
    $WorktreeDirty = $true
    Write-Host "[0/5] WARNING: dirty worktree allowed via -AllowDirty; manifest marks this package as a NON-production candidate"
}

$env:RELEASE_BUILD_COMMIT = $BuildCommit
$ImageTag = if ($env:RELEASE_IMAGE_TAG) { $env:RELEASE_IMAGE_TAG } else { "latest" }
$BackendImageRef = "exampracticesystem-backend:$ImageTag"

# 读取镜像内烧录的构建 commit（AUD10-02：-NoBuild 时防陈旧镜像冒充新 HEAD）。
function Get-BakedCommit([string]$Image) {
    $value = docker run --rm --entrypoint /bin/sh $Image -c "cat /app/release_build_commit.txt"
    if ($LASTEXITCODE -ne 0) { return "" }
    return ("$value").Trim()
}

Write-Host "[0/5] Build commit: $BuildCommit"

# --- Step 1: Create output directory ---
if (Test-Path $OutputDir) {
    # 用 .NET 删除避免 Remove-Item -Recurse 的执行策略拦截；失败必须报错而不是静默继续。
    try { [System.IO.Directory]::Delete($OutputDir, $true) } catch { throw "cannot clean $OutputDir`: $_" }
}
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
Write-Host "[1/5] Output directory: $OutputDir"

# --- Step 2: Build images (unless -NoBuild) ---
if (-not $NoBuild) {
    Write-Host "[2/5] Building Docker images (commit baked into the image)..."
    docker compose build
    if ($LASTEXITCODE -ne 0) { throw "docker compose build failed" }
    Write-Host "      Build complete."
} else {
    # AUD10-02：-NoBuild 必须证明现有镜像就是 HEAD 的产物，拒绝陈旧镜像被
    # 打上新 commit 的标签。
    $baked = Get-BakedCommit $BackendImageRef
    if ($baked -ne $BuildCommit) {
        throw "-NoBuild: existing image $BackendImageRef was baked for commit '$baked', not HEAD $BuildCommit; refusing to export a stale image (AUD10-02)"
    }
    Write-Host "[2/5] Skipped build (-NoBuild; existing image identity verified: $baked)"
}

# --- Step 3: Save Docker images ---
Write-Host "[3/5] Saving Docker images..."

# AUD9-02：backend 与 release-check 共用同一 tag，导出这一个镜像就覆盖两阶段。
$ImageTag = if ($env:RELEASE_IMAGE_TAG) { $env:RELEASE_IMAGE_TAG } else { "latest" }
$images = [ordered]@{
    "postgres-16-alpine" = "postgres:16-alpine"
    "exam-backend"       = "exampracticesystem-backend:$ImageTag"
    "exam-frontend"      = "exampracticesystem-frontend:latest"
}

foreach ($entry in $images.GetEnumerator()) {
    $tarFile = Join-Path $OutputDir "$($entry.Key).tar"
    Write-Host "      Saving $($entry.Value) -> $tarFile ..."
    docker save $($entry.Value) -o $tarFile
    if ($LASTEXITCODE -ne 0) { throw "docker save $($entry.Value) failed" }
    $size = (Get-Item $tarFile).Length
    Write-Host "        Done ($([math]::Round($size / 1MB, 1)) MB)"
}

# --- Step 4: Export source archive ---
$archiveFile = Join-Path $OutputDir "exam-system-source.tar"
if (-not $NoArchive) {
    Write-Host "[4/5] Exporting source code archive..."
    git archive --format=tar --output=$archiveFile HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
    Write-Host "      Saved: $archiveFile ($((Get-Item $archiveFile).Length / 1KB -as [int]) KB)"
}

# --- Step 5: Export safe environment template ---
$envExample = Join-Path $ProjectRoot ".env.example"
if (-not (Test-Path -LiteralPath $envExample)) {
    throw ".env.example not found: $envExample"
}
$envTemplate = Join-Path $OutputDir ".env.example"
Copy-Item -LiteralPath $envExample -Destination $envTemplate -Force
Write-Host "[5/5] Copied .env.example template (real .env is intentionally excluded)."

# --- Manifest: commit + image identity + SHA-256 of every artifact (AUD9-02/03) ---
$backendImage = $BackendImageRef
$imageId = docker image inspect --format "{{.Id}}" $backendImage
if ($LASTEXITCODE -ne 0) { throw "docker image inspect $backendImage failed" }

$manifest = [ordered]@{
    generated_at      = (Get-Date).ToUniversalTime().ToString("o")
    build_commit      = $BuildCommit
    worktree_dirty    = $WorktreeDirty
    production_candidate = (-not $WorktreeDirty)
    backend_image     = $backendImage
    backend_image_id  = $imageId
    artifacts         = [ordered]@{}
}
if (Test-Path $archiveFile) {
    $manifest.artifacts["exam-system-source.tar"] = (Get-FileHash $archiveFile -Algorithm SHA256).Hash
}
Get-ChildItem $OutputDir -Filter "*.tar" | Where-Object { $_.Name -ne "exam-system-source.tar" } | ForEach-Object {
    $manifest.artifacts[$_.Name] = (Get-FileHash $_.FullName -Algorithm SHA256).Hash
}
$manifestFile = Join-Path $OutputDir "manifest.json"
$manifest | ConvertTo-Json -Depth 4 | Out-File -Encoding utf8 $manifestFile
Write-Host "      Manifest: $manifestFile"

# --- Summary ---
$Elapsed = (Get-Date) - $Start
Write-Host ""
Write-Host "========================================"
Write-Host " Migration Package Generated"
Write-Host "   Location: $OutputDir"
Write-Host "   Contents:"
Get-ChildItem $OutputDir | ForEach-Object {
    $mb = [math]::Round($_.Length / 1MB, 1)
    Write-Host "     $($_.Name) ($mb MB)"
}
$totalMB = [math]::Round((Get-ChildItem $OutputDir | Measure-Object -Property Length -Sum).Sum / 1MB, 1)
Write-Host "   Total: $totalMB MB"
Write-Host "   Elapsed: $($Elapsed.TotalSeconds.ToString('F1'))s"
Write-Host "========================================"

# --- Print intranet migration steps ---
Write-Host ""
Write-Host "--- 内网迁移步骤 ---"
Write-Host "1. 拷贝整个 $OutputDir 目录到内网机器（含 manifest.json）"
Write-Host "2. 目标机先核验包完整性（对照 manifest.json 的 SHA-256）:"
Write-Host "   Get-FileHash <tar 文件> -Algorithm SHA256   # PowerShell"
Write-Host "   sha256sum <tar 文件>                        # Linux"
Write-Host "3. 已有系统先使用目标机器当前 .env 做数据库备份；不要使用开发机 .env 覆盖它"
Write-Host "4. 加载镜像:"
Get-ChildItem $OutputDir -Filter "*.tar" | Where-Object { $_.Name -ne "exam-system-source.tar" } | ForEach-Object {
    Write-Host "   docker load -i $OutputDir\$($_.Name)"
}
Write-Host "5. 在原 Compose 项目目录更新源码（保留原 .env、项目名和 pgdata 卷）:"
Write-Host "   tar xf $OutputDir\exam-system-source.tar"
Write-Host "6. 用 scripts/release.ps1（Windows）/ scripts/release.sh（Linux）执行发布编排;"
Write-Host "   也可手工分步：docker compose run --no-build release-check ... （目标机禁止 build/pull）"
Write-Host "7. 仅在新部署或明确恢复场景使用数据库备份:"
Write-Host "   .\scripts\restore.ps1 -InputPath backup_*.sql"
Write-Host "   禁止对已有内网实例执行 docker compose down -v、docker volume rm 或使用开发机 .env。"

Write-Host ""
Write-Host "--- Ubuntu / Linux Docker Compose 内网迁移步骤 ---"
Write-Host "以下命令请在 Ubuntu 原 Compose 项目目录执行；将示例路径替换为实际路径。"
Write-Host "   PROJECT_DIR=/opt/exam-practice-system"
Write-Host "   PACKAGE_DIR=/opt/migration_package"
Write-Host "   BACKUP_DIR=/opt/exam-practice-backups"
Write-Host "   cd `"`$PROJECT_DIR`""
Write-Host "   docker compose ps"
Write-Host "   docker volume ls --filter name=pgdata"
Write-Host "   mkdir -p `"`$BACKUP_DIR`""
Write-Host "   BACKUP_PATH=`"`$BACKUP_DIR/before-upgrade_`$(date +%Y%m%d_%H%M%S).sql`""
Write-Host "   bash `"`$PROJECT_DIR/scripts/backup.sh`" --output `"`$BACKUP_PATH`""
Write-Host "   test -s `"`$BACKUP_PATH`""
Write-Host "   # 旧版本无 .env 时：cp `"`$PACKAGE_DIR/.env.example`" `"`$PROJECT_DIR/.env`" && nano `"`$PROJECT_DIR/.env`""
Write-Host "   docker load -i `"`$PACKAGE_DIR/postgres-16-alpine.tar`""
Write-Host "   docker load -i `"`$PACKAGE_DIR/exam-backend.tar`""
Write-Host "   docker load -i `"`$PACKAGE_DIR/exam-frontend.tar`""
Write-Host "   tar -xf `"`$PACKAGE_DIR/exam-system-source.tar`" -C `"`$PROJECT_DIR`""
Write-Host "   cd `"`$PROJECT_DIR`" && docker compose config --quiet"
Write-Host "   # 用 scripts/release.sh 执行 fail-stop 发布编排（含 release-check 两阶段）"
Write-Host "   docker compose ps && docker compose logs --tail=100 backend"
Write-Host "   Ubuntu 已有实例禁止 restore.sh、down -v、删除 pgdata 卷或 --volumes 清理。"
