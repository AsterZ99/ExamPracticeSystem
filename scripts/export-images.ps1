<#
.SYNOPSIS
    导出 Docker 镜像+源码归档，供内网迁移使用。
    在有网络的机器上运行，生成三份 tar（postgres + backend + frontend）+ 源码归档到 migration_package/。
    数据库备份请使用 scripts/backup.ps1 单独执行。
.DESCRIPTION
    迁移包不包含真实 .env，也不包含数据库数据。已有内网实例升级时，必须保留目标机器原有的 .env、Compose 项目名和 pgdata 数据卷。
    该脚本只导出应用镜像和源码，绝不会执行 docker compose down -v 或删除数据库卷。
.PARAMETER NoBuild
    跳过 docker compose build（使用已有镜像）
.PARAMETER NoArchive
    跳过 git archive 源码导出
.EXAMPLE
    .\scripts\export-images.ps1              # 完整流程：build → save → archive
    .\scripts\export-images.ps1 -NoBuild     # 跳过 build（镜像已存在）
    .\scripts\export-images.ps1 -NoArchive   # 跳过源码打包
#>

param(
    [switch]$NoBuild,
    [switch]$NoArchive
)

$ErrorActionPreference = "Stop"
$Start = Get-Date

$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$OutputDir   = Join-Path $ProjectRoot "migration_package"

Write-Host "========================================"
Write-Host " Exam Practice System - Export Images   "
Write-Host "========================================"

# --- Step 1: Create output directory ---
if (Test-Path $OutputDir) {
    Remove-Item -Recurse -Force $OutputDir
}
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
Write-Host "[1/3] Output directory: $OutputDir"

# --- Step 2: Build images (unless --NoBuild) ---
if (-not $NoBuild) {
    Write-Host "[2/3] Building Docker images..."
    docker compose build
    if ($LASTEXITCODE -ne 0) { throw "docker compose build failed" }
    Write-Host "      Build complete."
} else {
    Write-Host "[2/3] Skipped build (--NoBuild)"
}

# --- Step 3: Save Docker images ---
Write-Host "[3/3] Saving Docker images..."

$images = @{
    "postgres-16-alpine" = "postgres:16-alpine"
    "exam-backend"       = "exampracticesystem-backend:latest"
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
if (-not $NoArchive) {
    Write-Host "[4/5] Exporting source code archive..."
    Set-Location $ProjectRoot
    $archiveFile = Join-Path $OutputDir "exam-system-source.tar"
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
Write-Host "1. 拷贝整个 $OutputDir 目录到内网机器"
Write-Host "2. 已有系统先使用目标机器当前 .env 做数据库备份；不要使用开发机 .env 覆盖它"
Write-Host "3. 加载镜像:"
Get-ChildItem $OutputDir -Filter "*.tar" | Where-Object { $_.Name -ne "exam-system-source.tar" } | ForEach-Object {
    Write-Host "   docker load -i $OutputDir\$($_.Name)"
}
Write-Host "4. 在原 Compose 项目目录更新源码（保留原 .env、项目名和 pgdata 卷）:"
Write-Host "   tar xf $OutputDir\exam-system-source.tar"
Write-Host "5. 启动/更新应用（增量执行 Alembic 迁移，不删除数据库）:"
Write-Host "   docker compose up -d --no-build"
Write-Host "6. 仅在新部署或明确恢复场景使用数据库备份:"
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
Write-Host "   docker compose up -d --no-build"
Write-Host "   docker compose ps && docker compose logs --tail=100 backend"
Write-Host "   Ubuntu 已有实例禁止 restore.sh、down -v、删除 pgdata 卷或 --volumes 清理。"
