# Mantem a interface web da Automacao B2B no ar 24/7 (porta 8000).
# Confere o servidor a cada minuto e o sobe de novo se ele cair ou travar.
# Roda pela tarefa agendada "AutomacaoB2B-Servidor24h" (ver instalar-servidor-24h.ps1).
# So um supervisor roda por vez; uma segunda copia sai na hora.

$raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $raiz

$primeiro = $false
$mutex = New-Object System.Threading.Mutex($true, 'Local\AutomacaoB2B-Servidor24h', [ref]$primeiro)
if (-not $primeiro) { exit 0 }

$pastaLog = Join-Path $raiz 'logs'
New-Item -ItemType Directory -Force $pastaLog | Out-Null
$logSupervisor = Join-Path $pastaLog 'servidor-24h.log'
$logServidor = Join-Path $pastaLog 'servidor.log'
$logErros = Join-Path $pastaLog 'servidor-erros.log'   # o uvicorn escreve o log dele aqui (stderr)
$url = 'http://127.0.0.1:8000/api/auth/status'
$falhasParaReiniciar = 5   # 5 minutos sem resposta = travado

function Write-Registro([string]$mensagem) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $mensagem" | Add-Content -Path $logSupervisor -Encoding UTF8
}

function Test-Servidor {
    try { (Invoke-WebRequest -UseBasicParsing -TimeoutSec 20 $url).StatusCode -eq 200 } catch { $false }
}

function Get-ProcessoNaPorta {
    Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
}

function Start-Servidor {
    foreach ($processo in Get-ProcessoNaPorta) {
        Stop-Process -Id $processo -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 3
    # Guarda o log da execucao anterior; cada subida comeca um log novo.
    foreach ($arquivo in $logServidor, $logErros) {
        if (Test-Path $arquivo) { Move-Item -Force $arquivo "$arquivo.anterior" }
    }
    # Console proprio, minimizado: um Ctrl+C ou o fechamento de outra janela nao derruba o servidor.
    $python = Join-Path $raiz '.venv\Scripts\python.exe'
    Start-Process -FilePath $python -WorkingDirectory $raiz -WindowStyle Minimized `
        -ArgumentList '-m', 'uvicorn', 'web.app:app', '--host', '0.0.0.0', '--port', '8000' `
        -RedirectStandardOutput $logServidor -RedirectStandardError $logErros
}

Write-Registro 'Supervisor iniciado.'
$falhas = 0
while ($true) {
    if (Test-Servidor) {
        $falhas = 0
    } else {
        $falhas++
        $ouvindo = @(Get-ProcessoNaPorta).Count -gt 0
        if (-not $ouvindo -or $falhas -ge $falhasParaReiniciar) {
            if ($ouvindo) { Write-Registro "Servidor sem resposta ha $falhas minutos: reiniciando." }
            else { Write-Registro 'Servidor fora do ar: subindo.' }
            Start-Servidor
            $falhas = 0
            Start-Sleep -Seconds 30
            if (Test-Servidor) { Write-Registro 'Servidor no ar.' }
            else { Write-Registro "Servidor ainda nao respondeu; ver $logErros." }
            continue
        }
    }
    Start-Sleep -Seconds 60
}
