<#
.SYNOPSIS
  Build Blender 5.2.6 LTS cho Windows x64, có áp các bản vá trong thư mục patches.

.DESCRIPTION
  Các bước: tải source và thư viện chính thức, áp bản vá, build blender.exe,
  rồi ghép vào bản portable chính thức 5.2.6 (nhờ vậy vẫn có đủ kernel OptiX/CUDA của Cycles).
  Kết quả nằm ở C:\blender-gpu-build\package.

  Máy tự build cần: Visual Studio 2022 (hoặc Build Tools) với "Desktop development with C++",
  Git, và khoảng 60 GB trống. CMake và Ninja có sẵn trong Visual Studio.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File build_windows.ps1
#>
param(
  [ValidateSet('all', 'fetch', 'configure', 'build', 'package', 'test')]
  [string]$Stage = 'all',
  [string]$Work = "$env:SystemDrive\blender-gpu-build",
  [switch]$Sccache,
  [switch]$NoZip
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }

$Version = '5.2.6'
$Series = '5.2'
$Repo = $PSScriptRoot
$Source = Join-Path $Work 'blender'
$Build = Join-Path $Work 'build'
$Optix = Join-Path $Work 'optix'
$Official = Join-Path $Work "blender-$Version-windows-x64.zip"
$PackageName = "blender-$Version-gpu"
$Package = Join-Path $Work "package\$PackageName"
$Lib = 'lib/windows_x64'

# Áp cho mọi lệnh git trong script này, không đụng tới cấu hình git của máy.
$env:GIT_CONFIG_COUNT = '2'
$env:GIT_CONFIG_KEY_0 = 'core.autocrlf'
$env:GIT_CONFIG_VALUE_0 = 'false'
$env:GIT_CONFIG_KEY_1 = 'core.longpaths'
$env:GIT_CONFIG_VALUE_1 = 'true'

function Invoke-Tool {
  param([string]$Exe, [string[]]$Arguments)
  Write-Host "> $Exe $($Arguments -join ' ')"
  & $Exe @Arguments
  if ($LASTEXITCODE -ne 0) {
    throw "$Exe dừng với mã lỗi $LASTEXITCODE"
  }
}

function Get-File {
  # Mạng có thể ngắt giữa chừng nên thử lại vài lần.
  param([string]$Url, [string]$Path)
  foreach ($attempt in 1..5) {
    try {
      Invoke-Tool curl.exe @('-L', '--fail', '--silent', '--show-error', '-o', $Path, $Url)
      return
    }
    catch {
      Remove-Item -Force $Path -ErrorAction SilentlyContinue
      if ($attempt -eq 5) { throw }
      Write-Host "$_, thử lại sau $($attempt * 10) giây"
      Start-Sleep -Seconds ($attempt * 10)
    }
  }
}

function Get-Patches {
  Get-ChildItem -Path (Join-Path $Repo 'patches') -Filter '*.patch' -ErrorAction SilentlyContinue |
    Sort-Object Name
}

