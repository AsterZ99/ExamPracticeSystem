<#
.SYNOPSIS
    导出 Docker 镜像+源码归档，供内网迁移使用。
    在有网络的机器上运行，生成四份 tar（pgvector 数据库 + backend + frontend + 源码归档）
    + manifest 到 migration_package/。数据库备份请使用 scripts/backup.ps1 单独执行。
.DESCRIPTION
    迁移包不包含真实 .env，也不包含数据库数据。已有内网实例升级时，必须保留目标机器原有的 .env、Compose 项目名和 pgdata 数据卷。
    该脚本只导出应用镜像、数据库镜像和源码，绝不会执行 docker compose down -v 或删除数据库卷。

    AUD9-02：backend 与 release-check 共用同一镜像 tag（compose 单镜像），
    因此导出唯一的 backend tar 即可让目标机 `docker compose run --pull never release-check ...`。
    AUD9-03：构建时把 git commit 烧进镜像（/app/release_build_commit.txt），
    并写入 manifest.json（commit、镜像 ID、各 tar 与源码归档的 SHA-256），
    目标机据此核验包完整性。

    AUD11-02：manifest 升级为版本化生产 Schema（Schema v1）——
    backend 与 frontend 都记录 image 引用、image ID 与 build commit
    （frontend 烧录在 /usr/share/nginx/html/release_build_commit.txt）。
    只有完整包（含 exam-system-source.tar）才可能是生产候选；构建完成后会重新读取
    两个镜像的 baked commit，构建结果与身份不符即中止。判定逻辑与目标机 runner
    共用 scripts/verify_release_manifest.py。Schema v2（Q140）保留这些字段，
    并增加数据库镜像身份。

    Q140：Schema v2 额外记录数据库镜像（`POSTGRES_IMAGE`，缺省
    `epcs-postgres-pgvector:16-alpine-0.8.6`）及其 image ID，并以
    `postgres-pgvector-16-alpine.tar` 交付。原版 `postgres:16-alpine` 没有
    `vector` 扩展，离线目标机加载旧 tar 后仍会在迁移 032 失败；镜像缺失时
    本脚本会提示先运行 docker/pgvector-pg16-alpine/build.sh。
.PARAMETER NoBuild
    跳过构建（使用已有镜像）。AUD10-02/AUD11-02：必须先读取 backend 与 frontend
    两个镜像内的 baked commit 且都等于 HEAD，否则拒绝导出陈旧镜像。
.PARAMETER NoArchive
    跳过 git archive 源码导出。AUD11-02：缺少 exam-system-source.tar 的包不是完整
    生产候选，manifest 会写 production_candidate=false，目标机 runner 会拒绝它。
.PARAMETER AllowDirty
    明确允许脏工作树导出：manifest 记录 worktree_dirty=true /
    production_candidate=false，runner 会拒绝该包作为生产候选（AUD10-02）。
.EXAMPLE
    .\scripts\export-images.ps1              # 完整流程：build → 验证身份 → save → archive → manifest
    .\scripts\export-images.ps1 -NoBuild     # 跳过构建（两个镜像已存在且身份正确）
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

# 两个应用镜像各自的 baked commit 文件（AUD11-02）。
$BackendCommitFile  = "/app/release_build_commit.txt"
$FrontendCommitFile = "/usr/share/nginx/html/release_build_commit.txt"

Write-Host "========================================"
Write-Host " Exam Practice System - Export Images   "
Write-Host "========================================"

# --- Step 0: build identity (AUD9-03) ---
Set-Location $ProjectRoot
$BuildCommit = (git rev-parse HEAD).Trim()
if (-not $BuildCommit) { throw "git rev-parse HEAD failed; cannot bake a build identity" }

