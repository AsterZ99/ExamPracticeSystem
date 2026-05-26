param(
    [string]$OutputDir = (Join-Path (Get-Location) "migration_package"),
    [switch]$NoBuild,
    [switch]$NoArchive,
    [switch]$NoBackup
)

$ErrorActionPreference = "Stop"
$Start = Get-Date

Write-Host "========================================"
Write-Host " Exam Practice System - Migration Package"
Write-Host "========================================"

# --- Step 1: Ensure output dir ---
if (Test-Path $OutputDir) {
    Write-Host "[WARN] Output dir exists: $OutputDir"
    $choice = Read-Host "Overwrite? (y/N)"
    if ($choice -ne "y" -and $choice -ne "Y") {
        Write-Host "Aborted."
        exit 1
    }
    Remove-Item -Recurse -Force $OutputDir
}
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
Write-Host "[1/5] Output directory: $OutputDir"

# --- Step 2: Backup database ---
if (-not $NoBackup) {
    Write-Host "[2/5] Backing up database..."
    $backupFile = Join-Path $OutputDir "backup_$(Get-Date -Format 'yyyyMMdd_HHmmss').sql"
    $env:PGPASSWORD = "postgres"
    docker compose exec -T db pg_dump --clean -U postgres exam_system > $backupFile
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }
    Write-Host "      Saved: $backupFile ($((Get-Item $backupFile).Length) bytes)"
}

# --- Step 3: Build images (unless --NoBuild) ---
if (-not $NoBuild) {
    Write-Host "[3/5] Building Docker images..."
    docker compose build
    if ($LASTEXITCODE -ne 0) { throw "docker compose build failed" }
    Write-Host "      Build complete."
}

# --- Step 4: Save Docker images ---
Write-Host "[4/5] Saving Docker images..."

$images = @{
    "postgres"   = "postgres:16-alpine"
    "backend"    = "exampracticesystem-backend:latest"
    "frontend"   = "exampracticesystem-frontend:latest"
}

foreach ($name in $images.Keys) {
    $tag = $images[$name]
    $tarFile = Join-Path $OutputDir "image_${name}.tar"
    Write-Host "      Saving $tag -> $tarFile ..."
    docker save $tag -o $tarFile
    if ($LASTEXITCODE -ne 0) { throw "docker save $tag failed" }
    $size = (Get-Item $tarFile).Length
    Write-Host "        Done ($([math]::Round($size / 1MB, 1)) MB)"
}

# --- Step 5: Export source archive ---
if (-not $NoArchive) {
    Write-Host "[5/5] Exporting source code archive..."
    $archiveFile = Join-Path $OutputDir "exam-system-source.tar"
    git archive --format=tar --output=$archiveFile HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
    Write-Host "      Saved: $archiveFile ($((Get-Item $archiveFile).Length) bytes)"
}

# --- Summary ---
$Elapsed = (Get-Date) - $Start
Write-Host ""
Write-Host "========================================"
Write-Host " Migration Package Generated"
Write-Host "   Location: $OutputDir"
Write-Host "   Contents:"
Get-ChildItem $OutputDir | ForEach-Object {
    Write-Host "     $($_.Name) ($([math]::Round($_.Length / 1MB, 1)) MB)"
}
$totalMB = [math]::Round((Get-ChildItem $OutputDir | Measure-Object -Property Length -Sum).Sum / 1MB, 1)
Write-Host "   Total: $totalMB MB"
Write-Host "   Elapsed: $($Elapsed.TotalSeconds.ToString('F1'))s"
Write-Host "========================================"

# --- Print instructions ---
Write-Host ""
Write-Host "--- 内网迁移步骤 ---"
Write-Host "1. 拷贝整个 $OutputDir 目录到内网机器"
Write-Host "2. 加载镜像:"
Write-Host "   docker load -i $OutputDir\image_postgres.tar"
Write-Host "   docker load -i $OutputDir\image_backend.tar"
Write-Host "   docker load -i $OutputDir\image_frontend.tar"
Write-Host "3. 解压源码:"
Write-Host "   tar xf $OutputDir\exam-system-source.tar"
Write-Host "4. 启动:"
Write-Host "   docker compose up -d"
Write-Host "5. (可选) 恢复数据库:"
Write-Host "   .\scripts\restore.ps1 -InputPath backup_*.sql"
Write-Host ""
