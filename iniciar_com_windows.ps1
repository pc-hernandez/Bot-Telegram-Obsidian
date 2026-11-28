# Cria um atalho na pasta Inicializar do Windows que roda o bot em segundo plano (sem janela).
# Para desfazer:  powershell -ExecutionPolicy Bypass -File .\iniciar_com_windows.ps1 -Remover
param([switch]$Remover)

$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$atalho = Join-Path ([Environment]::GetFolderPath('Startup')) 'Bot Telegram Notas.lnk'

if ($Remover) {
    Remove-Item $atalho -ErrorAction SilentlyContinue
    Write-Host "Atalho removido: $atalho"
    exit
}

$pythonw = Join-Path $dir '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "Não achei $pythonw. Rode a instalação do README primeiro." }

$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($atalho)
$lnk.TargetPath = $pythonw
$lnk.Arguments = '"' + (Join-Path $dir 'bot.py') + '"'
$lnk.WorkingDirectory = $dir
$lnk.WindowStyle = 7
$lnk.Save()
Write-Host "Atalho criado: $atalho"
