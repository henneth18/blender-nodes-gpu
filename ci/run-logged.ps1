<#
  Chạy build_windows.ps1 có giới hạn thời gian, và đẩy log lên nhánh "ci-logs"
  để xem được tiến độ khi máy build vẫn đang chạy.
#>
param(
  [string]$Name,
  [int]$Minutes,
  [string[]]$Arguments,
  [switch]$AllowTimeout
)

$logs = 'C:\logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$out = Join-Path $logs "$Name.txt"
$err = Join-Path $logs "$Name.err.txt"

function Push-Logs {
  param([string]$Status)
  $dir = 'C:\logs-repo'
  Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  Set-Content (Join-Path $dir 'status.txt') "$(Get-Date -Format s) $Name $Status"
  foreach ($file in Get-ChildItem $logs) {
    Get-Content $file.FullName -Tail 400 | Set-Content (Join-Path $dir $file.Name)
  }
  if (Test-Path $out) {
    Select-String -Path $out -Pattern 'error:', 'error C\d', 'fatal error', 'FAILED:', 'lld-link: error', 'CMake Error' -Context 0, 6 |
      Select-Object -First 80 | Out-String -Width 400 | Set-Content (Join-Path $dir "$Name.errors.txt")
  }
  Push-Location $dir
  git init -q -b ci-logs
  git add -A
  git -c user.name=ci -c user.email=ci@localhost commit -q -m "$Name $Status"
  git push -q -f "https://x-access-token:$($env:LOG_TOKEN)@github.com/$($env:GITHUB_REPOSITORY)" ci-logs 2>&1 | Out-Null
  Pop-Location
  $global:LASTEXITCODE = 0
}

$script = Join-Path $PSScriptRoot '..\build_windows.ps1'
$start = Get-Date
# Dùng Windows PowerShell có sẵn trong Windows, giống người tự build trên máy của mình.
$process = Start-Process powershell.exe -PassThru -NoNewWindow -RedirectStandardOutput $out -RedirectStandardError $err `
  -ArgumentList (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $script) + $Arguments)
$null = $process.Handle  # Giữ handle để đọc được mã thoát.

$next = 5
$timed_out = $false
while (-not $process.WaitForExit(15000)) {
  $elapsed = ((Get-Date) - $start).TotalMinutes
  if ($elapsed -ge $Minutes) {
    $timed_out = $true
    taskkill /T /F /PID $process.Id | Out-Null
    break
  }
  if ($elapsed -ge $next) {
    $line = Get-Content $out -Tail 1
    Write-Host ('{0,4:n0} phút  {1}' -f $elapsed, $line)
    Push-Logs "đang chạy, $([int]$elapsed) phút: $line"
    $next = $elapsed + 10
  }
}
Get-Content $out -Tail 60
Get-Content $err -Tail 60

$elapsed = [int]((Get-Date) - $start).TotalMinutes
if ($timed_out) {
  Push-Logs "hết giờ sau $elapsed phút"
  if ($AllowTimeout) {
    'state=unfinished' >> $env:GITHUB_OUTPUT
    exit 0
  }
  exit 1
}
if ($process.ExitCode -ne 0) {
  Push-Logs "lỗi, mã $($process.ExitCode), sau $elapsed phút"
  exit $process.ExitCode
}
Push-Logs "xong sau $elapsed phút"
if ($AllowTimeout) {
  'state=done' >> $env:GITHUB_OUTPUT
}
exit 0
