@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "OUT=ket-qua-kiem-tra.txt"
set "TEST=blender.exe --background --factory-startup --console-crash-handler --python-exit-code 1 --python gpu-tests\run_all.py"
echo So ket qua GPU voi CPU va do toc do. Mat vai phut, dung dong cua so nay.
echo [1/3] OpenGL...
%TEST% > "%OUT%" 2>&1
set "OPENGL=%ERRORLEVEL%"
echo [2/3] Vulkan...
%TEST% -- --gpu-backend vulkan >> "%OUT%" 2>&1
set "VULKAN=%ERRORLEVEL%"
echo [3/3] Do toc do...
blender.exe --background --console-crash-handler --python gpu-tests\benchmark.py >> "%OUT%" 2>&1
echo.
if "%OPENGL%"=="0" (echo OpenGL: GPU va CPU cho cung ket qua.) else (echo OpenGL: co phep tinh chua khop hoac bi loi.)
if "%VULKAN%"=="0" (echo Vulkan: GPU va CPU cho cung ket qua.) else (echo Vulkan: co phep tinh chua khop hoac bi loi.)
echo Chi tiet nam trong file %OUT%. Neu co loi, hay gui file nay de kiem tra.
start "" notepad "%OUT%"
pause
