@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || goto :foldererror
if not exist "HxTruong_Studio.py" goto :foldererror
if not exist "requirements.txt" goto :foldererror
set "PYTHONHOME="
set "PYTHONPATH="
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYLAUNCHER_ALWAYS_INSTALL="
set "RUNPY="
set "CHECK=import sys,struct,venv,ensurepip;sys.exit(0 if sys.version_info[:2] in [(3,10),(3,11),(3,12),(3,13),(3,14)] and struct.calcsize('P')==8 else 1)"
for %%D in (.venv .masklab-env .masklab-env-2) do (
    if exist "%%D\Scripts\python.exe" (
        "%%D\Scripts\python.exe" -I -c "import sys;sys.exit(0 if sys.prefix!=sys.base_prefix else 1)" >nul 2>&1
        if not errorlevel 1 (
            "%%D\Scripts\python.exe" -I -c "%CHECK%" >nul 2>&1
            if not errorlevel 1 (
                set "RUNPY=%%D\Scripts\python.exe"
                goto :ready
            )
        )
    )
)
set "TARGET="
for %%D in (.venv .masklab-env .masklab-env-2) do if not exist "%%D" if not defined TARGET set "TARGET=%%D"
if not defined TARGET goto :occupied
echo Searching for a working 64-bit Python...
for %%V in (312 311 310 313 314) do (
    for %%P in ("%LocalAppData%\Programs\Python\Python%%V\python.exe" "%ProgramFiles%\Python%%V\python.exe" "%SystemDrive%\Python%%V\python.exe") do (
        if exist "%%~P" (
            "%%~P" -I -c "%CHECK%" >nul 2>&1
            if not errorlevel 1 (
                set "BASE=%%~P"
                goto :create
            )
        )
    )
)
for /f "delims=" %%P in ('where.exe python.exe 2^>nul ^| findstr.exe /i /v /l /c:"WindowsApps"') do (
    "%%P" -I -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 (
        set "BASE=%%P"
        goto :create
    )
)
where.exe py.exe >nul 2>&1
if errorlevel 1 goto :missing
for %%V in (3.12 3.11 3.10 3.13 3.14) do (
    py -%%V -I -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 (
        echo Creating %TARGET% with py -%%V
        py -%%V -I -m venv "%TARGET%"
        if errorlevel 1 goto :failed
        goto :created
    )
)
goto :missing
:create
echo Using "%BASE%"
"%BASE%" -I -m venv "%TARGET%"
if errorlevel 1 goto :failed
:created
set "RUNPY=%TARGET%\Scripts\python.exe"
:ready
"%RUNPY%" -I -c "import sys;print(sys.executable,sys.version)"
if errorlevel 1 goto :failed
"%RUNPY%" -I -c "import onnxruntime,cv2,numpy,PIL,PyQt6.QtWidgets" >nul 2>&1
if not errorlevel 1 goto :launch
"%RUNPY%" -I -m pip --version >nul 2>&1
if errorlevel 1 "%RUNPY%" -I -m ensurepip
"%RUNPY%" -I -m pip install -r requirements.txt
if errorlevel 1 goto :failed
:launch
"%RUNPY%" HxTruong_Studio.py %*
if errorlevel 1 goto :failed
popd
exit /b 0
:missing
echo No working 64-bit Python 3.10-3.14 with venv found.
echo Install Python 3.12 x64 with pip and Add Python to PATH, then try again.
where.exe python.exe
py -0p
goto :failed
:occupied
echo No working local environment. Extract the app to a fresh folder.
goto :failed
:foldererror
echo Extract the full ZIP. Put this file next to HxTruong_Studio.py and requirements.txt.
pause
exit /b 1
:failed
echo Crop_print stopped. Please copy the error above.
popd
pause
exit /b 1
