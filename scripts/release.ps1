<#
.SYNOPSIS
    内网目标机一键发布编排（AUD9-02/03、AUD10-01/02/03、AUD11-01/02/03）：
    manifest 校验 → 镜像身份核验 → 备份 → database phase → 启动只绑回环的
    backend → service phase → 打开 backend/frontend。任一步非零退出立即停止。
.DESCRIPTION
    机器级失败即停：每个 docker/脚本步骤后立即检查退出码，非零 throw，
    不依赖 $ErrorActionPreference 对原生命令的默认行为（它不会把非零退出码变成异常）。

    AUD11-01（P0）：**生产车道永不 build**。本入口只接受 manifest 指定的、已经
    docker load 的不可变镜像：image ID 与镜像内 baked commit 必须同时等于
    manifest 记录，之后全程 --no-build / --pull never。旧版本会先验证旧镜像、
    再用目标机当前源码调用 compose 的构建子命令覆盖同一 tag——那等于把 manifest
    commit 主动烧进任意工作树，release_check 的写前身份 guard 因此形同虚设。
    开发构建不属于本入口；构建侧门禁见 scripts/verify_release_image.py。

    AUD11-02（P1）：包身份判定收敛到 scripts/verify_release_manifest.py 这一个
    版本化校验器（schema_version=2、固定 required artifacts、production
    candidate、路径安全、backend+frontend 双镜像 ID/commit）。Windows 与 Linux
    runner 不再各自维护一份宽松的内联实现。manifest 里的镜像引用还会被解析成
    RELEASE_IMAGE_TAG 交给 compose，保证"被验证的镜像"就是"实际运行的镜像"。

    Q140（P1）：Schema v2 还要求数据库镜像引用/ID 与
    `postgres-pgvector-16-alpine.tar` 制品，旧的 Schema v1 包会被共享校验器拒绝。
    本入口的流程语义不变（manifest 校验 → 停机 → 备份 → database phase →
    只读探针 → 切流）；数据库镜像由目标机在发布前 `docker load` 包内 tar 提供，
    Compose 的 `POSTGRES_IMAGE` 必须指向 manifest 记录的 `database_image`。

    AUD11-03（P1）：流量门禁。service 分支无条件先停 frontend；探针用的 backend
    以 BACKEND_BIND_HOST=127.0.0.1 启动，宿主/LAN 的 API 端口在验收通过前不可达；
    验收通过后才用默认绑定重建 backend 并启动 frontend。

    用法（在原 Compose 项目目录、迁移包已解包且镜像已 load 后）:
        .\scripts\release.ps1                               # 全流程（只 load，不 build）
        .\scripts\release.ps1 -Phase service                # 只重跑 service 阶段
        .\scripts\release.ps1 -PackageDir D:\pkg\migration_package
        .\scripts\release.ps1 -ReportDir D:\reports
#>

param(
    [ValidateSet("all", "database", "service")]
    [string]$Phase = "all",
    [string]$PackageDir = "",
    [string]$ManifestPath = "",
    [string]$BuildCommit = "",
    [string]$ReportDir = "",
    # Q145：升级起点。默认 014；显式传入时 release_check 会与库内实际版本精确比对。
    [string]$ExpectRevision = "014"
)

$ErrorActionPreference = "Stop"

# Q150：与 bash 侧一致，起点只接受 Alembic 版本号字符，避免可疑值先停机备份再被拒。
if ($ExpectRevision -notmatch '^[0-9A-Za-z_.]+$') {
    Write-Host "FAIL-STOP: invalid -ExpectRevision '$ExpectRevision' (expected an Alembic revision id)" -ForegroundColor Red
    exit 2
}
$Start = Get-Date
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ProjectRoot

# 镜像内烧录的构建身份文件（AUD11-02：两个应用镜像都要能被独立核验）。
$BackendCommitFile = "/app/release_build_commit.txt"
$FrontendCommitFile = "/usr/share/nginx/html/release_build_commit.txt"
$BackendRepoPrefix = "exampracticesystem-backend:"
$FrontendRepoPrefix = "exampracticesystem-frontend:"

function Assert-LastExit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "FAIL-STOP at step '$Step' (exit code $LASTEXITCODE)" }
}