# AUD10-02：默认拒绝脏工作树——构建上下文会包含未提交改动，而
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
$BackendImageRef  = "exampracticesystem-backend:$ImageTag"
$FrontendImageRef = "exampracticesystem-frontend:$ImageTag"
# Q140：离线包必须携带 Compose 实际运行的那个数据库镜像（含 pgvector），
# 不能固定导出没有 `vector` 扩展的 postgres:16-alpine。
# Q142：Compose 会读 `.env`，出包必须用**同一优先级**（进程环境 > .env > 缺省），
# 否则只设 `.env` 时会导出与 Compose 实际运行不同的镜像。
# Q142：以**最终 Compose 渲染**的 services.db.image 为准，不再手写解析 `.env`；
# Compose 负责空白/export/引号/插值/空进程覆盖与 override 文件，脚本不再另立语义。
$ComposeRender = docker compose config --format json 2>$null
if ($LASTEXITCODE -ne 0 -or -not $ComposeRender) {
    throw "FAIL-STOP: docker compose config failed; cannot determine the database image the target will run (Q142)"
}
$DatabaseImage = "$(($ComposeRender | ConvertFrom-Json).services.db.image)".Trim()
if (-not $DatabaseImage) {
    throw "FAIL-STOP: the Compose render has no services.db.image; set POSTGRES_IMAGE or fix docker-compose.yml (Q142)"
}

# 读取镜像内烧录的构建 commit（AUD10-02/AUD11-02：防陈旧镜像冒充新 HEAD）。
function Get-BakedCommit([string]$Image, [string]$CommitFile) {
    $value = docker run --rm --entrypoint /bin/sh $Image -c "cat $CommitFile"
    if ($LASTEXITCODE -ne 0) { return "" }
    return ("$value").Trim()
}

# AUD11-02：两个应用镜像都必须与 HEAD 绑定，否则"当前 backend + 陈旧 frontend"
# 的拼装包会带着正确 commit 通过所有门禁。
function Assert-ImageMatchesHead([string]$Role, [string]$Image, [string]$CommitFile) {
    $baked = Get-BakedCommit $Image $CommitFile
    if ($baked -ne $BuildCommit) {
        throw "$Role image $Image was baked for commit '$baked', not HEAD $BuildCommit; refusing to export a stale/wrong image (AUD10-02/AUD11-02)"
    }
    return $baked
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
    # AUD11-01/02：构建之后必须重新核验两个镜像的身份，不能只相信构建时传进去的参数。
    $null = Assert-ImageMatchesHead "backend" $BackendImageRef $BackendCommitFile
    $null = Assert-ImageMatchesHead "frontend" $FrontendImageRef $FrontendCommitFile
    Write-Host "      Build complete; backend and frontend identity re-verified against $BuildCommit."
} else {
    # AUD10-02/AUD11-02：-NoBuild 必须证明现有两个镜像都是 HEAD 的产物。
    $backendBaked = Assert-ImageMatchesHead "backend" $BackendImageRef $BackendCommitFile
    $null = Assert-ImageMatchesHead "frontend" $FrontendImageRef $FrontendCommitFile
    Write-Host "[2/5] Skipped build (-NoBuild; both image identities verified: $backendBaked)"
}

# --- Step 3: Verify and save Docker images ---
Write-Host "[3/5] Verifying and saving Docker images..."

# Q140：数据库镜像属于交付契约。先证明它存在，再 save——否则只会得到一个目标机
# 无法加载的包，而不是一个可诊断的失败。
$null = docker image inspect $DatabaseImage
if ($LASTEXITCODE -ne 0) {
    throw "database image '$DatabaseImage' is not available locally (POSTGRES_IMAGE); build it first: bash docker/pgvector-pg16-alpine/build.sh, or set POSTGRES_IMAGE to the image Compose runs"
}

