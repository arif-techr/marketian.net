@echo off
rem Runs scripts\setup-mail.sh with Git Bash (plain "bash" in the Command Prompt is WSL).
rem   scripts\setup-mail.cmd you@gmail.com
setlocal
set "GITBASH=%ProgramFiles%\Git\bin\bash.exe"
if not exist "%GITBASH%" set "GITBASH=%ProgramFiles(x86)%\Git\bin\bash.exe"
if not exist "%GITBASH%" set "GITBASH=%LocalAppData%\Programs\Git\bin\bash.exe"
if not exist "%GITBASH%" (
  echo Git Bash was not found. Install Git for Windows from https://git-scm.com/download/win
  exit /b 1
)
"%GITBASH%" "%~dp0setup-mail.sh" %*