# AUD11-04：Windows 上 PATH 里的 `python` 常常是 Microsoft Store 空壳（静默
# exit 1、没有任何输出），直接调用只会得到一个无法诊断的失败。逐个候选真实
# 执行一次探针，只有打印出令牌的才算可用；都不行就明确拒绝并指向 Linux runner。
# 返回 @{ Exe = <路径或命令名>; Prefix = @(<前置参数>) }。
function Get-PythonInterpreter {
    $candidates = New-Object System.Collections.ArrayList
    $venvPython = Join-Path $ProjectRoot "backend\.venv\Scripts\python.exe"
    if (Test-Path $venvPython) { [void]$candidates.Add(@{ Exe = $venvPython; Prefix = @() }) }
    [void]$candidates.Add(@{ Exe = "py"; Prefix = @("-3") })
    [void]$candidates.Add(@{ Exe = "python"; Prefix = @() })
    foreach ($candidate in $candidates) {
        $exe = $candidate.Exe
        if (-not (Test-Path $exe) -and -not (Get-Command $exe -ErrorAction SilentlyContinue)) {
            continue
        }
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
    throw "FAIL-STOP: no working Python 3 interpreter found (tried backend\.venv\Scripts\python.exe, py -3, python); run scripts/release.sh on a Linux host instead (AUD11-04)"
}

# 读取镜像内烧录的构建 commit（AUD10-01/02；AUD11-02 扩展到 frontend）。
function Get-BakedCommit([string]$Image, [string]$CommitFile) {
    $value = docker run --rm --entrypoint /bin/sh $Image -c "cat $CommitFile"
    if ($LASTEXITCODE -ne 0) { return "" }
    return ("$value").Trim()
}

# AUD11-01：镜像必须已 load，且 image ID 与 baked commit 都对上 manifest。
# image ID 比对是这里的核心——仅有 baked commit 无法证明镜像内容来自这个 commit。
function Assert-ImageIdentity([string]$Role, [string]$Image, [string]$ExpectedId, [string]$CommitFile) {
    $null = docker image inspect $Image
    if ($LASTEXITCODE -ne 0) {
        throw "FAIL-STOP: $Role image $Image is not loaded; the production lane never builds - docker load the package tar first (AUD11-01)"
    }
    $actualId = (docker image inspect --format "{{.Id}}" $Image)
    Assert-LastExit "docker image inspect --format {{.Id}} $Image"
    if ($actualId.Trim() -ne $ExpectedId) {
        throw "FAIL-STOP: $Role image $Image has id $($actualId.Trim()) but the manifest names $ExpectedId; refusing to release different content under a verified identity (AUD11-01)"
    }
    $baked = Get-BakedCommit $Image $CommitFile
    if ($baked -ne $BuildCommit) {
        throw "FAIL-STOP: $Role image $Image was baked for commit '$baked' but the manifest names '$BuildCommit'; refusing to release a stale/wrong image (AUD11-01)"
    }
    Write-Host "[release] image identity verified: $Role $Image @ $baked"
}

# 从 manifest 的镜像引用解析 tag（AUD11-01/02）：compose 用 RELEASE_IMAGE_TAG
# 选择实际运行的镜像，因此被验证的引用必须就是即将运行的那个引用。
function Get-ImageTag([string]$ImageRef, [string]$RepoPrefix) {
    if (-not $ImageRef) { throw "FAIL-STOP: manifest has no image reference for '$RepoPrefix' (AUD11-02)" }
    if (-not $ImageRef.StartsWith($RepoPrefix)) {
        throw "FAIL-STOP: manifest image '$ImageRef' is not a $RepoPrefix image (AUD11-02)"
    }
    $tag = $ImageRef.Substring($RepoPrefix.Length)
    if (-not $tag -or $tag.Contains("/")) {
        throw "FAIL-STOP: manifest image '$ImageRef' carries an unusable tag (AUD11-02)"
    }
    return $tag
}

if (-not $PackageDir) { $PackageDir = Join-Path $ProjectRoot "migration_package" }
if (-not $ManifestPath) { $ManifestPath = Join-Path $PackageDir "manifest.json" }
if (-not $ReportDir) { $ReportDir = Join-Path $ProjectRoot "release-reports" }
New-Item -ItemType Directory -Force -Path $ReportDir | Out-Null
# AUD10-03：compose 的 /reports 卷由该变量驱动，报告目录与 volume 严格一致。
$env:RELEASE_REPORTS_DIR = ($ReportDir -replace '\\', '/')
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"

# --- 0. 包身份门禁（AUD11-02）：单一校验器强制 schema/required artifacts/
#        production candidate/路径安全/SHA-256/backend+frontend+database 三身份；
#        先于任何停机、备份或写库。 ---
if (-not (Test-Path $ManifestPath)) {
    throw "FAIL-STOP: manifest not found: $ManifestPath - the release lane refuses to guess the build identity (AUD11-02)"
}
$python = Get-PythonInterpreter
$validator = Join-Path $ProjectRoot "scripts\verify_release_manifest.py"
$manifestJson = & $python.Exe @($python.Prefix + @($validator, $ManifestPath))
Assert-LastExit "verify_release_manifest.py (schema/required artifacts/SHA-256/image identity)"
$manifest = ("$manifestJson" | ConvertFrom-Json)
if (-not $manifest.build_commit) { throw "FAIL-STOP: manifest validation returned no build_commit (AUD11-02)" }
if ($BuildCommit -and $BuildCommit -ne $manifest.build_commit) {
    throw "FAIL-STOP: -BuildCommit $BuildCommit does not match manifest build_commit $($manifest.build_commit) (AUD11-02)"
}
$BuildCommit = $manifest.build_commit
Write-Host "[release] 0/5 package verified: schema v$($manifest.schema_version), $($manifest.artifacts_verified) artifacts, backend+frontend identity"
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

# --- 镜像身份（AUD11-01/02）：manifest 决定 compose 实际运行的 tag，
#     两个应用镜像都必须已 load，且 image ID 与 baked commit 与 manifest 一致 ---
$BackendTag = Get-ImageTag $manifest.backend_image $BackendRepoPrefix
$FrontendTag = Get-ImageTag $manifest.frontend_image $FrontendRepoPrefix
if ($BackendTag -ne $FrontendTag) {
    throw "FAIL-STOP: manifest images use different tags ('$BackendTag' vs '$FrontendTag'); the compose project runs one tag for both (AUD11-02)"
}
$env:RELEASE_IMAGE_TAG = $BackendTag
$BackendImage = "exampracticesystem-backend:$BackendTag"
$FrontendImage = "exampracticesystem-frontend:$FrontendTag"
Assert-ImageIdentity "backend" $BackendImage $manifest.backend_image_id $BackendCommitFile
Assert-ImageIdentity "frontend" $FrontendImage $manifest.frontend_image_id $FrontendCommitFile

# --- Q142：数据库镜像身份必须贯穿实际发布（配置源、已加载 ID、运行容器） ---
$DatabaseImageRef = "$($manifest.database_image)".Trim()
$DatabaseImageId = "$($manifest.database_image_id)".Trim()
if (-not $DatabaseImageRef -or -not $DatabaseImageId) {
    throw "FAIL-STOP: manifest has no database_image/database_image_id (schema v2, Q142)"
}
$composeRender = docker compose config --format json 2>$null
if ($LASTEXITCODE -ne 0 -or -not $composeRender) {
    throw "FAIL-STOP: cannot render services.db.image from the target Compose config; refusing to release without a verifiable database image (Q142)"
}
$targetDatabaseImage = "$(($composeRender | ConvertFrom-Json).services.db.image)".Trim()
if (-not $targetDatabaseImage) {
    throw "FAIL-STOP: the target Compose render has no services.db.image (Q142)"
}
if ($targetDatabaseImage -ne $DatabaseImageRef) {
    throw "FAIL-STOP: target Compose would run database image '$targetDatabaseImage' but the manifest names '$DatabaseImageRef'; align POSTGRES_IMAGE/.env before releasing (Q142)"
}
docker image inspect $DatabaseImageRef | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "FAIL-STOP: database image $DatabaseImageRef is not loaded; docker load the package database tar first (Q142)"
}
$loadedDatabaseId = (docker image inspect --format '{{.Id}}' $DatabaseImageRef).Trim()
if ($loadedDatabaseId -ne $DatabaseImageId) {
    throw "FAIL-STOP: loaded database image id $loadedDatabaseId != manifest database_image_id $DatabaseImageId (Q142)"
}
$dbContainerId = (docker compose ps -q db 2>$null | Select-Object -First 1)
if ($dbContainerId) {
    $runningDatabaseId = (docker inspect --format '{{.Image}}' $dbContainerId.Trim()).Trim()
    if ($runningDatabaseId -ne $DatabaseImageId) {
        throw "FAIL-STOP: running db container uses image $runningDatabaseId but the manifest names $DatabaseImageId; recreate it first: docker compose up -d --force-recreate db (pgdata volume kept), then re-run the release (Q142)"
    }
}
Write-Host "[release] database image identity verified: $DatabaseImageRef @ $DatabaseImageId"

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

    # --- 3. 生产车道不构建（AUD11-01） ---
    # 这里曾经调用 compose 的构建子命令：它把 manifest commit 烧进目标机当前源码，
    # 让"镜像里的字符串 == 参数"这种自证式 guard 失去意义。镜像只能来自包。
    Write-Host "[release] 3/5 no build in the production lane (images come from the verified package)"

    # --- 4. database phase（失败绝不启动应用） ---
    Write-Host "[release] 4/5 release-check --phase database..."
    docker compose --profile release-tools run --rm --no-deps --pull never release-check uv run --no-sync python scripts/release_check.py `
        --phase database --expect-database $DbName --confirm-backup-taken `
        --expect-revision $ExpectRevision `
        --build-commit $BuildCommit `
        --report-file /reports/release-database-$Stamp.json
    Assert-LastExit "release-check --phase database (the application has NOT been started)"
}

