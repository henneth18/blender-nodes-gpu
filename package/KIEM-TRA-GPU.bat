@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "OUT=ket-qua-kiem-tra.txt"
echo Dang so ket qua GPU voi CPU va do toc do. Mat vai phut, dung dong cua so nay.
blender.exe --background --factory-startup --python-exit-code 1 --python "gpu-tests\run_all.py" > "%OUT%" 2>&1
set "CODE=%ERRORLEVEL%"
blender.exe --background --python "gpu-tests\benchmark.py" >> "%OUT%" 2>&1
echo.
if "%CODE%"=="0" (
  echo KET QUA: GPU va CPU cho cung ket qua.
) else (
  echo KET QUA: co phep tinh chua khop hoac bi loi. Hay gui file %OUT% de kiem tra.
)
echo Chi tiet nam trong file %OUT%
start "" notepad "%OUT%"
pause
