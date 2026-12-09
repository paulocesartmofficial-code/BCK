# BCK Finance — inicialização no boot do Windows (VM com WSL2).
# Executado pela tarefa agendada "BCK-Inicializacao" (ver registrar-boot.ps1). Faz duas coisas:
#  1. liga o Ubuntu do WSL e o mantém ligado (o systemd sobe o Docker, e os containers voltam
#     sozinhos pela política restart: unless-stopped — BCK e os outros sistemas da máquina);
#  2. o IP interno do WSL muda a cada boot: atualiza os redirecionamentos de porta do Windows
#     (netsh portproxy) que apontavam para o IP antigo do WSL. Regras para outros destinos não são tocadas.
param([string]$Distro = "Ubuntu-24.04")

$ErrorActionPreference = "Continue"
$logDir = "C:\ProgramData\BCK"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "boot.log"
function Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Out-File -FilePath $log -Append -Encoding utf8 }

Log "início (distro $Distro, usuário $env:USERNAME)"

# 1) liga o WSL e mantém um processo vivo para a VM do WSL não desligar por ociosidade
$keep = Start-Process -FilePath "wsl.exe" -ArgumentList @("-d", $Distro, "-u", "root", "--exec", "/bin/sh", "-c", "exec sleep infinity") -WindowStyle Hidden -PassThru
Log "processo de manutenção do WSL: PID $($keep.Id)"

$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    $st = (& wsl.exe -d $Distro -u root -- systemctl is-active docker 2>$null | Out-String).Trim()
    if ($st -eq "active") { $ok = $true; break }
    Start-Sleep -Seconds 3
}
if (-not $ok) { Log "ERRO: Docker não ficou ativo no WSL em 180 s"; exit 1 }
Log "Docker ativo no WSL"

# 2) IP atual do WSL e atualização dos redirecionamentos de porta
$ip = ((& wsl.exe -d $Distro -u root -- hostname -I | Out-String).Trim() -split '\s+')[0]
if ($ip -notmatch '^\d+\.\d+\.\d+\.\d+$') { Log "ERRO: IP do WSL não encontrado ('$ip')"; exit 1 }
Log "IP do WSL: $ip"

$linhas = & netsh interface portproxy show v4tov4
foreach ($l in $linhas) {
    if ($l -match '^\s*(\S+)\s+(\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+)\s*$') {
        $la, $lp, $ca, $cp = $Matches[1], $Matches[2], $Matches[3], $Matches[4]
        # só regras que apontam para a faixa privada usada pelo WSL (172.16.0.0/12) e com IP desatualizado
        $oct = [int]($ca.Split('.')[1])
        if ($ca.StartsWith("172.") -and $oct -ge 16 -and $oct -le 31 -and $ca -ne $ip -and -not $ca.EndsWith(".1")) {
            & netsh interface portproxy delete v4tov4 listenaddress=$la listenport=$lp | Out-Null
            & netsh interface portproxy add v4tov4 listenaddress=$la listenport=$lp connectaddress=$ip connectport=$cp | Out-Null
            Log "porta $la`:$lp agora encaminha para $ip`:$cp (antes $ca)"
        }
    }
}
Log "concluído"
# mantém a tarefa viva junto com o processo do WSL
$keep.WaitForExit()
Log "processo de manutenção do WSL terminou (código $($keep.ExitCode))"
