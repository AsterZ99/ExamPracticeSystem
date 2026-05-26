<#
.SYNOPSIS
    导出 Docker 镜像供内网迁移使用。
    在有网络的机器上运行，将镜像导出为 tar 文件。
#>

$DIR = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "[1/3] Exporting postgres:16-alpine (skip if already done)..."
$pgTar = Join-Path $DIR "postgres-16-alpine.tar"
if (-not (Test-Path $pgTar)) {
    docker save -o $pgTar postgres:16-alpine
    Write-Host "  -> saved: $pgTar"
} else {
    Write-Host "  -> already exists, skip"
}

Write-Host "[2/3] Building project images..."
Set-Location (Join-Path $DIR "..")
docker compose build

Write-Host "[3/3] Exporting project images..."
$feTar = Join-Path $DIR "exam-frontend.tar"
$beTar = Join-Path $DIR "exam-backend.tar"
docker save -o $feTar exampracticesystem-frontend:latest
docker save -o $beTar exampracticesystem-backend:latest
Write-Host "  -> saved: $feTar"
Write-Host "  -> saved: $beTar"

Write-Host ""
Write-Host "Done. Copy these 3 tar files + the source archive to the target machine:"
Write-Host "  $pgTar"
Write-Host "  $feTar"
Write-Host "  $beTar"
Write-Host ""
Write-Host "Then on the intranet machine run:"
Write-Host "  docker load -i postgres-16-alpine.tar"
Write-Host "  docker load -i exam-frontend.tar"
Write-Host "  docker load -i exam-backend.tar"
Write-Host "  docker compose up -d --no-build"
