@echo off
call "C:\Program Files\Microsoft Visual Studio\18\Insiders\VC\Auxiliary\Build\vcvars64.bat" >nul
if not exist "%~dp0..\bin" mkdir "%~dp0..\bin"
cl /nologo /O2 /W3 /Fe"%~dp0..\bin\pobhost.exe" /Fo"%~dp0..\bin\\" "%~dp0pobhost.c"
