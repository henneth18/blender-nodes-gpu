<#
.SYNOPSIS
  Build Blender 5.2.6 LTS cho Windows x64, có áp các bản vá trong thư mục patches.

.DESCRIPTION
  Các bước: tải source và thư viện chính thức, áp bản vá, build blender.exe,
  rồi ghép vào bản portable chính thức 5.2.6 (nhờ vậy vẫn có đủ kernel OptiX/CUDA của Cycles).

  Máy tự build cần: Visual Studio 2022 (hoặc Build Tools) với "Desktop development with C++",
  Git, và khoảng 60 GB trống. CMake và Ninja có sẵn trong Visual Studio.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File build_windows.ps1
#>
param(
  [ValidateSet('all', 'fetch', 'configure', 'build', 'package')]
  [string]$Stage = 'all',
  [string]$Work = "$env:SystemDrive\blender-gpu-build",
  [switch]$Sccache
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Version = '5.2.6'
$Series = '5.2'
$Repo = $PSScriptRoot
$Source = Join-Path $Work 'blender'
$Build = Join-Path $Work 'build'
$Optix = Join-Path $Work 'optix'
$Official = Join-Path $Work "blender-$Version-windows-x64.zip"
$PackageName = "blender-$Version-gpu-nodes-windows-x64"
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
    & sccache --start-server 2>&1 | Out-Null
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
    '-DWITH_WINDOWS_RELEASE_PDB=OFF',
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
}

function Invoke-Package {
  if (-not (Test-Path $Official)) {
    Invoke-Tool curl.exe @('-L', '--fail', '--retry', '5', '-o', $Official,
      "https://download.blender.org/release/Blender$Series/blender-$Version-windows-x64.zip")
  }
  $out = Join-Path $Work $PackageName
  Remove-Item -Recurse -Force $out -ErrorAction SilentlyContinue
  $unpack = Join-Path $Work 'unpack'
  Remove-Item -Recurse -Force $unpack -ErrorAction SilentlyContinue
  New-Item -ItemType Directory -Force -Path $unpack | Out-Null
  Invoke-Tool tar @('-xf', $Official, '-C', $unpack)
  Move-Item (Get-ChildItem $unpack | Select-Object -First 1).FullName $out

  Copy-Item -Force (Join-Path $Build 'bin\blender.exe') (Join-Path $out 'blender.exe')

  # Các file Python mà bản vá có sửa.
  $changed = & git -C $Source diff --name-only "v$Version" -- 'scripts/startup' 'scripts/modules'
  foreach ($file in ($changed | Where-Object { $_ -like '*.py' })) {
    $target = Join-Path $out (Join-Path $Series $file)
    New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
    Copy-Item -Force (Join-Path $Source $file) $target
  }

  # Thư mục "portable": giữ thiết lập của bản này tách riêng khỏi Blender đang cài trên máy.
  New-Item -ItemType Directory -Force -Path (Join-Path $out 'portable') | Out-Null
  $zip = Join-Path $Work "$PackageName.zip"
  Remove-Item -Force $zip -ErrorAction SilentlyContinue
  Push-Location $Work
  try {
    Invoke-Tool tar @('-a', '-c', '-f', $zip, $PackageName)
  }
  finally {
    Pop-Location
  }
  Write-Host "Xong: $zip"
}

switch ($Stage) {
  'fetch' { Invoke-Fetch }
  'configure' { Invoke-Configure }
  'build' { Invoke-Build }
  'package' { Invoke-Package }
  'all' {
    Invoke-Fetch
    Invoke-Configure
    Invoke-Build
    Invoke-Package
  }
}
