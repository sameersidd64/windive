# Builds the installer. Run from anywhere, after the setup in README.md.
#   packaging\build.ps1          the published build, into build\public
#   packaging\build.ps1 -Local   with the personal add-on in local\, for this PC only, into build\app
param([switch]$Local)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$env:WINDIVE_LOCAL = if ($Local) { "1" } else { "" }
$out = if ($Local) { "build\app" } else { "build\public" }
Push-Location $root
try {
    & .venv\Scripts\pyinstaller.exe packaging\engine.spec --noconfirm --distpath build\engine --workpath build\work
    if ($LASTEXITCODE) { throw "The engine did not build." }
    if (-not $Local -and (Get-ChildItem build\engine -Recurse -Filter "windive_local*")) { throw "The personal add-on is in a published build." }
    Push-Location ui
    try {
        & npm run build
        if ($LASTEXITCODE) { throw "The interface did not build." }
        & npx electron-builder --win nsis --publish never "-c.directories.output=$(Join-Path $root $out)"
        if ($LASTEXITCODE) { throw "The installer did not build." }
    } finally { Pop-Location }
    $setup = Get-ChildItem $out -Filter "WinDive-Setup-*.exe" | Sort-Object LastWriteTime | Select-Object -Last 1
    $hash = (Get-FileHash $setup.FullName -Algorithm SHA256).Hash.ToLower()
    "$hash  $($setup.Name)" | Out-File -Encoding ascii (Join-Path $out "SHA256SUMS")
    "$($setup.FullName)  $hash"
} finally { Pop-Location }
