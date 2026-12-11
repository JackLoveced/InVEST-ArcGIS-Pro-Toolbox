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
if not defined PY_EXE set "PY_EXE=python"

echo [InVEST_Pro] 使用 Python: "%PY_EXE%"
echo [InVEST_Pro] 正在初始化/修复独立 InVEST 运行环境 (_invest_env)...
"%PY_EXE%" "%ROOT_DIR%scripts\setup_invest_env.py" %*
if errorlevel 1 (
    echo [ERROR] 环境初始化失败。
    pause
    exit /b 1
)
echo [InVEST_Pro] 正在刷新模型清单与帮助元数据...
"%PY_EXE%" "%ROOT_DIR%scripts\build_manifest.py"
if errorlevel 1 (
    echo [ERROR] 清单或元数据生成失败。
    pause
    exit /b 1
)
echo [InVEST_Pro] 全部完成！请在 ArcGIS Pro 中添加 "%ROOT_DIR%InVEST_Pro.pyt"。
pause
