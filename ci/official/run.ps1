<#
  Chạy các bài kiểm thử chính thức của Blender với blender.exe đã build sẵn, lần lượt trên CPU và GPU.
  Kết quả được đẩy lên nhánh "ci-logs-tests".
#>
param([string]$Work = 'C:\w')
$ErrorActionPreference = 'Continue'
$package = Join-Path $Work 'package\blender-5.2.6-gpu'
if (-not (Test-Path $package)) { $package = (Get-ChildItem (Join-Path $Work 'package') -Directory | Select-Object -First 1).FullName }
$source = Join-Path $Work 'blender'
$logs = Join-Path $Work 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null

function Push-Logs([string]$Status) {
  $dir = Join-Path $Work 'logs-repo'
  Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
  Copy-Item -Recurse $logs $dir
  Set-Content (Join-Path $dir 'status.txt') "$(Get-Date -Format s) $Status"
  Push-Location $dir
  git init -q -b ci-logs-tests; git add -A
  git -c user.name=ci -c user.email=ci@localhost commit -q -m "$Status"
  git push -q -f "https://x-access-token:$($env:LOG_TOKEN)@github.com/$($env:GITHUB_REPOSITORY)" ci-logs-tests 2>&1 | Out-Null
  Pop-Location
}

$env:GALLIUM_DRIVER = 'llvmpipe'
$blender = Join-Path $package 'blender.exe'
$folders = 'attributes', 'closure', 'curve_primitives', 'curves', 'curves/interpolate_curves', 'empty_object', 'essentials',
  'foreach_geometry_element_zone', 'geometry', 'grease_pencil', 'import', 'instance', 'list', 'repeat_zone', 'mesh_primitives',
  'mesh', 'mesh/bevel', 'mesh/extrude', 'mesh/split_edges', 'mesh/triangulate', 'mesh/boolean', 'mesh/subdivision', 'points',
  'texture', 'utilities', 'vector', 'volume', 'simulation', 'physics_solver'
foreach ($device in 'CPU', 'GPU') {
  $log = Join-Path $logs "$device.txt"
  foreach ($folder in $folders) {
    & $blender --background --factory-startup --python-exit-code 1 --python (Join-Path $PSScriptRoot 'geo_nodes.py') -- $source $device $folder 2>&1 |
      Where-Object { "$_" -match '^(PASS|FAIL|RUN|MISSING|FOLDER|      |Error|Traceback|ERROR)' } | Add-Content $log
    if ($LASTEXITCODE -ne 0) { Add-Content $log "CRASH $device $folder exit code $LASTEXITCODE" }
  }
  $text = Get-Content $log
  $summary = "$device passed $(@($text -match '^PASS').Count) failed $(@($text -match '^FAIL').Count) crash $(@($text -match '^CRASH').Count) used GPU $(@($text -match '^(PASS|FAIL) .* gpu [1-9]').Count)"
  Write-Host $summary
  Add-Content (Join-Path $logs 'summary.txt') $summary
  @($text -match '^(FAIL|CRASH)') | Add-Content (Join-Path $logs 'summary.txt')
  Push-Logs $summary
}
Get-Content (Join-Path $logs 'summary.txt')
