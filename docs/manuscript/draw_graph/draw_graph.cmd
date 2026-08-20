@echo off
setlocal
set "TOOL_DIRECTORY=%~dp0"
set "PYTHON_EXE=%TOOL_DIRECTORY%..\..\..\.venv\Scripts\python.exe"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "%PYTHON_EXE%" (
  echo Project Python was not found at "%PYTHON_EXE%" 1>&2
  exit /b 1
)
"%PYTHON_EXE%" "%TOOL_DIRECTORY%draw_graph.py" %*
exit /b %errorlevel%
