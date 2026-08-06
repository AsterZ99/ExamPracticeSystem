<#
.SYNOPSIS
    Restore the exam_system PostgreSQL database from a backup file.
.DESCRIPTION
    Imports a SQL dump file into the database using psql.
    Supports Docker mode (default) and local PostgreSQL mode.
    WARNING: This will DROP and recreate the public schema before restoring.
.PARAMETER InputPath
    Path to the backup SQL file to restore from.
.PARAMETER Local
    Use local PostgreSQL instead of Docker.
.PARAMETER Host
    PostgreSQL host (local mode only). Default: localhost
.PARAMETER Port
    PostgreSQL port (local mode only). Default: 5432
.PARAMETER User
    PostgreSQL user (local mode only). Default: postgres
.PARAMETER Database
    PostgreSQL database name. Default: exam_system
.EXAMPLE
    .\scripts\restore.ps1 -InputPath "backup_20260525_120000.sql"
    .\scripts\restore.ps1 -InputPath "mybackup.sql" -Local
.NOTES
    Do NOT run restore against a production database with active users.
    The restore drops all existing data in the public schema.
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$InputPath,
    [switch]$Local,
    [string]$DbHost = "localhost",
    [int]$Port = 5432,
    [string]$User = "postgres",
    [string]$Database = "exam_system"
)

if (-not (Test-Path $InputPath)) {
    Write-Host "[restore] FAILED - backup file not found: $InputPath"
    exit 1
}

Write-Host "[restore] WARNING: This will replace all data in the $Database database!"
Write-Host "[restore] Continuing in 5 seconds... (Ctrl+C to abort)"
Start-Sleep -Seconds 5

if (-not $Local) {
    Write-Host "[restore] Using Docker mode..."
    $env:PGPASSWORD = "postgres"
    Get-Content $InputPath -Raw | docker compose exec -T db psql -U postgres -d exam_system
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[restore] FAILED - Docker psql exited with code $LASTEXITCODE"
        exit $LASTEXITCODE
    }
} else {
    Write-Host "[restore] Using local PostgreSQL mode ($User@$DbHost`:$Port / $Database)..."
    psql -h $DbHost -p $Port -U $User -d $Database -f $InputPath
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[restore] FAILED - psql exited with code $LASTEXITCODE"
        exit $LASTEXITCODE
    }
}

Write-Host "[restore] Done - database restored from $InputPath"