function Invoke-Fetch {
  New-Item -ItemType Directory -Force -Path $Work | Out-Null

  if (-not (Test-Path (Join-Path $Source '.git'))) {
    $env:GIT_LFS_SKIP_SMUDGE = '1'
    Invoke-Tool git @('clone', '--depth', '1', '--branch', "v$Version",
      'https://github.com/blender/blender.git', $Source)
  }
  $env:GIT_LFS_SKIP_SMUDGE = '1'

  # Kho trên GitHub chỉ có mã nguồn, dữ liệu lớn (LFS) nằm ở máy chủ của Blender.
  Invoke-Tool git @('-C', $Source, 'lfs', 'install', '--local')
  Invoke-Tool git @('-C', $Source, 'config', 'lfs.url',
    'https://projects.blender.org/blender/blender.git/info/lfs')
  Invoke-Tool git @('-C', $Source, 'lfs', 'pull', '--include', 'release/**,assets/**,scripts/**')

  # Thư viện dựng sẵn. Không tải phần debug để nhẹ hơn.
  $submodule = @('-C', $Source, '-c', "submodule.$Lib.update=checkout", 'submodule', 'update', '--init')
  try {
    Invoke-Tool git ($submodule + @('--depth', '1', $Lib))
  }
  catch {
    # Máy chủ có thể không cho tải nông đúng một commit.
    Invoke-Tool git ($submodule + @($Lib))
  }
  $lib_dir = Join-Path $Source $Lib
  Invoke-Tool git @('-C', $lib_dir, 'lfs', 'install', '--local')
  Invoke-Tool git @('-C', $lib_dir, 'lfs', 'pull', '--exclude', '*_d.lib,*_d.dll,*_d.pdb,*_debug.lib,*_debug.dll,*.pdb')
  Remove-Item -Recurse -Force (Join-Path $Source '.git/modules/lib/windows_x64/lfs') -ErrorAction SilentlyContinue

  # Header OptiX, cần để Cycles dùng được OptiX trên card RTX.
  if (-not (Test-Path (Join-Path $Optix 'include/optix.h'))) {
    Invoke-Tool git @('clone', '--depth', '1', '--branch', 'v8.0.0',
      'https://github.com/NVIDIA/optix-dev.git', $Optix)
  }

  # Áp bản vá lên source sạch, nên chạy lại script bao nhiêu lần cũng được.
  Invoke-Tool git @('-C', $Source, 'checkout', '-f', "v$Version", '--', 'source', 'intern', 'extern', 'scripts/startup', 'scripts/modules')
  Invoke-Tool git @('-C', $Source, 'clean', '-fdq', 'source', 'intern', 'extern')
  foreach ($patch in Get-Patches) {
    Invoke-Tool git @('-C', $Source, 'apply', '--whitespace=nowarn', $patch.FullName)
  }
  # Các file startup.blend trong scripts/startup vừa bị trả về dạng con trỏ LFS.
  Invoke-Tool git @('-C', $Source, 'lfs', 'checkout')
}

function Import-VisualStudio {
  if ($env:VSCMD_VER) {
    return
  }
  $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
  if (-not (Test-Path $vswhere)) {
    throw 'Không tìm thấy Visual Studio 2022. Cài "Desktop development with C++" rồi chạy lại.'
  }
  $vs = & $vswhere -latest -products * -version '[17.0,18.0)' `
    -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
  if (-not $vs) {
    throw 'Visual Studio 2022 chưa có bộ công cụ C++ (Desktop development with C++).'
  }
  $vcvars = Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
  cmd /c "`"$vcvars`" >nul && set" | ForEach-Object {
    if ($_ -match '^([^=]+)=(.*)$') {
      Set-Item -Path "env:$($Matches[1])" -Value $Matches[2]
    }
  }
}

function Find-ClangCl {
  # Bản chính thức build bằng clang-cl. Không có thì dùng cl.exe của Visual Studio.
  $candidates = @("$env:ProgramFiles\LLVM\bin\clang-cl.exe")
  if ($env:VCINSTALLDIR) {
    $candidates += Join-Path $env:VCINSTALLDIR 'Tools\Llvm\x64\bin\clang-cl.exe'
  }
  foreach ($exe in $candidates) {
    if (Test-Path $exe) {
      $text = (& $exe --version | Select-Object -First 1)
      if ($text -match 'version (\d+)\.' -and [int]$Matches[1] -ge 17) {
        return $exe
      }
    }
  }
  return $null
}

function Start-CompileCache {
  # Phải bật trước ninja, nếu không ninja sẽ chờ tiến trình này mãi.
  if (Get-Command sccache -ErrorAction SilentlyContinue) {
    # Windows PowerShell coi mọi dòng trên stderr là lỗi nếu chuyển hướng bằng 2>&1.
    cmd /c 'sccache --start-server >nul 2>&1'
    $global:LASTEXITCODE = 0
  }
}

