<#
.SYNOPSIS
    导出 Docker 镜像+源码归档，供内网迁移使用。
    在有网络的机器上运行，生成三份 tar（postgres + backend + frontend）+ 源码归档到 migration_package/。
    数据库备份请使用 scripts/backup.ps1 单独执行。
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
    Write-Host "[4/4] Exporting source code archive..."
    Set-Location $ProjectRoot
    $archiveFile = Join-Path $OutputDir "exam-system-source.tar"
    git archive --format=tar --output=$archiveFile HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
    Write-Host "      Saved: $archiveFile ($((Get-Item $archiveFile).Length / 1KB -as [int]) KB)"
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
Write-Host "1. 拷贝整个 $OutputDir 目录到内网机器"
Write-Host "2. 加载镜像:"
Get-ChildItem $OutputDir -Filter "*.tar" | Where-Object { $_.Name -ne "exam-system-source.tar" } | ForEach-Object {
    Write-Host "   docker load -i $OutputDir\$($_.Name)"
}
Write-Host "3. 解压源码:"
Write-Host "   tar xf $OutputDir\exam-system-source.tar"
Write-Host "4. 启动:"
Write-Host "   docker compose up -d"
Write-Host "5. (可选) 恢复数据库:"
Write-Host "   .\scripts\restore.ps1 -InputPath backup_*.sql"
