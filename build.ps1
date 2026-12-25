# Builds dist\MLM2Pro-GSPro-Connector-AutoSwitch.exe
Set-Location $PSScriptRoot
.\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile -w `
    --name MLM2Pro-GSPro-Connector-AutoSwitch --collect-all winrt --hidden-import winocr `
    .\MLM2Pro-GSPro-Connector.py
exit $LASTEXITCODE
