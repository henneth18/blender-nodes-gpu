# So thời gian của blender.exe gốc và bản đã vá với một cây node gồm hàng nghìn bước nhỏ.
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$logs = 'C:\w\logs'
New-Item -ItemType Directory -Force $logs | Out-Null
$log = Join-Path $logs 'small-steps.txt'
$folder = (Get-ChildItem C:\w\package -Directory | Select-Object -First 1).FullName
Copy-Item C:\w\original\blender.exe (Join-Path $folder 'blender_original.exe')
Copy-Item C:\w\mesa\x64\*.dll $folder
$env:GALLIUM_DRIVER = 'llvmpipe'
$cases = @(
  @('--groups', '4', '--cheap', '20'),
  @('--groups', '1'),
  @('--groups', '4', '--cheap', '20', '--points', '200'),
  @('--groups', '2', '--cheap', '20', '--points', '12000')
)
foreach ($case in $cases) {
  foreach ($round in 1..3) {
    foreach ($program in @('blender_original.exe', '-'), @('blender.exe', 'AUTO'), @('blender.exe', 'CPU')) {
      $lines = & (Join-Path $folder $program[0]) --background --factory-startup --python-exit-code 1 --python (Join-Path $PSScriptRoot 'small_steps.py') -- --repeat 12 --device $program[1].Replace('-', 'AUTO') @case 2>&1 |
        ForEach-Object { "$_" } | Where-Object { $_ -match '^IVY|Error' }
      "$($program[0].PadRight(22)) $lines" | Tee-Object -Append $log
    }
  }
}
Set-Location $logs
git init -q -b ci-logs-small; git add -A
git -c user.name=ci -c user.email=ci@localhost commit -q -m 'small steps'
git push -q -f "https://x-access-token:$($env:LOG_TOKEN)@github.com/$($env:GITHUB_REPOSITORY)" HEAD:ci-logs-tests 2>&1 | Out-Null
exit 0
