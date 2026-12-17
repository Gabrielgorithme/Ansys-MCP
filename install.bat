@echo off
setlocal EnableExtensions
title Ansys MCP for Claude - installer
echo.
echo  ===========================================================
echo   Ansys MCP for Claude Desktop - installer
echo   Workbench + Mechanical, and Fluent
echo  ===========================================================
echo.

rem ---- 1. Must be run from the extracted folder, not from inside the ZIP ----
if not exist "%~dp0install.py" goto :not_extracted
if not exist "%~dp0fluent\install.py" goto :not_extracted

rem ---- 2. Copy everything to a permanent folder: %USERPROFILE%\Ansys-MCP ----
set "TARGET=%USERPROFILE%\Ansys-MCP"
if /i "%~dp0"=="%TARGET%\" (
    echo  [1/4] Already running from %TARGET% - nothing to copy.
) else (
    echo  [1/4] Copying the files to %TARGET% ...
    robocopy "%~dp0." "%TARGET%" /E /XD .git __pycache__ /NFL /NDL /NJH /NJS /NP >nul
    if errorlevel 8 goto :copy_failed
    echo        Done. You can delete the downloaded ZIP and folder afterwards.
)
echo.

rem ---- 3. Find a Python: the one bundled with Ansys first, so nothing has to be installed ----
echo  [2/4] Looking for Python ...
set "PY="
set "REL=commonfiles\CPython\3_10\winx64\Release\python\python.exe"
for /f "tokens=1,* delims==" %%A in ('set AWP_ROOT 2^>nul') do (
    if exist "%%B\%REL%" set "PY=%%B\%REL%"
)
if not defined PY for /d %%D in ("C:\Program Files\ANSYS Inc\v*" "C:\Program Files\ANSYS Inc\ANSYS Student\v*") do (
    if exist "%%D\%REL%" set "PY=%%D\%REL%"
)
if not defined PY for /f "delims=" %%P in ('where python 2^>nul') do if not defined PY set "PY=%%P"
if not defined PY goto :no_python
echo        Using "%PY%"
echo.

rem ---- 4. Register the two MCP servers in Claude Desktop ----
echo  [3/4] Installing the Workbench + Mechanical server ...
"%PY%" "%TARGET%\install.py"
if errorlevel 1 (
    echo.
    echo  !! The Workbench part failed - see the message above.
    set "FAILED=1"
)
echo.
echo  [4/4] Installing the Fluent server ...
"%PY%" "%TARGET%\fluent\install.py"
if errorlevel 1 (
    echo.
    echo  !! The Fluent part failed - see the message above. Workbench can still work.
    set "FAILED=1"
)
echo.

echo  ===========================================================
if defined FAILED (
    echo   Finished, but with an error above. Send a screenshot of
    echo   this window to whoever gave you this.
) else (
    echo   All done!
)
echo  ===========================================================
echo.
echo   What to do now:
echo    1. Quit Claude COMPLETELY: right-click the Claude icon next
echo       to the clock, bottom right, and choose Quit.
echo       Closing the window with the X is NOT enough.
echo    2. Open Claude again and start a NEW chat.
echo    3. For Workbench: open it with the new desktop shortcut
echo       "Ansys Workbench + Claude", then ask Claude: ansys_ping
echo    4. For Fluent: just ask Claude: fluent_status
echo       then "launch Fluent in 2D" or similar.
echo.
echo   Do not move or delete the folder %TARGET%
echo   Claude runs the servers from there.
echo.
pause
exit /b 0

:not_extracted
echo  !! This file was opened from inside the ZIP.
echo.
echo     1. Close this window.
echo     2. Right-click the downloaded ZIP and choose "Extract All...", then "Extract".
echo     3. Open the extracted folder and double-click install.bat again.
echo.
pause
exit /b 1

:copy_failed
echo  !! Could not copy the files to %TARGET%.
echo     Close any window or program that has that folder open, then try again.
echo.
pause
exit /b 1

:no_python
echo  !! No Python found.
echo     This normally comes with Ansys, in
echo     C:\Program Files\ANSYS Inc\...\commonfiles\CPython\3_10
echo     Check that Ansys is installed - tested with Ansys 2026 R1. Otherwise install
echo     Python 3 from python.org, tick "Add python.exe to PATH" during setup,
echo     then run install.bat again.
echo.
pause
exit /b 1
