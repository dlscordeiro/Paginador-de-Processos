@echo off
chcp 65001 >nul
echo Gerando executavel PaginadorProcessos.exe...
python -m PyInstaller --clean --noconfirm --onefile --noconsole --collect-all pymupdf --name "PaginadorProcessos" paginador_processos.py
echo.
if exist "dist\PaginadorProcessos.exe" (
    echo Concluido! O arquivo esta em: dist\PaginadorProcessos.exe
) else (
    echo Ocorreu um erro ao gerar o executavel. Verifique se o PyInstaller esta instalado.
)
pause
