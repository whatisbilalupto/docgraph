@echo off
setlocal
if defined MOCK_DITA_PYTHON (
    "%MOCK_DITA_PYTHON%" "%~dp0mock_dita.py" %*
) else (
    python "%~dp0mock_dita.py" %*
)
exit /b %ERRORLEVEL%
