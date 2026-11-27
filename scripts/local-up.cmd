@echo off
rem Runs scripts\local-up.sh with Git Bash. In the Windows Command Prompt, plain "bash" is WSL, which
rem cannot run it.
rem   scripts\local-up.cmd you@example.com     start everything
rem   scripts\local-up.cmd down                stop
setlocal
set "GITBASH=%ProgramFiles%\Git\bin\bash.exe"
if not exist "%GITBASH%" set "GITBASH=%ProgramFiles(x86)%\Git\bin\bash.exe"
if not exist "%GITBASH%" set "GITBASH=%LocalAppData%\Programs\Git\bin\bash.exe"
if not exist "%GITBASH%" (
  echo Git Bash was not found. Install Git for Windows from https://git-scm.com/download/win
  exit /b 1
)
"%GITBASH%" "%~dp0local-up.sh" %*
