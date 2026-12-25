@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "PY_CMD="
set "PY_ARG="
if defined PYSHELF_PYTHON (
    set "PY_CMD=%PYSHELF_PYTHON%"
    goto :build
)
if exist ".venv-build\Scripts\python.exe" (
    set "PY_CMD=%CD%\.venv-build\Scripts\python.exe"
    goto :build
)
if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=%CD%\.venv\Scripts\python.exe"
    goto :build
)
py -3.12 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py"
    set "PY_ARG=-3.12"
    goto :build
)
python -c "import sys;sys.exit(sys.version_info[:2] < (3,10))" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=python"
    goto :build
)
py -3 -c "import sys;sys.exit(sys.version_info[:2] < (3,10))" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py"
    set "PY_ARG=-3"
    goto :build
)
echo [ERROR] Install 64-bit Python 3.12 or set PYSHELF_PYTHON to python.exe.
set "RC=1"
goto :done

:build
"%PY_CMD%" %PY_ARG% -X utf8 -B "scripts\build_exe.py" %*
set "RC=%ERRORLEVEL%"
:done
if not "%RC%"=="0" echo [ERROR] Build failed. Check build\build.log and the console above.
popd
if /I not "%~1"=="--no-pause" if /I not "%~2"=="--no-pause" pause
exit /b %RC%
