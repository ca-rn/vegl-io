@echo off
rem Compila Veglio.exe con il compilatore C# incluso in Windows (.NET Framework 4.8): nessun download.
setlocal
cd /d "%~dp0"
set CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe
if not exist "%CSC%" set CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe
"%CSC%" /nologo /target:winexe /optimize+ /platform:anycpu /win32icon:veglio.ico /out:Veglio.exe ^
  /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:Microsoft.CSharp.dll ^
  Veglio.cs
if errorlevel 1 exit /b 1
echo Creato: %~dp0Veglio.exe
