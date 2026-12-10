# Operator launcher for one read-only question-image export.
# Paths come from the operator and from the authorization file. This script has no database default.
[CmdletBinding()]
param(
    [string]$Authorization,
    [string]$Owner,
    [string]$Table,
    [string]$Source,
    [string]$AssetRoot,
    [string]$Output,
    [string]$Confirm
)

$ErrorActionPreference = "Stop"

$Project = "D:\EDUNEXA"
$Utility = Join-Path $Project "02_SOURCE_CODE\DEVELOPING\EDUNEXA_SAFE_UTILITIES\question_image_export.py"
$ExpectedHash = "9d2cbcd83723fd0b15450d8952143810ca83f57dc27306eef170f65fcbb3750c"
$RequiredTable = "questions"
$CsvName = "EDUNEXA_QUESTION_IMAGE_MAPPING_SOURCE.csv"
$JsonName = "EDUNEXA_QUESTION_IMAGE_MAPPING_SOURCE.provenance.json"
$failed = $false

function Get-FullPath {
    param([string]$Path)
    return [System.IO.Path]::GetFullPath($Path)
}

function Test-Inside {
    param([string]$Child, [string]$Parent)
    $childFull = Get-FullPath $Child
    $parentFull = (Get-FullPath $Parent).TrimEnd("\")
    return $childFull.Equals($parentFull, [StringComparison]::OrdinalIgnoreCase) -or
        $childFull.StartsWith($parentFull + "\", [StringComparison]::OrdinalIgnoreCase)
}

function Test-SamePath {
    param([string]$Left, [string]$Right)
    return (Get-FullPath $Left).Equals((Get-FullPath $Right), [StringComparison]::OrdinalIgnoreCase)
}

function Read-Authorization {
    param([string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Written owner authorization not found."
    }
    $lines = @(Get-Content -LiteralPath $Path | ForEach-Object { $_.Trim() } | Where-Object { $_ -ne "" })
    if ($lines -notcontains "LIVE EXPORT AUTHORIZED") {
        throw "Explicit LIVE EXPORT AUTHORIZED statement missing."
    }
    $allowed = @("database_owner", "source_path", "source_table", "asset_root", "output_directory")
    $map = @{}
    foreach ($line in $lines) {
        if ($line -eq "LIVE EXPORT AUTHORIZED") {
            continue
        }
        $pair = $line -split ":", 2
        if ($pair.Count -ne 2 -or [string]::IsNullOrWhiteSpace($pair[0])) {
            throw "Authorization line is not a bound value."
        }
        $key = $pair[0].Trim()
        $value = $pair[1].Trim()
        if ($allowed -notcontains $key) {
            throw "Authorization contains an unbound field."
        }
        if ($map.ContainsKey($key)) {
            throw "Authorization repeats $key."
        }
        if ([string]::IsNullOrWhiteSpace($value)) {
            throw "Authorization is missing $key."
        }
        $map[$key] = $value
    }
    foreach ($key in $allowed) {
        if (-not $map.ContainsKey($key)) {
            throw "Authorization is missing $key."
        }
    }
    return $map
}

function Clear-ExportEnvironment {
    foreach ($name in @(
            "EDUNEXA_QUESTION_IMAGE_EXPORT",
            "EDUNEXA_QUESTION_IMAGE_SOURCE",
            "EDUNEXA_QUESTION_IMAGE_ASSET_ROOT",
            "EDUNEXA_QUESTION_IMAGE_OUTPUT"
        )) {
        Remove-Item "Env:$name" -ErrorAction SilentlyContinue
    }
}

try {
    Write-Host "`nEDUNEXA CONTROLLED LIVE EXPORT" -ForegroundColor Cyan

    if (-not (Test-Path -LiteralPath $Utility -PathType Leaf)) {
        throw "Accepted export utility not found."
    }

    $actualHash = (Get-FileHash -LiteralPath $Utility -Algorithm SHA256).Hash.ToLower()
    if ($actualHash -ne $ExpectedHash) {
        throw "UTILITY HASH MISMATCH. STOP."
    }
    $utilityText = Get-Content -LiteralPath $Utility -Raw
    if ($utilityText -notmatch '(?m)^_SOURCE_TABLE = "questions"\s*$') {
        throw "Utility does not read the questions table."
    }
    Write-Host "Utility integrity verified." -ForegroundColor Green

    if ([string]::IsNullOrWhiteSpace($Authorization)) {
        $Authorization = Read-Host "Enter owner authorization document path"
    }
    if ([string]::IsNullOrWhiteSpace($Owner)) {
        $Owner = Read-Host "Enter authorized database owner"
    }
    if ([string]::IsNullOrWhiteSpace($Table)) {
        $Table = Read-Host "Enter owner-approved source table"
    }
    if ([string]::IsNullOrWhiteSpace($Source)) {
        $Source = Read-Host "Enter exact SQLite source path"
    }
    if ([string]::IsNullOrWhiteSpace($AssetRoot)) {
        $AssetRoot = Read-Host "Enter authorized asset root"
    }
    if ([string]::IsNullOrWhiteSpace($Output)) {
        $Output = Read-Host "Enter output directory outside D:\EDUNEXA"
    }

    $Owner = $Owner.Trim()
    $Table = $Table.Trim()
    if ([string]::IsNullOrWhiteSpace($Owner) -or [string]::IsNullOrWhiteSpace($Table)) {
        throw "Owner or source table missing."
    }
    if ($Table -cne $RequiredTable) {
        throw "Utility reads the questions table. Any other table is rejected."
    }

    $auth = Read-Authorization $Authorization
    if ($Owner -cne $auth["database_owner"]) {
        throw "Authorization database owner does not match."
    }
    if ($auth["source_table"] -cne $RequiredTable) {
        throw "Authorization source table is not questions."
    }
    if ($Table -cne $auth["source_table"]) {
        throw "Authorization source table does not match."
    }
    if (-not (Test-SamePath $Source $auth["source_path"])) {
        throw "Authorization database path does not match."
    }
    if (-not (Test-SamePath $AssetRoot $auth["asset_root"])) {
        throw "Authorization asset root does not match."
    }
    if (-not (Test-SamePath $Output $auth["output_directory"])) {
        throw "Authorization output directory does not match."
    }

    if (Test-Inside $Source $Project) {
        throw "Source database must be outside project."
    }
    if (Test-Inside $AssetRoot $Project) {
        throw "Asset root must be outside project."
    }
    if (Test-Inside $Output $Project) {
        throw "Output must be outside project."
    }
    if ((Test-Inside $AssetRoot $Output) -or (Test-Inside $Output $AssetRoot)) {
        throw "Asset root and output directory must be separate."
    }

    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) {
        throw "SQLite source does not exist."
    }
    if ([System.IO.Path]::GetExtension($Source) -cne ".sqlite") {
        throw "Only .sqlite source is accepted."
    }
    if (-not (Test-Path -LiteralPath $AssetRoot -PathType Container)) {
        throw "Asset root does not exist."
    }
    if (-not (Test-Path -LiteralPath $Output -PathType Container)) {
        throw "Output directory must already exist."
    }

    $csv = Join-Path $Output $CsvName
    $json = Join-Path $Output $JsonName
    $reserved = @(
        $csv,
        $json,
        ($csv + ".partial"),
        ($json + ".partial")
    )
    foreach ($path in $reserved) {
        if (Test-Path -LiteralPath $path) {
            throw "Reserved export output already exists. Nothing will be overwritten."
        }
    }

    if ([string]::IsNullOrWhiteSpace($Confirm)) {
        $Confirm = Read-Host "Type RUN ONE AUTHORIZED READ ONLY EXPORT to continue"
    }
    if ($Confirm -cne "RUN ONE AUTHORIZED READ ONLY EXPORT") {
        throw "Operator cancelled."
    }

    Write-Host "`nPRE-FLIGHT PASSED" -ForegroundColor Green
    Write-Host "Owner: $Owner"
    Write-Host "Table: $Table"
    Write-Host "Source: $(Get-FullPath $Source)"
    Write-Host "Asset root: $(Get-FullPath $AssetRoot)"
    Write-Host "Output: $(Get-FullPath $Output)"

    Clear-ExportEnvironment
    $env:EDUNEXA_QUESTION_IMAGE_SOURCE = Get-FullPath $Source
    $env:EDUNEXA_QUESTION_IMAGE_ASSET_ROOT = Get-FullPath $AssetRoot
    $env:EDUNEXA_QUESTION_IMAGE_OUTPUT = Get-FullPath $Output
    $env:EDUNEXA_QUESTION_IMAGE_EXPORT = "1"

    Write-Host "`nStarting one authorized export..." -ForegroundColor Cyan
    Set-Location -LiteralPath $Project
    & py -B $Utility
    if ($LASTEXITCODE -ne 0) {
        throw "Export utility failed. Inspect its failure report."
    }
    if (-not (Test-Path -LiteralPath $csv -PathType Leaf) -or -not (Test-Path -LiteralPath $json -PathType Leaf)) {
        throw "Expected CSV or provenance file is missing."
    }

    Write-Host "`nEXPORT FILES CREATED." -ForegroundColor Green
    Get-FileHash -LiteralPath $csv -Algorithm SHA256
    Get-Item -LiteralPath $csv, $json | Select-Object Name, Length, LastWriteTime
    Write-Host "`nLIVE EXPORT COMPLETED. INDEPENDENT VALIDATION STILL REQUIRED." -ForegroundColor Green
}
catch {
    $failed = $true
    Write-Host "`nSTOP: $($_.Exception.Message)" -ForegroundColor Red
}
finally {
    Clear-ExportEnvironment
}

if ($failed) {
    exit 1
}
exit 0