# AUD9-02：backend 与 release-check 共用同一 tag，导出这一个镜像就覆盖两阶段。
# AUD11-02：frontend 必须导出 manifest 里记录的那个 tag，不能硬编码 :latest。
# Q140：数据库 tar 以 pgvector 镜像命名，替换旧版 postgres-16-alpine.tar。
$images = [ordered]@{
    "postgres-pgvector-16-alpine" = $DatabaseImage
    "exam-backend"                = $BackendImageRef
    "exam-frontend"               = $FrontendImageRef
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

# --- Manifest: versioned production schema (AUD11-02 / Q140) ---
$imageId = docker image inspect --format "{{.Id}}" $BackendImageRef
if ($LASTEXITCODE -ne 0) { throw "docker image inspect $BackendImageRef failed" }
$frontendImageId = docker image inspect --format "{{.Id}}" $FrontendImageRef
if ($LASTEXITCODE -ne 0) { throw "docker image inspect $FrontendImageRef failed" }
$databaseImageId = docker image inspect --format "{{.Id}}" $DatabaseImage
if ($LASTEXITCODE -ne 0) { throw "docker image inspect $DatabaseImage failed" }

# AUD11-02：只有"干净工作树 + 完整交付物集合"才是生产候选。缺源码归档的包
# 永远不能进生产车道，这里显式记录原因而不是留给下游猜测。
$productionBlockers = New-Object System.Collections.ArrayList
if ($WorktreeDirty) { [void]$productionBlockers.Add("worktree_dirty") }
if ($NoArchive) { [void]$productionBlockers.Add("no_source_archive") }
$productionCandidate = ($productionBlockers.Count -eq 0)

$manifest = [ordered]@{
    schema_version       = 2
    generated_at         = (Get-Date).ToUniversalTime().ToString("o")
    build_commit         = $BuildCommit
    worktree_dirty       = $WorktreeDirty
    production_candidate = $productionCandidate
    production_blockers  = @($productionBlockers)
    backend_image        = $BackendImageRef
    backend_image_id     = $imageId
    frontend_image       = $FrontendImageRef
    frontend_image_id    = $frontendImageId
    database_image       = $DatabaseImage
    database_image_id    = $databaseImageId
    frontend_build_commit = $BuildCommit
    artifacts            = [ordered]@{}
}
if (Test-Path $archiveFile) {
    $manifest.artifacts["exam-system-source.tar"] = (Get-FileHash $archiveFile -Algorithm SHA256).Hash
}
Get-ChildItem $OutputDir -Filter "*.tar" | Where-Object { $_.Name -ne "exam-system-source.tar" } | ForEach-Object {
    $manifest.artifacts[$_.Name] = (Get-FileHash $_.FullName -Algorithm SHA256).Hash
}
$manifestFile = Join-Path $OutputDir "manifest.json"
# 不带 BOM 写出：目标机的校验器虽然也能读 BOM，但干净的 UTF-8 更少意外。
$manifestJson = $manifest | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText($manifestFile, $manifestJson, [System.Text.UTF8Encoding]::new($false))
Write-Host "      Manifest: $manifestFile (production_candidate=$productionCandidate)"
if (-not $productionCandidate) {
    Write-Host "      WARNING: this package is NOT a production candidate (blockers: $($productionBlockers -join ', ')); the release runner will refuse it."
}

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
Write-Host "2. 目标机先核验包完整性（判定与导出机共用同一校验器）:"
Write-Host "   python scripts/verify_release_manifest.py $OutputDir\manifest.json"
Write-Host "3. 已有系统先使用目标机器当前 .env 做数据库备份；不要使用开发机 .env 覆盖它"
Write-Host "4. 加载镜像:"
Get-ChildItem $OutputDir -Filter "*.tar" | Where-Object { $_.Name -ne "exam-system-source.tar" } | ForEach-Object {
    Write-Host "   docker load -i $OutputDir\$($_.Name)"
}
Write-Host "5. 在原 Compose 项目目录更新源码（保留原 .env、项目名和 pgdata 卷）:"
Write-Host "   tar xf $OutputDir\exam-system-source.tar"
Write-Host "6. 用 scripts/release.ps1（Windows）/ scripts/release.sh（Linux）执行发布编排;"
Write-Host "   目标机禁止构建镜像：runner 只接受 manifest 指定的、已 load 且 image ID 匹配的镜像。"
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
Write-Host "   # Q140：数据库镜像随包交付（pgvector）；.env 若覆盖 POSTGRES_IMAGE 必须与 manifest 的 database_image 一致"
Write-Host "   docker load -i `"`$PACKAGE_DIR/postgres-pgvector-16-alpine.tar`""
Write-Host "   docker load -i `"`$PACKAGE_DIR/exam-backend.tar`""
Write-Host "   docker load -i `"`$PACKAGE_DIR/exam-frontend.tar`""
Write-Host "   tar -xf `"`$PACKAGE_DIR/exam-system-source.tar`" -C `"`$PROJECT_DIR`""
Write-Host "   cd `"`$PROJECT_DIR`" && docker compose config --quiet"
Write-Host "   # 用 scripts/release.sh 执行 fail-stop 发布编排（含 release-check 两阶段）"
Write-Host "   docker compose ps && docker compose logs --tail=100 backend"
Write-Host "   Ubuntu 已有实例禁止 restore.sh、down -v、删除 pgdata 卷或 --volumes 清理。"
