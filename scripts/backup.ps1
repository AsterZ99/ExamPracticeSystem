<#
.SYNOPSIS
    Backup the exam_system PostgreSQL database.
.DESCRIPTION
    Exports the database to a SQL file using pg_dump.
    Supports Docker mode (default) and local PostgreSQL mode.
.PARAMETER OutputPath
    Path to save the backup file. Default: backup_YYYYMMDD_HHmmss.sql
.PARAMETER Local
    Use local PostgreSQL instead of Docker.
.PARAMETER DbHost
    PostgreSQL host (local mode only). Default: localhost
.PARAMETER Port
    PostgreSQL port (local mode only). Default: 5432
.PARAMETER User
    PostgreSQL user (local mode only). Default: postgres
.PARAMETER Database
    PostgreSQL database name. Default: exam_system
.EXAMPLE
    .\scripts\backup.ps1
    .\scripts\backup.ps1 -OutputPath "mybackup.sql"
    .\scripts\backup.ps1 -Local
    .\scripts\backup.ps1 -Local -User myuser -Database exam_system
#>

param(
    [string]$OutputPath = "backup_$(Get-Date -Format 'yyyyMMdd_HHmmss').sql",
    [switch]$Local,
    [string]$DbHost = "localhost",
    [int]$Port = 5432,
    [string]$User = "postgres",
    [string]$Database = "exam_system"
)

if (-not $Local) {
    Write-Host "[backup] Using Docker mode..."
    $env:PGPASSWORD = "postgres"
    docker compose exec -T db pg_dump --clean -U postgres exam_system > $OutputPath
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[backup] FAILED - Docker pg_dump exited with code $LASTEXITCODE"
        exit $LASTEXITCODE
    }
} else {
    Write-Host "[backup] Using local PostgreSQL mode ($User@$DbHost`:$Port / $Database)..."
    pg_dump --clean -h $DbHost -p $Port -U $User -d $Database > $OutputPath
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[backup] FAILED - pg_dump exited with code $LASTEXITCODE"
        exit $LASTEXITCODE
    }
}

Write-Host "[backup] Done - saved to $OutputPath (size: $((Get-Item $OutputPath).Length) bytes)"
