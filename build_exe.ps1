# Builds dist\Sanika\Sanika.exe, which runs without Python. Takes a few minutes.
$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
Push-Location $project
try {
    & $python -m PyInstaller --noconfirm --clean --log-level WARN sanika.spec
    if ($LASTEXITCODE -ne 0) { throw 'The build failed. See the messages above.' }
    # The .exe keeps using the chats, settings and voices of this folder.
    [IO.File]::WriteAllText((Join-Path $project 'dist\Sanika\data_location.txt'), $project)
    Write-Output 'Done: dist\Sanika\Sanika.exe'
} finally { Pop-Location }
