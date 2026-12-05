param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not $SkipTests) {
    Write-Host "== Tests ==" -ForegroundColor Cyan
    py -3.13 -m unittest discover -s tests
    if ($LASTEXITCODE -ne 0) { throw "Tests fehlgeschlagen - kein Build." }
}

Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue

Write-Host "== CLI-Exe ==" -ForegroundColor Cyan
py -3.13 -m PyInstaller --noconfirm --onefile --console --name SessionDelta `
    --version-file "$PSScriptRoot\version_cli.txt" --distpath dist --workpath build --specpath build cli_entry.py
if ($LASTEXITCODE -ne 0) { throw "CLI-Build fehlgeschlagen (Exit $LASTEXITCODE)." }

Write-Host "== GUI-Exe ==" -ForegroundColor Cyan
py -3.13 -m PyInstaller --noconfirm --onefile --windowed --name SessionDelta-GUI `
    --version-file "$PSScriptRoot\version_gui.txt" --distpath dist --workpath build --specpath build gui_entry.py
if ($LASTEXITCODE -ne 0) { throw "GUI-Build fehlgeschlagen (Exit $LASTEXITCODE). Laeuft noch ein SessionDelta-GUI.exe?" }

Get-ChildItem dist | Format-Table Name, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 2) } } -AutoSize
Write-Host "Fertig: $PSScriptRoot\dist" -ForegroundColor Green
