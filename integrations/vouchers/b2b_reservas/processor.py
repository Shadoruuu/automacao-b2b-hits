from __future__ import annotations

import re
from hashlib import sha256
from urllib.parse import urlsplit

from integrations.outlook.link_extractor import LinkEncontrado
from integrations.outlook.message import MensagemEmail
from integrations.vouchers.b2b_reservas.extractor import extrair
from integrations.vouchers.document_reader import ler_documento
from integrations.vouchers.voucher_access import ErroHttpVoucher, baixar_voucher, registrar_conteudo


PORTAL_HOST = "portal.b2breservas.com.br"
PORTAL_HOSTS = (PORTAL_HOST,)


class ErroProcessamentoVoucher(RuntimeError):
    pass


def processar(mensagem: MensagemEmail, link: LinkEncontrado) -> dict:
    """Acessa só o host confirmado do portal, sem sessão, cookies ou redirecionamento externo."""
    try:
        host = (urlsplit(link.url_original).hostname or "").casefold()
    except ValueError as exc:
        raise ErroProcessamentoVoucher("O link selecionado está malformado.") from exc
    if link.estado != "válido" or host != PORTAL_HOST:
        raise ErroProcessamentoVoucher("O link não pertence ao host autorizado do B2B Reservas.")

    try:
        documento = baixar_voucher(link.url_original, PORTAL_HOSTS, limite_bytes=15_000_000)
        lido = ler_documento(documento)
    except ErroHttpVoucher as exc:
        raise ErroProcessamentoVoucher(f"Acesso interrompido: o portal respondeu HTTP {exc.status_http}.") from None
    except Exception as exc:
        # Erros de rede podem incluir query strings/tokens; só expõe o tipo da falha.
        raise ErroProcessamentoVoucher(f"Falha de acesso ou leitura ({type(exc).__name__}).") from None

    texto = lido.texto if lido.formato in {"HTML", "PDF", "TEXTO"} else ""
    dados = extrair(texto, email_remetente=mensagem.remetente_email)
    arquivo_conteudo = registrar_conteudo(documento, lido.formato)
    evidencias = []
    for origem, conteudo in (("voucher", texto), ("assunto", mensagem.assunto), ("email", mensagem.corpo_texto)):
        if re.search(r"(?i)\b(?:reserva|booking|reservation)\b.{0,50}\b(?:cancelad[oa]s?|cancelled|canceled)\b|\b(?:cancelad[oa]|cancelled|canceled)\b.{0,50}\b(?:reserva|booking|reservation)\b", conteudo):
            evidencias.append(origem)
    if evidencias:
        dados["reserva"]["status_portal"] = "CANCELADA"
        dados["auditoria"]["status_portal_evidencia"] = evidencias
    dados["auditoria"]["documento"] = {
        "formato": lido.formato,
        "content_type": lido.content_type,
        "status_http": documento.status_http,
        "resultado_leitura": "SUCESSO" if texto.strip() else "SEM_TEXTO_EXTRAIVEL",
        "tamanho_bytes": len(documento.conteudo),
        "sha256": sha256(documento.conteudo).hexdigest(),
        "conteudo_registrado_em": arquivo_conteudo,
        "dominio": documento.dominio_final,
    }
    dados["auditoria"]["origem_email"] = {
        "id": mensagem.id,
        "data_recebimento": mensagem.recebido_em.isoformat() if mensagem.recebido_em else None,
    }
    dados["auditoria"]["link"] = {"dominio": host, "url": f"https://{host}/[caminho e parâmetros omitidos]"}
    return dados

