@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "ROOT_DIR=%~dp0"
set "PY_EXE="

if exist "%ROOT_DIR%_invest_env\python.exe" set "PY_EXE=%ROOT_DIR%_invest_env\python.exe"
if not defined PY_EXE (
    for %%H in (HKCU HKLM) do (
        if not defined PY_EXE (
            set "PRO_DIR="
            for /f "tokens=2,*" %%A in ('reg query "%%H\SOFTWARE\ESRI\ArcGISPro" /v InstallDir 2^>nul ^| findstr /i "InstallDir"') do set "PRO_DIR=%%B"
            if defined PRO_DIR if exist "!PRO_DIR!bin\Python\envs\arcgispro-py3\python.exe" set "PY_EXE=!PRO_DIR!bin\Python\envs\arcgispro-py3\python.exe"
        )
    )
)
if not defined PY_EXE set "PY_EXE=python"

echo 请选择迁移打包模式:
echo   [1] 完整离线便携包 (包含 _invest_env，拷贝到无网电脑解压即用)
echo   [2] 轻量源码包 (不含 _invest_env，体积小，目标电脑运行“一键初始化环境.bat”联网安装)
set /p CHOICE="请输入 1 或 2 (默认 1): "
if "%CHOICE%"=="2" (
    set "MODE=lite"
) else (
    set "MODE=full"
)
echo [InVEST_Pro] 正在打包 (%MODE%)...
"%PY_EXE%" "%ROOT_DIR%scripts\pack_for_transfer.py" --mode %MODE%
pause
