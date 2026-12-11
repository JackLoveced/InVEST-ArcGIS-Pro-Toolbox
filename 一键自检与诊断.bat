@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "ROOT_DIR=%~dp0"
set "PY_EXE="

for %%H in (HKCU HKLM) do (
    if not defined PY_EXE (
        set "PRO_ROOT="
        set "PRO_ENV="
        set "PRO_DIR="
        for /f "tokens=2,*" %%A in ('reg query "%%H\SOFTWARE\ESRI\ArcGISPro" /v PythonCondaRoot 2^>nul ^| findstr /i "PythonCondaRoot"') do set "PRO_ROOT=%%B"
        for /f "tokens=2,*" %%A in ('reg query "%%H\SOFTWARE\ESRI\ArcGISPro" /v PythonCondaEnv 2^>nul ^| findstr /i "PythonCondaEnv"') do set "PRO_ENV=%%B"
        for /f "tokens=2,*" %%A in ('reg query "%%H\SOFTWARE\ESRI\ArcGISPro" /v InstallDir 2^>nul ^| findstr /i "InstallDir"') do set "PRO_DIR=%%B"
        if defined PRO_ROOT if defined PRO_ENV (
            if exist "!PRO_ROOT!\envs\!PRO_ENV!\python.exe" set "PY_EXE=!PRO_ROOT!\envs\!PRO_ENV!\python.exe"
        )
        if not defined PY_EXE if defined PRO_DIR (
            if exist "!PRO_DIR!bin\Python\envs\arcgispro-py3\python.exe" set "PY_EXE=!PRO_DIR!bin\Python\envs\arcgispro-py3\python.exe"
        )
    )
)
if not defined PY_EXE if exist "%ROOT_DIR%_invest_env\python.exe" set "PY_EXE=%ROOT_DIR%_invest_env\python.exe"
if not defined PY_EXE set "PY_EXE=python"

echo [InVEST_Pro] 使用 Python: "%PY_EXE%"
"%PY_EXE%" "%ROOT_DIR%scripts\diagnose_portable.py"
set "EXIT_CODE=%errorlevel%"
echo.
if "%EXIT_CODE%"=="0" (
    echo [完成] 可在 ArcGIS Pro 中添加 "%ROOT_DIR%InVEST_Pro.pyt" 直接使用。
) else (
    echo [提示] 自检未完全通过，请查看上方输出或运行“一键初始化环境.bat”。
)
pause
exit /b %EXIT_CODE%
