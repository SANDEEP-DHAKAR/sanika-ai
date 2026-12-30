# Puts a "Sanika AI" icon on the Desktop. Safe to run again, for example after moving the folder.
$project = $PSScriptRoot
$link = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Sanika AI.lnk'
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = Join-Path $project '.venv\Scripts\pythonw.exe'
$shortcut.Arguments = '-m app.main'
$shortcut.WorkingDirectory = $project
$shortcut.IconLocation = Join-Path $project 'app\ui\styles\sanika.ico'
$shortcut.Hotkey = 'CTRL+ALT+S'
$shortcut.Description = 'Open Sanika AI'
$shortcut.Save()
Write-Output "Created: $link"
