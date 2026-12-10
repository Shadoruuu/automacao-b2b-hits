# Registra a tarefa agendada que mantem a interface web no ar 24/7.
# Ela roda o servidor-24h.ps1 ao entrar no Windows e, por garantia, a cada 5 minutos
# (se o supervisor ja estiver rodando, a nova copia sai na hora).
# Uso: powershell -ExecutionPolicy Bypass -File instalar-servidor-24h.ps1
# Para remover: Unregister-ScheduledTask -TaskName AutomacaoB2B-Servidor24h -Confirm:$false

$raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $raiz 'servidor-24h.ps1'
$usuario = "$env:USERDOMAIN\$env:USERNAME"

$acao = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`"" `
    -WorkingDirectory $raiz
$aoEntrar = New-ScheduledTaskTrigger -AtLogOn -User $usuario
$aCada5Min = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
$config = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $usuario -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName 'AutomacaoB2B-Servidor24h' -Action $acao `
    -Trigger $aoEntrar, $aCada5Min -Settings $config -Principal $principal `
    -Description 'Mantem a interface web da Automacao B2B no ar (porta 8000).' -Force | Out-Null
Start-ScheduledTask -TaskName 'AutomacaoB2B-Servidor24h'
Write-Output 'Tarefa AutomacaoB2B-Servidor24h registrada e iniciada.'
