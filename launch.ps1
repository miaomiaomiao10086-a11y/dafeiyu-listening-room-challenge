$ErrorActionPreference = 'Stop'
$localInterpreter = Join-Path $PSScriptRoot '.runtime'
$candidate = Join-Path $PSScriptRoot '.venv/Scripts/pythonw.exe'
if (!(Test-Path -LiteralPath $candidate) -and (Test-Path -LiteralPath $localInterpreter)) {
    $candidate = (Get-Content -LiteralPath $localInterpreter -Encoding UTF8 -Raw).Trim()
}
if (!(Test-Path -LiteralPath $candidate)) {
    $bundled = Join-Path $PSScriptRoot 'dist/FishListeningRoom/FishListeningRoom.exe'
    if (Test-Path -LiteralPath $bundled) {
        Start-Process -FilePath $bundled -WorkingDirectory $PSScriptRoot
        exit 0
    }
    Write-Host 'Create .venv with Python 3.11, then pip install -r requirements.txt (see README.md).'
    exit 1
}
Start-Process -FilePath $candidate -ArgumentList 'app.py' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
