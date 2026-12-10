# Synthetic checks for the question-image export launcher. No live database is used.
$ErrorActionPreference = "Stop"

$Project = "D:\EDUNEXA"
$Launcher = Join-Path $Project "02_SOURCE_CODE\DEVELOPING\EDUNEXA_SAFE_UTILITIES\question_image_export_launcher.ps1"
$Phrase = "RUN ONE AUTHORIZED READ ONLY EXPORT"
$passed = 0
$failed = 0

function Assert-Exit {
    param(
        [string]$Name,
        [int]$Expected,
        [hashtable]$Bound,
        [scriptblock]$After
    )
    $argumentList = @("-NoProfile", "-File", $Launcher)
    foreach ($key in @("Authorization", "Owner", "Table", "Source", "AssetRoot", "Output", "Confirm")) {
        if ($Bound.ContainsKey($key)) {
            $argumentList += @("-$key", [string]$Bound[$key])
        }
    }
    & powershell.exe @argumentList | Out-Null
    $code = $LASTEXITCODE
    $ok = $code -eq $Expected
    if ($ok -and $null -ne $After) {
        try {
            & $After
        }
        catch {
            $ok = $false
            Write-Host "FAIL $Name after: $($_.Exception.Message)"
        }
    }
    if ($ok) {
        $script:passed += 1
        Write-Host "PASS $Name exit=$code"
    }
    else {
        $script:failed += 1
        Write-Host "FAIL $Name exit=$code expected=$Expected"
    }
}

function Merge-Bound {
    param($Base, $Override)
    $copy = @{}
    foreach ($key in $Base.Keys) { $copy[$key] = $Base[$key] }
    foreach ($key in $Override.Keys) { $copy[$key] = $Override[$key] }
    return $copy
}

function Write-Auth {
    param(
        [string]$Path,
        [string]$Owner,
        [string]$Table,
        [string]$Source,
        [string]$AssetRoot,
        [string]$Output,
        [string]$Statement = "LIVE EXPORT AUTHORIZED"
    )
    $text = @"
$Statement
database_owner: $Owner
source_path: $Source
source_table: $Table
asset_root: $AssetRoot
output_directory: $Output
"@
    Set-Content -LiteralPath $Path -Value $text -Encoding utf8
}

