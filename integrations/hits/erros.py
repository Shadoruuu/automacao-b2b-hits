"""Exceções de domínio da automação."""


class ErroTemporario(Exception):
    """Falha transitória (rede, timeout, site fora do ar). Vale repetir a tentativa."""


class ErroValidacao(Exception):
    """Dados da reserva ausentes ou inválidos. Repetir não resolve."""


class ReservaCancelada(ErroValidacao):
    """A reserva que o robô ia corrigir ou conferir está Cancelada no HITS
    (pedido de 2026-12-08): para antes de mexer e avisa."""


class ReservaRealizada(ErroValidacao):
    """A reserva já está Realizada no HITS (check-in processado): a
    conferência não confere nem corrige nada nela (pedido de 2026-12-09)."""


class ErroSistema(Exception):
    """O sistema de reservas rejeitou a operação (erro de negócio)."""


class ErroDuplicado(Exception):
    """Já existe outra reserva com o mesmo Localizador do Canal no sistema.
    Não deve ser criada de novo — repetir não resolve."""
