"""Exceções de domínio da automação."""


class ErroTemporario(Exception):
    """Falha transitória (rede, timeout, site fora do ar). Vale repetir a tentativa."""


class ErroValidacao(Exception):
    """E-mail sem os campos obrigatórios. Repetir não resolve."""


class ErroSistema(Exception):
    """O sistema de reservas rejeitou a operação (erro de negócio)."""


class ErroDuplicado(Exception):
    """Já existe outra reserva com o mesmo Localizador do Canal no sistema.
    Não deve ser criada de novo — repetir não resolve."""


class ConsultaCancelada(Exception):
    """Usuário pediu pra parar uma consulta/coleta em andamento (botão
    "Parar" do painel) — não é uma falha, a automação só é interrompida no
    próximo ponto de checagem seguro (ver automacao_rate_shopping/painel/app.py)."""