$root = Join-Path ([System.IO.Path]::GetTempPath()) ("ag63-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $root | Out-Null
try {
    $assets = Join-Path $root "assets"
    $images = Join-Path $assets "images"
    $output = Join-Path $root "out"
    $otherOut = Join-Path $root "other-out"
    New-Item -ItemType Directory -Path $images, $output, $otherOut | Out-Null
    [System.IO.File]::WriteAllBytes((Join-Path $images "sheet.png"), [byte[]](1, 2, 3))
    $source = Join-Path $root "bank.sqlite"
    $builder = Join-Path $root "build_fixture.py"
    @'
import json, sqlite3, sys
path = sys.argv[1]
con = sqlite3.connect(path)
con.execute("CREATE TABLE questions (id INTEGER, board_id INTEGER, class_level TEXT, subject TEXT, topic TEXT, question_type TEXT, content_json TEXT, marks INTEGER, difficulty TEXT, answer_key_json TEXT, image_path TEXT)")
con.execute("INSERT INTO questions VALUES (41,1,'III','MATH','T','image',?,1,'UNKNOWN','{}','images/sheet.png')", (json.dumps({"stem":"s","options":["A"],"image":""}),))
con.commit()
con.close()
'@ | Set-Content -LiteralPath $builder -Encoding utf8
    & py -B $builder $source
    if ($LASTEXITCODE -ne 0) { throw "synthetic database was not created" }
    $before = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash
    $auth = Join-Path $root "auth.txt"
    $owner = "Synthetic Owner"
    Write-Auth $auth $owner "questions" $source $assets $output
    $notes = Join-Path $output "notes.txt"
    [System.IO.File]::WriteAllBytes($notes, [byte[]](107, 101, 101, 112))

    $common = @{
        Authorization = $auth
        Owner         = $owner
        Table         = "questions"
        Source        = $source
        AssetRoot     = $assets
        Output        = $output
        Confirm       = $Phrase
    }

    Assert-Exit "missing authorization" 1 (Merge-Bound $common @{ Authorization = (Join-Path $root "missing.txt") })
    Write-Auth (Join-Path $root "buried.txt") $owner "questions" $source $assets $output "The phrase LIVE EXPORT AUTHORIZED is not a statement line"
    Assert-Exit "phrase buried in a sentence" 1 (Merge-Bound $common @{ Authorization = (Join-Path $root "buried.txt") })

    $mismatch = Join-Path $root "mismatch.txt"
    Write-Auth $mismatch $owner "questions" (Join-Path $root "other.sqlite") $assets $output
    Assert-Exit "database path mismatch" 1 (Merge-Bound $common @{ Authorization = $mismatch })
    Write-Auth (Join-Path $root "table-auth.txt") $owner "other" $source $assets $output
    Assert-Exit "authorization table is not questions" 1 (Merge-Bound $common @{ Authorization = (Join-Path $root "table-auth.txt") })
    Assert-Exit "typed table is not questions" 1 (Merge-Bound $common @{ Table = "other" })
    Assert-Exit "owner mismatch" 1 (Merge-Bound $common @{ Owner = "Other Owner" })
    Assert-Exit "asset root mismatch" 1 (Merge-Bound $common @{ AssetRoot = $otherOut })
    Assert-Exit "output mismatch" 1 (Merge-Bound $common @{ Output = $otherOut })

    $insideSource = "D:\EDUNEXA\not-created.sqlite"
    $insideDir = "D:\EDUNEXA\02_SOURCE_CODE\DEVELOPING\EDUNEXA_SAFE_UTILITIES"
    Write-Auth (Join-Path $root "inside-source.txt") $owner "questions" $insideSource $assets $output
    Assert-Exit "source inside project" 1 @{
        Authorization = (Join-Path $root "inside-source.txt")
        Owner         = $owner
        Table         = "questions"
        Source        = $insideSource
        AssetRoot     = $assets
        Output        = $output
        Confirm       = $Phrase
    }
    Write-Auth (Join-Path $root "inside-asset.txt") $owner "questions" $source $insideDir $output
    Assert-Exit "asset root inside project" 1 @{
        Authorization = (Join-Path $root "inside-asset.txt")
        Owner         = $owner
        Table         = "questions"
        Source        = $source
        AssetRoot     = $insideDir
        Output        = $output
        Confirm       = $Phrase
    }
    Write-Auth (Join-Path $root "inside-output.txt") $owner "questions" $source $assets $insideDir
    Assert-Exit "output inside project" 1 @{
        Authorization = (Join-Path $root "inside-output.txt")
        Owner         = $owner
        Table         = "questions"
        Source        = $source
        AssetRoot     = $assets
        Output        = $insideDir
        Confirm       = $Phrase
    }
    Write-Auth (Join-Path $root "same.txt") $owner "questions" $source $output $output
    Assert-Exit "asset root equals output" 1 @{
        Authorization = (Join-Path $root "same.txt")
        Owner         = $owner
        Table         = "questions"
        Source        = $source
        AssetRoot     = $output
        Output        = $output
        Confirm       = $Phrase
    }
    Assert-Exit "operator cancelled" 1 (Merge-Bound $common @{ Confirm = "no" })

    $occupied = Join-Path $root "occupied"
    New-Item -ItemType Directory -Path $occupied | Out-Null
    $kept = Join-Path $occupied "EDUNEXA_QUESTION_IMAGE_MAPPING_SOURCE.csv"
    [System.IO.File]::WriteAllBytes($kept, [byte[]](107, 101, 101, 112))
    Write-Auth (Join-Path $root "occupied-auth.txt") $owner "questions" $source $assets $occupied
    Assert-Exit "reserved csv is not overwritten" 1 @{
        Authorization = (Join-Path $root "occupied-auth.txt")
        Owner         = $owner
        Table         = "questions"
        Source        = $source
        AssetRoot     = $assets
        Output        = $occupied
        Confirm       = $Phrase
    } { if ([System.IO.File]::ReadAllBytes($kept).Length -ne 4) { throw "reserved csv changed" } }

    $broken = Join-Path $root "broken.sqlite"
    [System.IO.File]::WriteAllBytes($broken, [byte[]](110, 111, 116, 45, 100, 98))
    $brokenOut = Join-Path $root "broken-out"
    New-Item -ItemType Directory -Path $brokenOut | Out-Null
    Write-Auth (Join-Path $root "broken-auth.txt") $owner "questions" $broken $assets $brokenOut
    Assert-Exit "utility failure exits non-zero" 1 @{
        Authorization = (Join-Path $root "broken-auth.txt")
        Owner         = $owner
        Table         = "questions"
        Source        = $broken
        AssetRoot     = $assets
        Output        = $brokenOut
        Confirm       = $Phrase
    } { if (Test-Path -LiteralPath (Join-Path $brokenOut "EDUNEXA_QUESTION_IMAGE_MAPPING_SOURCE.csv")) { throw "partial csv published" } }

    Assert-Exit "synthetic export" 0 $common {
        $csv = Join-Path $output "EDUNEXA_QUESTION_IMAGE_MAPPING_SOURCE.csv"
        $json = Join-Path $output "EDUNEXA_QUESTION_IMAGE_MAPPING_SOURCE.provenance.json"
        $text = Get-Content -LiteralPath $csv -Raw
        if ($text -notmatch "question_id,relative_path") { throw "csv header missing" }
        if ($text -notmatch "41,images/sheet.png") { throw "stored path missing" }
        $prov = Get-Content -LiteralPath $json -Raw | ConvertFrom-Json
        if ($prov.source_table -ne "questions" -or $prov.validation_result -ne "passed") { throw "provenance rejected" }
        if ($prov.source_sha256_before -ne $prov.source_sha256_after) { throw "source hash changed in provenance" }
        $after = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash
        if ($after -ne $before) { throw "source bytes changed" }
        $noteBytes = [System.IO.File]::ReadAllBytes($notes)
        if ($noteBytes.Length -ne 4) { throw "unrelated file changed" }
    }
}
finally {
    if (Test-Path -LiteralPath $root) {
        Remove-Item -LiteralPath $root -Recurse -Force
    }
}

Write-Host "TOTAL $passed PASS $failed FAIL"
if ($failed -ne 0) { exit 1 }
exit 0
