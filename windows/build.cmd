@echo off
rem Compila Alarmio.exe con il compilatore C# incluso in Windows (.NET Framework 4.8): nessun download.
setlocal
cd /d "%~dp0"
set CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe
if not exist "%CSC%" set CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe
"%CSC%" /nologo /target:winexe /optimize+ /platform:anycpu /win32icon:alarmio.ico /out:Alarmio.exe ^
  /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:Microsoft.CSharp.dll ^
  Alarmio.cs
if errorlevel 1 exit /b 1
echo Creato: %~dp0Alarmio.exe
