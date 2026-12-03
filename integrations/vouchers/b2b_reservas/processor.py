from __future__ import annotations

import re
from hashlib import sha256
from datetime import date
from urllib.parse import urlsplit

from integrations.outlook.link_extractor import LinkEncontrado
from integrations.outlook.message import AnexoPDF, MensagemEmail
from integrations.vouchers.b2b_reservas.extractor import _data, extrair
from integrations.vouchers.document_reader import ler_documento
from integrations.vouchers.validation import validar
from integrations.vouchers.voucher_access import Documento, ErroHttpVoucher, baixar_voucher, registrar_conteudo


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

    dados = _extrair_documento(mensagem, documento, lido, origem="LINK_HTTP")
    dados["auditoria"]["link"] = {"dominio": host, "url": f"https://{host}/[caminho e parâmetros omitidos]"}
    return dados


def processar_anexo_pdf(mensagem: MensagemEmail, anexo: AnexoPDF, *, origem: str = "ANEXO_PDF_OUTLOOK") -> dict:
    """Lê um PDF já anexado ao e-mail sem abrir links nem alterar a mensagem."""
    try:
        documento = Documento(
            url_final="",
            dominio_final="outlook-attachment",
            content_type="application/pdf",
            conteudo=anexo.conteudo,
            status_http=None,
        )
        lido = ler_documento(documento)
    except Exception as exc:
        raise ErroProcessamentoVoucher(
            f"Falha ao ler o PDF anexado ({type(exc).__name__})."
        ) from None
    if lido.formato != "PDF":
        raise ErroProcessamentoVoucher("O anexo selecionado não contém um PDF válido.")
    dados = _extrair_documento(mensagem, documento, lido, origem=origem)
    # O arquivo arquivado por hash preserva os bytes lidos do Outlook. Guardamos
    # também o nome de origem, sanitizado, para que a inserção no HITS possa
    # anexar o próprio voucher sem reler nem alterar a mensagem do Outlook.
    nome_original = re.split(r"[/\\]", str(anexo.nome or ""))[-1]
    nome_original = re.sub(r"[^A-Za-z0-9._-]+", "_", nome_original).strip("._")
    if not nome_original.lower().endswith(".pdf"):
        nome_original = "voucher.pdf"
    dados["auditoria"]["documento"]["nome_original"] = nome_original[:120]
    return dados


def processar_pdf_local(caminho: str, assunto: str = "") -> tuple[MensagemEmail, dict]:
    """Lê um voucher PDF de um arquivo local (testes e reprocessamento), sem Outlook.

    O `assunto` só é usado para completar o check-in, como no e-mail real.
    """
    from pathlib import Path

    arquivo = Path(caminho)
    if arquivo.suffix.casefold() != ".pdf" or not arquivo.is_file():
        raise ErroProcessamentoVoucher("Informe um arquivo .pdf existente.")
    if arquivo.stat().st_size > 15_000_000:
        raise ErroProcessamentoVoucher("O PDF excede o limite de 15 MB.")
    mensagem = MensagemEmail(
        id=f"arquivo-local:{arquivo.name}", remetente_nome="", remetente_email="",
        assunto=assunto, recebido_em=None, tem_anexos=True,
    )
    anexo = AnexoPDF(nome=arquivo.name, conteudo=arquivo.read_bytes())
    return mensagem, processar_anexo_pdf(mensagem, anexo, origem="ARQUIVO_PDF_LOCAL")


def _extrair_documento(mensagem: MensagemEmail, documento, lido, *, origem: str) -> dict:
    texto = lido.texto if lido.formato in {"HTML", "PDF", "TEXTO"} else ""
    dados = extrair(texto, email_remetente=mensagem.remetente_email)
    _completar_datas_do_assunto_e_calendario(dados, mensagem.assunto, texto)
    validar(dados)
    arquivo_conteudo = registrar_conteudo(documento, lido.formato)
    evidencias = []
    for fonte_evidencia, conteudo in (("voucher", texto), ("assunto", mensagem.assunto), ("email", mensagem.corpo_texto)):
        if re.search(r"(?i)\b(?:reserva|booking|reservation)\b.{0,50}\b(?:cancelad[oa]s?|cancelled|canceled)\b|\b(?:cancelad[oa]|cancelled|canceled)\b.{0,50}\b(?:reserva|booking|reservation)\b", conteudo):
            evidencias.append(fonte_evidencia)
    if evidencias:
        dados["reserva"]["status_portal"] = "CANCELADA"
        dados["auditoria"]["status_portal_evidencia"] = evidencias
    documento_auditoria = {
        "origem": origem,
        "formato": lido.formato,
        "content_type": lido.content_type,
        "resultado_leitura": "SUCESSO" if texto.strip() else "SEM_TEXTO_EXTRAIVEL",
        "tamanho_bytes": len(documento.conteudo),
        "sha256": sha256(documento.conteudo).hexdigest(),
        "conteudo_registrado_em": arquivo_conteudo,
        "dominio": documento.dominio_final,
    }
    if documento.status_http is not None:
        documento_auditoria["status_http"] = documento.status_http
    dados["auditoria"]["documento"] = documento_auditoria
    dados["auditoria"]["origem_email"] = {
        "id": mensagem.id,
        "data_recebimento": mensagem.recebido_em.isoformat() if mensagem.recebido_em else None,
    }
    return dados


def _completar_datas_do_assunto_e_calendario(dados: dict, assunto: str, texto: str) -> None:
    """Usa o check-in no assunto e o calendário do voucher sem inventar datas."""
    meses = {
        "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
        "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
    }
    checkin_atual = dados["periodo"].get("checkin")
    match_assunto = re.search(r"(?i)check[- ]?in\s*:?\s*(\d{1,2}/\d{1,2}/\d{2,4})", assunto)
    if not checkin_atual and match_assunto:
        try:
            checkin_atual = _data(match_assunto.group(1))
            if not checkin_atual:
                return
            dados["periodo"]["checkin"] = checkin_atual
            dados["periodo"]["checkin_original"] = match_assunto.group(1)
            dados["auditoria"]["fontes"]["periodo.checkin"] = {"origem": "assunto do e-mail", "regra": "check-in identificado no assunto"}
        except (TypeError, ValueError):
            checkin_atual = None
    if not checkin_atual:
        return

    entrada = date.fromisoformat(checkin_atual)
    padrao = re.compile(r"(?i)\b(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\s+(\d{1,2})\s+(?:seg|ter|qua|qui|sex|s[aá]b|dom)\b")
    datas_calendario = [(meses[m.group(1).casefold()], int(m.group(2))) for m in padrao.finditer(texto)]
    for posicao, (mes, dia) in enumerate(datas_calendario[:-1]):
        if (mes, dia) != (entrada.month, entrada.day):
            continue
        mes_saida, dia_saida = datas_calendario[posicao + 1]
        try:
            saida = date(entrada.year, mes_saida, dia_saida)
        except ValueError:
            return
        if saida <= entrada:
            return
        if not dados["periodo"].get("checkin"):
            dados["periodo"]["checkin"] = entrada.isoformat()
        if not dados["periodo"].get("checkout"):
            dados["periodo"]["checkout"] = saida.isoformat()
            dados["periodo"]["checkout_original"] = f"{dia_saida:02d}/{mes_saida:02d} (ano do check-in no assunto)"
            dados["auditoria"]["fontes"]["periodo.checkout"] = {
                "origem": "calendário do PDF e assunto do e-mail",
                "regra": "ano herdado do check-in; data seguinte exibida no calendário do voucher",
            }
        break

