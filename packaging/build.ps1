# Builds the installer into build\app. Run from anywhere, after the setup in README.md.
#   packaging\build.ps1          the published build
#   packaging\build.ps1 -Local   with the personal add-on in local\, for this PC only
param([switch]$Local)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$env:WINDIVE_LOCAL = if ($Local) { "1" } else { "" }
Push-Location $root
try {
    & .venv\Scripts\pyinstaller.exe packaging\engine.spec --noconfirm --distpath build\engine --workpath build\work
    if ($LASTEXITCODE) { throw "The engine did not build." }
    if (-not $Local -and (Get-ChildItem build\engine -Recurse -Filter "windive_local*")) { throw "The personal add-on is in a published build." }
    Push-Location ui
    try {
        & npm run dist
        if ($LASTEXITCODE) { throw "The installer did not build." }
    } finally { Pop-Location }
    $setup = Get-ChildItem build\app -Filter "WinDive-Setup-*.exe" | Sort-Object LastWriteTime | Select-Object -Last 1
    $hash = (Get-FileHash $setup.FullName -Algorithm SHA256).Hash.ToLower()
    "$hash  $($setup.Name)" | Out-File -Encoding ascii build\app\SHA256SUMS
    "$($setup.FullName)  $hash"
} finally { Pop-Location }
