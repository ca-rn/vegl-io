@echo off
rem Compila Veglio.exe con il compilatore C# incluso in Windows (.NET Framework 4.8).
rem Le librerie WebView2 di Microsoft (pacchetto NuGet Microsoft.Web.WebView2, licenza in lib\LICENSE.txt)
rem sono nella cartella lib e vengono copiate accanto all'exe.
setlocal
cd /d "%~dp0"
set CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe
if not exist "%CSC%" set CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe
"%CSC%" /nologo /target:winexe /optimize+ /platform:x64 /win32icon:veglio.ico /out:Veglio.exe ^
  /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:Microsoft.CSharp.dll ^
  /r:lib\Microsoft.Web.WebView2.Core.dll /r:lib\Microsoft.Web.WebView2.WinForms.dll ^
  Veglio.cs
if errorlevel 1 exit /b 1
copy /y lib\Microsoft.Web.WebView2.Core.dll . >nul
copy /y lib\Microsoft.Web.WebView2.WinForms.dll . >nul
copy /y lib\WebView2Loader.dll . >nul
echo Creato: %~dp0Veglio.exe
