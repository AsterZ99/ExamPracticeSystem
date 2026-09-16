<#
.SYNOPSIS
    离线包级演练门禁（AUD9-02 / AC-R9-03）：
    save tar → 删除本地 tag → load tar → 临时 Compose 项目 `run --no-build` 执行 release_check --help。
    全程禁止 build/pull；任何一步失败即停（exit 非 0）。
.DESCRIPTION
    使用隔离 tag（exampracticesystem-backend:pkg-verify）作为演练对象，不影响
    运行中的 backend 镜像。链路覆盖审计点名的缺口：export 的 tar 真的能被
    目标机 load 后以 --no-build 运行 release-check，而不是现场构建。
#>

$ErrorActionPreference = "Stop"
$Start = Get-Date
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ProjectRoot

$VerifyTag = "exampracticesystem-backend:pkg-verify"
$SourceTag = "exampracticesystem-backend:latest"
$WorkDir = Join-Path $ProjectRoot "release-reports\pkg-verify"

function Assert-LastExit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { Write-Host "[pkg-verify] FAIL-STOP at '$Step'" ; exit 1 }
}

Write-Host "========================================="
Write-Host " Release package verification (AUD9-02)  "
Write-Host "========================================="

# --- 0. 清理旧的演练现场 ---
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
# PS 5.1 坑：ErrorActionPreference=Stop 时 native stderr 经 2>&1/2>$null 重定向
# 会被当作终止错误。因此只做存在性检查，存在才删除；不存在时 inspect 的
# stderr 正常打印（不影响流程）。
$null = docker image inspect $VerifyTag
if ($LASTEXITCODE -eq 0) {
    docker rmi $VerifyTag | Out-Null
    Assert-LastExit "pre-clean rmi"
}

# --- 1. 打隔离 tag 并 save 该 tag（save 的必须是演练 tag 本身，否则 load
#        恢复的是源 tag，链路验证失真——首次演练即抓到此 bug） ---
Write-Host "[1/5] docker tag $SourceTag -> $VerifyTag; docker save -> pkg-verify.tar"
docker tag $SourceTag $VerifyTag
Assert-LastExit "docker tag"
docker save $VerifyTag -o (Join-Path $WorkDir "pkg-verify.tar")
Assert-LastExit "docker save"

# --- 2. 删除本地 tag（模拟目标机没有该镜像） ---
Write-Host "[2/5] docker rmi $VerifyTag (simulate a machine without the image)"
docker rmi $VerifyTag
Assert-LastExit "docker rmi (pre-load removal)"

# --- 3. load（模拟目标机 docker load） ---
Write-Host "[3/5] docker load pkg-verify.tar"
docker load -i (Join-Path $WorkDir "pkg-verify.tar")
Assert-LastExit "docker load"

# --- 4. 临时 Compose 项目：run --pull never 执行 release_check --help ---
# 注意 compose v2 的 run 没有 --no-build 标志；"禁止现场构建"由
# --pull never（绝不拉取）+ 镜像已 load（run 只会复用）共同保证，
# 且临时目录没有任何构建上下文。
Write-Host "[4/5] temporary compose project + run --pull never release-check --help"
$compose = @"
services:
  release-check:
    image: $VerifyTag
    profiles:
      - release-tools
    environment:
      DATABASE_URL: postgresql://postgres:placeholder@localhost:5432/pkg_verify
      SECRET_KEY: pkg-verify-only-secret-key-0123456789abcdef
      ADMIN_PASSWORD: pkg-verify-only-password
    command: ["uv", "run", "python", "scripts/release_check.py", "--help"]
"@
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

# --- 5. 清理 ---
Write-Host "[5/5] cleanup verify tag"
docker rmi $VerifyTag | Out-Null
Assert-LastExit "docker rmi (cleanup)"

$Elapsed = (Get-Date) - $Start
Write-Host ""
Write-Host "[pkg-verify] PASSED in $($Elapsed.TotalSeconds.ToString('F1'))s: tar load -> run --pull never works end to end"
exit 0
