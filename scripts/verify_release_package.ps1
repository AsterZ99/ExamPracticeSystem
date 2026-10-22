<#
.SYNOPSIS
    离线包级演练门禁（AUD10-02/AUD11-02 / AC-R10-04、AC-R11-04）：直接消费
    export-images.ps1 产出的 migration_package，不走本机 latest 缓存：
    共享校验器判定 manifest（schema/required artifacts/SHA-256/三镜像身份）
    → 移除本机目标 tag（模拟目标机没有这些镜像）→ docker load 真实 backend、
    frontend 与 pgvector 数据库 tar → 断言三个镜像的 ID、两份应用镜像内
    baked commit 与 manifest 一致 → 确认 frontend 确实带构建好的页面 →
    临时 Compose 项目 `run --pull never` 执行 release_check --help。
    全程禁止构建/拉取；任何一步失败即停。
.DESCRIPTION
    与上一版的区别：本版不再只 load backend。AUD11-02 指出"当前 backend +
    陈旧 frontend"的拼装包可以带着正确 commit 通过所有门禁，因此 drill 必须
    实际加载并核验 frontend tar 的镜像身份，才谈得上 AC-R11-04。
    Q140：数据库镜像同样必须来自包内 tar 且 ID 与 manifest 的
    `database_image_id` 一致——旧包只有原版 postgres:16-alpine，缺 vector 扩展。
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
$FrontendCommitFile = "/usr/share/nginx/html/release_build_commit.txt"

function Assert-LastExit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { Write-Host "[pkg-verify] FAIL-STOP at '$Step'"; exit 1 }
}

function Fail([string]$Message) {
    Write-Host "[pkg-verify] FAIL-STOP: $Message"
    exit 1
}

# Windows 的 python 可能是 Store 空壳 stub（静默退出 1）；逐个候选真实执行探针。
function Get-PythonInterpreter {
    $candidates = New-Object System.Collections.ArrayList
    $venvPython = Join-Path $ProjectRoot "backend\.venv\Scripts\python.exe"
    if (Test-Path $venvPython) { [void]$candidates.Add(@{ Exe = $venvPython; Prefix = @() }) }
    [void]$candidates.Add(@{ Exe = "py"; Prefix = @("-3") })
    [void]$candidates.Add(@{ Exe = "python"; Prefix = @() })
    foreach ($candidate in $candidates) {
        $exe = $candidate.Exe
        if (-not (Test-Path $exe) -and -not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        $previousEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $probe = & $exe @($candidate.Prefix + @("-c", "print('RELEASE_PY_OK')")) 2>$null
        } catch {
            $probe = $null
        } finally {
            $ErrorActionPreference = $previousEap
        }
        if ($LASTEXITCODE -eq 0 -and ("$probe").Trim() -eq "RELEASE_PY_OK") { return $candidate }
    }
    Fail "no working Python 3 interpreter found for manifest validation (AUD11-04)"
}

Write-Host "========================================="
Write-Host " Release package verification (AUD11-02) "
Write-Host "========================================="

# --- 1. manifest 强制校验（共享校验器：schema/required artifacts/SHA-256/三镜像身份） ---
Write-Host "[1/6] validating $ManifestPath with the shared manifest validator"
if (-not (Test-Path $ManifestPath)) {
    Fail "no migration package found at $ManifestPath; run scripts/export-images.ps1 first"
}
$python = Get-PythonInterpreter
$validator = Join-Path $ProjectRoot "scripts\verify_release_manifest.py"
& $python.Exe @($python.Prefix + @($validator, $ManifestPath))
Assert-LastExit "manifest validation (schema/required artifacts/SHA-256/image identity)"

$manifest = Get-Content $ManifestPath -Raw | ConvertFrom-Json
$BackendTar = Join-Path $PackageDir "exam-backend.tar"
$FrontendTar = Join-Path $PackageDir "exam-frontend.tar"
$DatabaseTar = Join-Path $PackageDir "postgres-pgvector-16-alpine.tar"
foreach ($tar in @($BackendTar, $FrontendTar, $DatabaseTar)) {
    if (-not (Test-Path $tar)) { Fail "$tar missing" }
}
$BackendTag = $manifest.backend_image
$FrontendTag = $manifest.frontend_image
$DatabaseTag = $manifest.database_image