function Invoke-Configure {
  Import-VisualStudio
  if ($Sccache) {
    Start-CompileCache
  }
  $arguments = @(
    '-S', $Source, '-B', $Build, '-G', 'Ninja',
    '-C', (Join-Path $Source 'build_files\cmake\config\blender_release.cmake'),
    '-DCMAKE_BUILD_TYPE=Release',
    # File .pdb chỉ cần tên hàm cho báo cáo lỗi, nên chỉ tạo lúc link, không thêm thông tin gỡ lỗi khi biên dịch.
    '-DWITH_WINDOWS_RELEASE_PDB=OFF',
    '-DPDB_INFO_OVERRIDE_LINKER_FLAGS=/DEBUG /OPT:REF /OPT:ICF /INCREMENTAL:NO',
    '-DWITH_GTESTS=OFF',
    # Kernel cho card NVIDIA lấy từ bản chính thức, không cần build lại.
    '-DWITH_CYCLES_CUDA_BINARIES=OFF',
    "-DOPTIX_ROOT_DIR=$($Optix -replace '\\', '/')",
    # Bản này nhắm vào card NVIDIA nên bỏ phần dành riêng cho AMD và Intel.
    '-DWITH_CYCLES_DEVICE_HIP=OFF', '-DWITH_CYCLES_DEVICE_HIPRT=OFF', '-DWITH_CYCLES_HIP_BINARIES=OFF',
    '-DWITH_CYCLES_DEVICE_ONEAPI=OFF', '-DWITH_CYCLES_ONEAPI_BINARIES=OFF'
  )
  if ($Sccache) {
    $arguments += '-DWITH_WINDOWS_SCCACHE=ON'
  }
  $clang = Find-ClangCl
  if ($clang) {
    $env:CC = $clang
    $env:CXX = $clang
    $env:CFLAGS = '-m64'
    $env:CXXFLAGS = '-m64'
  }
  Invoke-Tool cmake $arguments
}

function Invoke-Build {
  Import-VisualStudio
  Start-CompileCache
  Invoke-Tool ninja @('-C', $Build, 'blender')
  if (-not (Test-Path (Join-Path $Build 'bin\blender.exe'))) {
    throw 'Build xong nhưng không thấy blender.exe'
  }
  $symbols = Get-ChildItem -Recurse (Join-Path $Build 'source\creator') -Filter 'blender_private.pdb' | Select-Object -First 1
  if ($symbols) {
    Copy-Item -Force $symbols.FullName (Join-Path $Build 'bin\blender.pdb')
    Write-Host "blender.pdb: $([int]($symbols.Length / 1MB)) MB"
  }
  else {
    Write-Host 'Không thấy blender_private.pdb, báo cáo lỗi sẽ không có tên hàm.'
  }
}

