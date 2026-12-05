# Zip this Real Estate AI Operator Bootcamp Hello World lab.
#   powershell -File scripts/pack.ps1
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
$Dest = Join-Path (Split-Path $Root -Parent) "real-estate-ai-operator-agent-team.zip"
$Stage = Join-Path $env:TEMP ("bootcamp-pack-" + [Guid]::NewGuid().ToString())
$Staged = Join-Path $Stage "real-estate-ai-operator-agent-team"

Write-Host "Packing $Root -> $Dest"
if (Test-Path $Dest) { Remove-Item $Dest -Force }
New-Item -ItemType Directory -Path $Staged | Out-Null

# /XD and /XF keep venvs, caches, and local secrets out of the share zip.
& robocopy $Root $Staged /E /NFL /NDL /NJH /NJS /nc /ns /np /R:0 /W:0 `
    /XD .venv venv __pycache__ .pytest_cache .mypy_cache .ruff_cache .git ab-testing `
    /XF .env .env.local .env.production .env.development *.env *.pyc
# 0-7 = success. 8+1 (9) happens when .claude skill junctions cannot be copied.
if ($LASTEXITCODE -ge 16) {
    throw "robocopy failed with exit $LASTEXITCODE"
}

# Each agents/<name>/.claude/skills/<skill> may be a junction (machine-local path)
# or a stale copy. Recipients need real folders matching Skills/<skill>.
$skillSource = Join-Path $Staged "Skills"
Get-ChildItem (Join-Path $Staged "agents") -Directory | ForEach-Object {
    $skillLinkRoot = Join-Path $_.FullName ".claude\skills"
    if (-not (Test-Path $skillLinkRoot)) { return }
    Get-ChildItem $skillLinkRoot -Directory | ForEach-Object {
        $canonical = Join-Path $skillSource $_.Name
        if (-not (Test-Path $canonical)) { return }
        $skillDest = $_.FullName
        Remove-Item $skillDest -Force -Recurse -ErrorAction SilentlyContinue
        New-Item -ItemType Directory -Path $skillDest -Force | Out-Null
        & robocopy $canonical $skillDest /E /NFL /NDL /NJH /NJS /nc /ns /np /R:0 /W:0 | Out-Null
    }
}

Compress-Archive -Path $Staged -DestinationPath $Dest -Force
Remove-Item $Stage -Recurse -Force

Write-Host "Done: $Dest"
