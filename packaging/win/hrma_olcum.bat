@echo off
rem HRMA olcum paketi (Windows). Yonerge: app\hrma\olcum\OKU_BENI_TR.md
rem Kurulu HRMA'nin kendi Python'unu kullanir; ag baglantisi istemez.
rem   hrma_olcum.bat              -> Belgeler\HRMA\olcum
rem   hrma_olcum.bat D:\klasor    -> D:\klasor
rem Bu dosya ASCII'dir: cmd.exe UTF-8 toplu is dosyasini yanlis okuyabilir.
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "KOK=%~dp0.."
set "PY=%KOK%\python\python.exe"
if not exist "%PY%" (
  echo HATA: HRMA Python'u bulunamadi: %PY%
  echo Bu dosya kurulu HRMA klasorundeki app\ altindan calistirilmalidir.
  pause
  exit /b 9
)
set "HEDEF=%~1"
if "%HEDEF%"=="" set "HEDEF=%USERPROFILE%\Documents\HRMA\olcum"
"%PY%" -m hrma.olcum --out "%HEDEF%"
set "KOD=%ERRORLEVEL%"
echo.
echo Olcum klasoru: %HEDEF%
if exist "%HEDEF%" start "" "%HEDEF%"
pause
exit /b %KOD%