# --- 2. 移除本机目标 tag（模拟目标机没有该镜像；untag 不影响运行中的容器，
#        演练失败时用交付包里的 tar 重新 load 即可恢复） ---
foreach ($tag in @($BackendTag, $FrontendTag, $DatabaseTag)) {
    $null = docker image inspect $tag
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[2/6] removing local tag $tag (simulate a machine without the image)"
        docker rmi $tag | Out-Null
        Assert-LastExit "rmi $tag"
    } else {
        Write-Host "[2/6] $tag not present locally (nothing to remove)"
    }
}

# --- 3. load 真实交付 tar（AUD11-02 + Q140：三份镜像都必须实际消费） ---
Write-Host "[3/6] docker load backend + frontend + database package tars"
foreach ($tar in @($BackendTar, $FrontendTar, $DatabaseTar)) {
    docker load -i $tar
    Assert-LastExit "docker load $(Split-Path -Leaf $tar)"
}

# --- 4. 断言三个镜像的身份与 manifest 一致 ---
Write-Host "[4/6] asserting image identity against the manifest"
$backendId = (docker image inspect --format "{{.Id}}" $BackendTag)
Assert-LastExit "image inspect backend after load"
if ($backendId.Trim() -ne $manifest.backend_image_id) {
    Fail "loaded backend image id $($backendId.Trim()) != manifest backend_image_id $($manifest.backend_image_id)"
}
$frontendId = (docker image inspect --format "{{.Id}}" $FrontendTag)
Assert-LastExit "image inspect frontend after load"
if ($frontendId.Trim() -ne $manifest.frontend_image_id) {
    Fail "loaded frontend image id $($frontendId.Trim()) != manifest frontend_image_id $($manifest.frontend_image_id)"
}
# Q140：包内数据库镜像必须是 manifest 记录的那个，不能是原版 postgres:16-alpine。
$databaseId = (docker image inspect --format "{{.Id}}" $DatabaseTag)
Assert-LastExit "image inspect database after load"
if ($databaseId.Trim() -ne $manifest.database_image_id) {
    Fail "loaded database image id $($databaseId.Trim()) != manifest database_image_id $($manifest.database_image_id)"
}
$backendBaked = docker run --rm --entrypoint /bin/sh $BackendTag -c "cat /app/release_build_commit.txt"
Assert-LastExit "read backend baked commit from loaded image"
if ("$backendBaked".Trim() -ne $manifest.build_commit) {
    Fail "backend baked commit '$backendBaked' != manifest build_commit $($manifest.build_commit)"
}
$frontendBaked = docker run --rm --entrypoint /bin/sh $FrontendTag -c "cat $FrontendCommitFile"
Assert-LastExit "read frontend baked commit from loaded image"
if ("$frontendBaked".Trim() -ne $manifest.frontend_build_commit) {
    Fail "frontend baked commit '$frontendBaked' != manifest frontend_build_commit $($manifest.frontend_build_commit)"
}
Write-Host "      backend  id=$($manifest.backend_image_id) commit=$($manifest.build_commit)"
Write-Host "      frontend id=$($manifest.frontend_image_id) commit=$($manifest.frontend_build_commit)"
Write-Host "      database id=$($manifest.database_image_id) ($DatabaseTag)"

# --- 5. frontend 必须真的带着构建好的页面（防止空壳 nginx 镜像冒充交付物） ---
Write-Host "[5/6] verifying the frontend image serves a built index.html"
docker run --rm --entrypoint /bin/sh $FrontendTag -c "test -s /usr/share/nginx/html/index.html"
Assert-LastExit "frontend index.html presence check"

# --- 6. 临时 Compose 项目：run --pull never 执行 release_check --help ---
# compose v2 的 run 没有 --no-build 标志；"禁止现场构建"由 --pull never +
# 镜像已 load + 临时目录没有构建上下文三者共同保证。
Write-Host "[6/6] temporary compose project + run --pull never release-check --help"
$compose = @"
services:
  release-check:
    image: $BackendTag
    profiles:
      - release-tools
    environment:
      DATABASE_URL: postgresql://postgres:placeholder@localhost:5432/pkg_verify
      SECRET_KEY: pkg-verify-only-secret-key-0123456789abcdef
      ADMIN_PASSWORD: pkg-verify-only-password
      RELEASE_BUILD_COMMIT: $($manifest.build_commit)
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
Write-Host "[pkg-verify] PASSED in $($Elapsed.TotalSeconds.ToString('F1'))s: real backend+frontend+database tars -> load -> identity match -> run --pull never works end to end"
exit 0
