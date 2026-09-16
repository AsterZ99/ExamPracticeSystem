<#
.SYNOPSIS
    离线包级演练门禁（AUD10-02 / AC-R10-04）：直接消费 export-images.ps1 产出的
    migration_package（manifest.json + exam-backend.tar），不走本机 latest 缓存：
    manifest 结构/worktree_dirty/SHA-256 全量校验 → 移除本机目标 tag（模拟目标机
    没有该镜像）→ docker load 真实 tar → 断言镜像 ID 与镜像内 baked commit 与
    manifest 一致 → 临时 Compose 项目 `run --pull never` 执行 release_check --help。
    全程禁止 build/pull；任何一步失败即停（exit 非 0）。
.DESCRIPTION
    与上一版（AUD9-02）的区别：本版不再把本机 latest 另存一个演练 tag——那只能
    证明 Docker save/load 基本可用，不能证明交付目录里的 tar、manifest、源码归档
    与镜像身份一致。本版演练对象就是交付包本身。
.PARAMETER PackageDir
    迁移包目录（默认 <项目>/migration_package，须先运行 export-images.ps1）
#>

param(
    [string]$PackageDir = ""
)

$ErrorActionPreference = "Stop"
$Start = Get-Date
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ProjectRoot

if (-not $PackageDir) { $PackageDir = Join-Path $ProjectRoot "migration_package" }
$ManifestPath = Join-Path $PackageDir "manifest.json"
$WorkDir = Join-Path $ProjectRoot "release-reports\pkg-verify"
$ImageTag = if ($env:RELEASE_IMAGE_TAG) { $env:RELEASE_IMAGE_TAG } else { "latest" }
$TargetTag = "exampracticesystem-backend:$ImageTag"

function Assert-LastExit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { Write-Host "[pkg-verify] FAIL-STOP at '$Step'"; exit 1 }
}

Write-Host "========================================="
Write-Host " Release package verification (AUD10-02) "
Write-Host "========================================="

# --- 1. manifest 强制校验：结构、worktree_dirty、全部 artifact SHA-256 ---
Write-Host "[1/5] validating $ManifestPath (structure + SHA-256 of every artifact)"
if (-not (Test-Path $ManifestPath)) {
    Write-Host "[pkg-verify] FAIL-STOP: no migration package found; run scripts/export-images.ps1 first"
    exit 1
}
# Windows 的 python 可能是 Store 空壳 stub（静默退出 1）；优先用项目 venv。
$validator = Join-Path $ProjectRoot "scripts\verify_release_manifest.py"
$PythonExe = $null
$PythonArgs = @()
$venvPython = Join-Path $ProjectRoot "backend\.venv\Scripts\python.exe"
if (Test-Path $venvPython) {
    $PythonExe = $venvPython
} else {
    $pyExe = Get-Command py -ErrorAction SilentlyContinue
    if ($pyExe) { $PythonExe = $pyExe.Source; $PythonArgs = @("-3") }
    else {
        $plain = Get-Command python -ErrorAction SilentlyContinue
        if ($plain) { $PythonExe = $plain.Source }
    }
}
if (-not $PythonExe) {
    Write-Host "[pkg-verify] FAIL-STOP: no python interpreter found for manifest validation"
    exit 1
}
& $PythonExe @PythonArgs $validator $ManifestPath
Assert-LastExit "manifest validation (structure/worktree_dirty/SHA-256)"
$manifest = Get-Content $ManifestPath -Raw | ConvertFrom-Json
if (-not $manifest.backend_image_id) {
    Write-Host "[pkg-verify] FAIL-STOP: manifest has no backend_image_id"
    exit 1
}
$backendTar = Join-Path $PackageDir "exam-backend.tar"
if (-not (Test-Path $backendTar)) {
    Write-Host "[pkg-verify] FAIL-STOP: $backendTar missing"
    exit 1
}

# --- 2. 移除本机目标 tag（模拟目标机没有该镜像；untag 不影响运行中的容器，
#        演练失败时用交付包里的 tar 重新 load 即可恢复） ---
$null = docker image inspect $TargetTag
if ($LASTEXITCODE -eq 0) {
    Write-Host "[2/5] removing local tag $TargetTag (simulate a machine without the image)"
    docker rmi $TargetTag | Out-Null
    Assert-LastExit "rmi $TargetTag"
} else {
    Write-Host "[2/5] $TargetTag not present locally (nothing to remove)"
}

# --- 3. load 真实交付 tar，并断言镜像身份与 manifest 一致 ---
Write-Host "[3/5] docker load (real package tar)"
docker load -i $backendTar
Assert-LastExit "docker load exam-backend.tar"
$imageId = docker image inspect --format "{{.Id}}" $TargetTag
Assert-LastExit "image inspect after load"
if ($imageId.Trim() -ne $manifest.backend_image_id) {
    Write-Host "[pkg-verify] FAIL-STOP: loaded image id $imageId != manifest backend_image_id $($manifest.backend_image_id)"
    exit 1
}
$baked = docker run --rm --entrypoint /bin/sh $TargetTag -c "cat /app/release_build_commit.txt"
Assert-LastExit "read baked commit from loaded image"
if ("$baked".Trim() -ne $manifest.build_commit) {
    Write-Host "[pkg-verify] FAIL-STOP: baked commit '$baked' != manifest build_commit $($manifest.build_commit)"
    exit 1
}
Write-Host "      image identity verified: id=$($manifest.backend_image_id) commit=$($manifest.build_commit)"

# --- 4. 临时 Compose 项目：run --pull never 执行 release_check --help ---
# compose v2 的 run 没有 --no-build 标志；"禁止现场构建"由 --pull never +
# 镜像已 load + 临时目录无构建上下文共同保证。
Write-Host "[4/5] temporary compose project + run --pull never release-check --help"
$compose = @"
services:
  release-check:
    image: $TargetTag
    profiles:
      - release-tools
    environment:
      DATABASE_URL: postgresql://postgres:placeholder@localhost:5432/pkg_verify
      SECRET_KEY: pkg-verify-only-secret-key-0123456789abcdef
      ADMIN_PASSWORD: pkg-verify-only-password
    command: ["uv", "run", "python", "scripts/release_check.py", "--help"]
"@
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
$compose | Out-File -Encoding utf8 (Join-Path $WorkDir "docker-compose.yml")
$env:COMPOSE_PROJECT_NAME = "release_pkg_verify"
Push-Location $WorkDir
try {
    docker compose --profile release-tools run --rm --no-deps --pull never release-check
    Assert-LastExit "compose run --pull never release-check --help"
} finally {
    Pop-Location
    Remove-Item Env:COMPOSE_PROJECT_NAME -ErrorAction SilentlyContinue
}

$Elapsed = (Get-Date) - $Start
Write-Host ""
Write-Host "[pkg-verify] PASSED in $($Elapsed.TotalSeconds.ToString('F1'))s: real package tar -> load -> identity match -> run --pull never works end to end"
exit 0