function Invoke-Package {
  if (-not (Test-Path $Official)) {
    Get-File "https://download.blender.org/release/Blender$Series/blender-$Version-windows-x64.zip" $Official
  }
  $out = $Package
  Remove-Item -Recurse -Force (Split-Path $out) -ErrorAction SilentlyContinue
  New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null
  $unpack = Join-Path $Work 'unpack'
  Remove-Item -Recurse -Force $unpack -ErrorAction SilentlyContinue
  New-Item -ItemType Directory -Force -Path $unpack | Out-Null
  Invoke-Tool tar @('-xf', $Official, '-C', $unpack)
  Move-Item (Get-ChildItem $unpack | Select-Object -First 1).FullName $out

  Copy-Item -Force (Join-Path $Build 'bin\blender.exe') (Join-Path $out 'blender.exe')
  # blender.pdb của bản chính thức không khớp với blender.exe này và sẽ làm báo cáo lỗi ghi sai tên hàm.
  Remove-Item -Force (Join-Path $out 'blender.pdb') -ErrorAction SilentlyContinue
  if (Test-Path (Join-Path $Build 'bin\blender.pdb')) {
    Copy-Item -Force (Join-Path $Build 'bin\blender.pdb') $out
  }

  # Các file Python mà bản vá có sửa.
  $changed = & git -C $Source diff --name-only "v$Version" -- 'scripts/startup' 'scripts/modules'
  foreach ($file in ($changed | Where-Object { $_ -like '*.py' })) {
    $target = Join-Path $out (Join-Path $Series $file)
    New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
    Copy-Item -Force (Join-Path $Source $file) $target
  }

  # Thư mục "portable": giữ thiết lập của bản này tách riêng khỏi Blender đang cài trên máy.
  # Add-on nằm sẵn trong đó, chỉ cần bật lên.
  $addons = Join-Path $out 'portable\scripts\addons'
  New-Item -ItemType Directory -Force -Path $addons | Out-Null
  Copy-Item -Recurse -Force (Join-Path $Repo 'addon\gpu_nodes_helper') $addons

  # Hướng dẫn và bài kiểm tra để chạy trên máy có card thật.
  Copy-Item -Force (Join-Path $Repo 'package\*') $out
  $tests = Join-Path $out 'gpu-tests'
  New-Item -ItemType Directory -Force -Path $tests | Out-Null
  foreach ($name in 'run_all.py', 'compare_nodes.py', 'compare_sampling.py', 'compare_geometry.py',
    'compare_assets.py', 'benchmark.py') {
    Copy-Item -Force (Join-Path $Repo "ci\tests\$name") $tests
  }

  if ($NoZip) {
    Write-Host "Xong: $out"
    return
  }
  $zip = Join-Path $Work "$PackageName.zip"
  Remove-Item -Force $zip -ErrorAction SilentlyContinue
  Push-Location (Split-Path $out)
  try {
    Invoke-Tool tar @('-a', '-c', '-f', $zip, $PackageName)
  }
  finally {
    Pop-Location
  }
  Write-Host "Xong: $zip"
}

