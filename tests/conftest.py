from __future__ import annotations

from pathlib import Path

import pytest

PASTA_FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def texto_voucher_pdf() -> str:
    """Texto no layout do PDF do portal B2B Reservas, com dados fictícios."""
    return (PASTA_FIXTURES / "voucher_b2b_pdf.txt").read_text(encoding="utf-8")


@pytest.fixture
def voucher_extraido(texto_voucher_pdf):
    from integrations.vouchers.b2b_reservas.extractor import extrair

    return extrair(texto_voucher_pdf, email_remetente="reservas@trihotel.com.br")