if ($Phase -in @("all", "service")) {
    # --- 5a. 流量门禁第一步（AUD11-03）：无条件先收回 frontend。
    #         单独重跑 -Phase service 时，前端可能本来就在对局域网服务。 ---
    Write-Host "[release] 5/5 taking the LAN entry offline (frontend)..."
    docker compose stop frontend
    Assert-LastExit "docker compose stop frontend"

    # --- 5b. 探针用的 backend 只绑回环：宿主/LAN 的 API 端口在验收前不可达 ---
    Write-Host "[release] starting backend bound to 127.0.0.1 only (no LAN API during the probe)..."
    $env:BACKEND_BIND_HOST = "127.0.0.1"
    try {
        docker compose up -d --no-build backend
        Assert-LastExit "docker compose up -d backend (loopback-only)"
    } finally {
        Remove-Item Env:BACKEND_BIND_HOST -ErrorAction SilentlyContinue
    }

    # --- 5c. service phase（只读探针；失败立即下线 backend，LAN 入口从未打开） ---
    Write-Host "[release] release-check --phase service..."
    docker compose --profile release-tools run --rm --no-deps --pull never release-check uv run --no-sync python scripts/release_check.py `
        --phase service --expect-database $DbName --build-commit $BuildCommit `
        --base-url http://backend:8000/api/v1 `
        --report-file /reports/release-service-$Stamp.json
    if ($LASTEXITCODE -ne 0) {
        $serviceExit = $LASTEXITCODE
        Write-Host "[release] service phase FAILED - taking the application offline (the LAN entry was never opened)"
        docker compose stop backend frontend
        Assert-LastExit "stop backend (after failed service phase)"
        throw "FAIL-STOP at step 'release-check --phase service' (exit code $serviceExit); application stopped"
    }

    # --- 5d. 验收通过才切流（AUD11-03）：backend 回到默认绑定，frontend 开放 ---
    Write-Host "[release] service probe passed - opening the LAN entry..."
    docker compose up -d --no-build backend
    Assert-LastExit "docker compose up -d backend (default bind)"
    docker compose up -d --no-build frontend
    Assert-LastExit "docker compose up -d frontend"
}

$Elapsed = (Get-Date) - $Start
Write-Host ""
Write-Host "[release] DONE in $($Elapsed.TotalSeconds.ToString('F1'))s"
Write-Host "[release] reports: $ReportDir"