function Invoke-Test {
  # Máy của GitHub không có GPU nên dùng OpenGL phần mềm (Mesa), trong một bản sao riêng.
  $test = Join-Path $Work 'test'
  Remove-Item -Recurse -Force $test -ErrorAction SilentlyContinue
  Copy-Item -Recurse $Package $test
  $mesa = Join-Path $Work 'mesa'
  New-Item -ItemType Directory -Force -Path $mesa | Out-Null
  $archive = Join-Path $mesa 'mesa.7z'
  Get-File 'https://github.com/pal1000/mesa-dist-win/releases/download/26.3.3/mesa3d-26.3.3-release-msvc.7z' $archive
  Invoke-Tool 7z @('x', '-y', "-o$mesa", $archive)
  Copy-Item (Join-Path $mesa 'x64\*.dll') $test
  $env:GALLIUM_DRIVER = 'llvmpipe'
  $env:PYTHONDONTWRITEBYTECODE = '1'
  $blender = Join-Path $test 'blender.exe'
  $run_all = @('--background', '--factory-startup', '--python-exit-code', '1',
    '--python', (Join-Path $test 'gpu-tests\run_all.py'))
  function Test-Step {
    param([string]$Name, [string[]]$Arguments, [string]$Exe = $blender)
    Write-Host "=== $Name"
    try { Invoke-Tool $Exe $Arguments }
    catch { Write-Host $_; $script:failed += $Name }
  }
  $script:failed = @()

  Test-Step 'Add-on' @('--background', '--python-exit-code', '1', '--python', (Join-Path $Repo 'ci\tests\addon.py'))

  # So phần chạy trên CPU với blender.exe của bản chính thức.
  $original = Join-Path $test 'blender_original.exe'
  $unpack = Join-Path $Work 'original'
  New-Item -ItemType Directory -Force -Path $unpack | Out-Null
  Invoke-Tool tar @('-xf', $Official, '-C', $unpack, '--strip-components', '1', "blender-$Version-windows-x64/blender.exe")
  Copy-Item (Join-Path $unpack 'blender.exe') $original
  $subdivision = @('--background', '--factory-startup', '--python-exit-code', '1',
    '--python', (Join-Path $Repo 'ci\tests\subdivision.py'), '--')
  $expected = Join-Path $Work 'subdivision.npz'
  Test-Step 'Subdivision, bản gốc' ($subdivision + @('record', $expected)) $original
  Test-Step 'Subdivision, bản đã vá' ($subdivision + @('compare', $expected))

  # Những phần chạy trên CPU phải cho kết quả giống bản gốc từng bit.
  $nearest = @('--background', '--factory-startup', '--python-exit-code', '1',
    '--python', (Join-Path $Repo 'ci\tests\nearest_cases.py'), '--')
  $nearest_original = Join-Path $Work 'nearest_original.npz'
  $nearest_patched = Join-Path $Work 'nearest_patched.npz'
  Test-Step 'Điểm gần nhất, bản gốc' ($nearest + @('--out', $nearest_original)) $original
  Test-Step 'Điểm gần nhất, bản đã vá' ($nearest + @('--out', $nearest_patched))
  Test-Step 'Điểm gần nhất, so sánh' ($nearest + @('--compare', $nearest_original, $nearest_patched))
  $steps = @('--background', '--factory-startup', '--python-exit-code', '1',
    '--python', (Join-Path $Repo 'ci\tests\many_steps.py'), '--')
  $steps_original = Join-Path $Work 'steps.npz'
  Test-Step 'Nhiều bước nhỏ, bản gốc' ($steps + @('record', $steps_original)) $original
  Test-Step 'Nhiều bước nhỏ, bản đã vá' ($steps + @('compare', $steps_original))

  Test-Step 'Automatic' @('--background', '--factory-startup', '--python-exit-code', '1',
    '--python', (Join-Path $Repo 'ci\tests\automatic_device.py'))
  Test-Step 'OpenGL' $run_all
  if ($env:GITHUB_ACTIONS) {
    # Trình điều khiển Vulkan phần mềm phải đăng ký trong registry, nên chỉ làm trên máy ảo của GitHub.
    $key = 'HKLM:\SOFTWARE\Khronos\Vulkan\Drivers'
    if (-not (Test-Path $key)) {
      New-Item -Force -Path $key | Out-Null
    }
    New-ItemProperty -Force -Path $key -Name (Join-Path $test 'lvp_icd.x86_64.json') -Value 0 -PropertyType DWord | Out-Null
    Copy-Item (Join-Path $mesa 'x64\*.json') $test
    Test-Step 'Vulkan' ($run_all + @('--', '--gpu-backend', 'vulkan'))
  }
  # Mở cửa sổ thật để thử phần vẽ trong viewport.
  Test-Step 'Viewport' @('--factory-startup', '--window-geometry', '0', '0', '1200', '800',
    '--python', (Join-Path $Repo 'ci\tests\viewport_subdivision.py'))
  Test-Step 'Kéo vật' @('--factory-startup', '--enable-event-simulate', '--window-geometry', '0', '0', '1200', '800',
    '--python', (Join-Path $Repo 'ci\tests\pause_while_moving.py'))
  if ($script:failed) {
    throw "Chưa đạt: $($script:failed -join ', ')"
  }
}

switch ($Stage) {
  'fetch' { Invoke-Fetch }
  'configure' { Invoke-Configure }
  'build' { Invoke-Build }
  'package' { Invoke-Package }
  'test' { Invoke-Test }
  'all' {
    Invoke-Fetch
    Invoke-Configure
    Invoke-Build
    Invoke-Package
  }
}
