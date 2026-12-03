"""Exceções de domínio da automação."""


class ErroTemporario(Exception):
    """Falha transitória (rede, timeout, site fora do ar). Vale repetir a tentativa."""


class ErroValidacao(Exception):
    """Dados da reserva ausentes ou inválidos. Repetir não resolve."""


class ErroSistema(Exception):
    """O sistema de reservas rejeitou a operação (erro de negócio)."""


class ErroDuplicado(Exception):
    """Já existe outra reserva com o mesmo Localizador do Canal no sistema.
    Não deve ser criada de novo — repetir não resolve."""
