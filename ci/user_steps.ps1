# Làm đúng các bước trong HUONG-DAN.txt với gói tải về, trong thư mục có dấu và dấu cách.
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$logs = 'C:\w\logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$log = Join-Path $logs 'steps.txt'
function Log([string]$Text) { Write-Host $Text; Add-Content -Encoding utf8 $log $Text }

function Push-Logs([string]$Status) {
  $dir = 'C:\w\logs-repo'
  Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
  Copy-Item -Recurse $logs $dir
  Set-Content (Join-Path $dir 'status.txt') "$(Get-Date -Format s) $Status"
  Push-Location $dir
  git init -q -b ci-logs-tests; git add -A
  git -c user.name=ci -c user.email=ci@localhost commit -q -m "$Status"
  git push -q -f "https://x-access-token:$($env:LOG_TOKEN)@github.com/$($env:GITHUB_REPOSITORY)" ci-logs-tests 2>&1 | Out-Null
  Pop-Location
}

try { Set-DisplayResolution -Width 1600 -Height 1000 -Force } catch { Log "resolution: $_" }

Log 'Gói tải về:'
Get-ChildItem C:\w\package | ForEach-Object { Log "  $($_.Name)" }
$folder = 'C:\w\Tải xuống của tôi (1)'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
Move-Item (Get-ChildItem C:\w\package -Directory | Select-Object -First 1).FullName $folder
$blender = (Get-ChildItem $folder -Directory | Select-Object -First 1).FullName
Log "Thư mục: $blender"
Get-ChildItem $blender | ForEach-Object { Log "  $($_.Name)" }
Copy-Item C:\w\mesa\x64\*.dll $blender
$env:GALLIUM_DRIVER = 'llvmpipe'

$exe = Join-Path $blender 'blender.exe'
foreach ($stage in 'first', 'second') {
  Log "=== Mở Blender, $stage"
  & $exe --window-geometry 0 0 1600 960 --python (Join-Path $PSScriptRoot 'user_steps.py') -- $stage $logs 2>&1 |
    ForEach-Object { Log "$_" }
  Log "exit code $LASTEXITCODE"
}
Log '=== Thư mục portable'
Get-ChildItem -Recurse -File (Join-Path $blender 'portable') -ErrorAction SilentlyContinue |
  Where-Object { $_.FullName -notlike '*__pycache__*' } |
  ForEach-Object { Log "  $($_.FullName.Substring($blender.Length)) $($_.Length)" }
Push-Logs 'windows done'

Log '=== KIEM-TRA-GPU.bat'
$time = Get-Date
$bat = Join-Path $blender 'KIEM-TRA-GPU.bat'
# Chạy từ thư mục khác, như khi bấm đúp.
Push-Location C:\
cmd.exe /c "`"$bat`" < NUL" 2>&1 | ForEach-Object { Log "$_" }
Pop-Location
Log "$([int]((Get-Date) - $time).TotalSeconds) giây"
Copy-Item (Join-Path $blender 'ket-qua-kiem-tra.txt') $logs
Get-Process notepad -ErrorAction SilentlyContinue | ForEach-Object { Log "notepad: $($_.MainWindowTitle)"; Stop-Process $_ }
Push-Logs 'finished'
