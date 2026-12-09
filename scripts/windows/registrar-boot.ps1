# Registra a tarefa "BCK-Inicializacao", que roda bck-boot.ps1 a cada boot do Windows,
# mesmo sem ninguém conectado (tipo S4U: não guarda senha). Rode no PowerShell como administrador:
#   powershell -ExecutionPolicy Bypass -File .\scripts\windows\registrar-boot.ps1
param([string]$Distro = "Ubuntu-24.04", [switch]$TestarAgora)

$ErrorActionPreference = "Stop"
$destino = "C:\ProgramData\BCK"
New-Item -ItemType Directory -Force -Path $destino | Out-Null
Copy-Item -Force (Join-Path $PSScriptRoot "bck-boot.ps1") (Join-Path $destino "bck-boot.ps1")

$usuario = "$env:USERDOMAIN\$env:USERNAME"
$acao = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$destino\bck-boot.ps1`" -Distro $Distro"
$gatilho = New-ScheduledTaskTrigger -AtStartup
$gatilho.Delay = "PT30S"   # espera a rede do Windows subir
$principal = New-ScheduledTaskPrincipal -UserId $usuario -LogonType S4U -RunLevel Highest
$config = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName "BCK-Inicializacao" -Action $acao -Trigger $gatilho -Principal $principal -Settings $config -Description "Liga o WSL/Docker no boot e atualiza o redirecionamento das portas 80/443 (BCK Finance e demais sistemas no WSL)" -Force | Out-Null
Write-Host "Tarefa BCK-Inicializacao registrada para $usuario (roda no boot, sem precisar de login)." -ForegroundColor Green

if ($TestarAgora) {
    Start-ScheduledTask -TaskName "BCK-Inicializacao"
    Start-Sleep -Seconds 20
    Write-Host "--- C:\ProgramData\BCK\boot.log ---"
    Get-Content "$destino\boot.log" -Tail 15
}
