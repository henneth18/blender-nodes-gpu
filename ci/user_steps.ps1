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

Log '=== Tính năng khi biên dịch, so với bản chính thức'
curl.exe -sL --fail --retry 5 --retry-all-errors -o C:\w\official.zip https://download.blender.org/release/Blender5.2/blender-5.2.6-windows-x64.zip
New-Item -ItemType Directory -Force -Path C:\w\original | Out-Null
tar -xf C:\w\official.zip -C C:\w\original --strip-components 1 blender-5.2.6-windows-x64/blender.exe
$original = Join-Path $blender 'blender_original.exe'
Copy-Item C:\w\original\blender.exe $original
$found = foreach ($program in $original, $exe) {
  , @(& $program --background --factory-startup --python (Join-Path $PSScriptRoot 'options.py') 2>&1 |
      ForEach-Object { "$_" } | Where-Object { $_ -match '^(OPTIONS|LIBRARY|CYCLES|ENGINES|OPERATORS)' })
}
$found[0] | ForEach-Object { Log "gốc: $_" }
$difference = Compare-Object $found[0] $found[1]
if ($difference) { $difference | ForEach-Object { Log "KHÁC $($_.SideIndicator) $($_.InputObject)" } } else { Log 'GIỐNG HỆT' }
Remove-Item $original

Log '=== Báo cáo khi Blender tắt đột ngột'
Get-ChildItem $blender -Filter *.pdb | ForEach-Object { Log "$($_.Name) $([int]($_.Length / 1MB)) MB" }
& $exe --background --factory-startup --console-crash-handler --python-expr 'import faulthandler; faulthandler._read_null()' 2>&1 |
  ForEach-Object { "$_" } | Set-Content -Encoding utf8 (Join-Path $logs 'crash.txt')
Log "exit code $LASTEXITCODE"
Get-Content (Join-Path $logs 'crash.txt') | Select-Object -First 60 | ForEach-Object { Log $_ }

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

# Trình điều khiển Vulkan phần mềm, thay cho driver NVIDIA.
$key = 'HKLM:\SOFTWARE\Khronos\Vulkan\Drivers'
if (-not (Test-Path $key)) { New-Item -Force -Path $key | Out-Null }
New-ItemProperty -Force -Path $key -Name (Join-Path $blender 'lvp_icd.x86_64.json') -Value 0 -PropertyType DWord | Out-Null
Copy-Item C:\w\mesa\x64\*.json $blender

Log '=== KIEM-TRA-GPU.bat'
$time = Get-Date
$bat = Join-Path $blender 'KIEM-TRA-GPU.bat'
$result = Join-Path $blender 'ket-qua-kiem-tra.txt'
# Chạy từ thư mục khác, như khi bấm đúp. Không chờ notepad mà file .bat mở ra.
$process = Start-Process cmd.exe -ArgumentList "/c `"`"$bat`" < NUL > C:\w\logs\bat.txt 2>&1`"" -WorkingDirectory 'C:\' -PassThru
$last = Get-Date
while (-not $process.HasExited -and ((Get-Date) - $time).TotalMinutes -lt 45) {
  Start-Sleep 5
  if (((Get-Date) - $last).TotalSeconds -gt 60) {
    $last = Get-Date
    Copy-Item $result $logs -ErrorAction SilentlyContinue
    Push-Logs "running, $([int]((Get-Date) - $time).TotalSeconds) s"
  }
}
Log "xong: $($process.HasExited), mã $($process.ExitCode), $([int]((Get-Date) - $time).TotalSeconds) giây"
Copy-Item $result $logs
Get-Process notepad -ErrorAction SilentlyContinue | ForEach-Object { Log "notepad: $($_.MainWindowTitle)"; Stop-Process $_ }
Push-Logs 'finished'
