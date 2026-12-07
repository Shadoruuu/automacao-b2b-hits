"""Escolhe e processa o voucher B2B de uma pasta do Outlook Classic.

Usado pelo relatório (integrations.outlook.main) e pela inserção no HITS
(integrations.hits.insercao_b2b). Regras de segurança: só o host aprovado do
portal; se houver mais de um candidato (links, e-mails com anexo ou PDFs),
interrompe em vez de escolher arbitrariamente.
"""
from __future__ import annotations

from integrations.outlook.config import OutlookConfig
from integrations.outlook.link_extractor import LinkEncontrado, extrair_links
from integrations.outlook.message import MensagemEmail
from integrations.outlook.outlook_classic import OutlookClassicError, OutlookClassicReader
from integrations.vouchers.b2b_reservas.processor import (
    PORTAL_HOST,
    ErroProcessamentoVoucher,
    processar,
    processar_anexo_pdf,
)


def selecionar_voucher(
    reader: OutlookClassicReader,
    config: OutlookConfig,
    *,
    pasta: str | None = None,
    id_email: str | None = None,
    somente_nao_lidos: bool = False,
) -> tuple[MensagemEmail, dict, list[LinkEncontrado]]:
    """Devolve (mensagem, dados do voucher, links do e-mail)."""
    mensagens = reader.listar_emails(config, folder_override=pasta, somente_nao_lidos=somente_nao_lidos)
    if id_email:
        mensagens = [mensagem for mensagem in mensagens if mensagem.id == id_email]
        if not mensagens:
            raise OutlookClassicError("O EntryID informado não foi encontrado entre os e-mails recentes da pasta.")

    escolhido = None
    mensagens_com_anexos_sem_link = []
    for mensagem in mensagens:
        links = extrair_links(mensagem.corpo_texto, mensagem.corpo_html)
        candidatos = [link for link in links if link.possivel_voucher and link.dominio == PORTAL_HOST]
        if len(candidatos) > 1:
            raise OutlookClassicError(
                "A mensagem contém mais de um link candidato do portal B2B Reservas; nenhum foi aberto."
            )
        if candidatos:
            escolhido = (mensagem, candidatos[0], links)
            break
        if mensagem.tem_anexos:
            mensagens_com_anexos_sem_link.append((mensagem, links))

    try:
        if escolhido:
            mensagem, link, links = escolhido
            dados = processar(mensagem, link)
        else:
            if not mensagens_com_anexos_sem_link:
                raise OutlookClassicError(
                    f"Nenhum link candidato de {PORTAL_HOST} ou e-mail com anexo foi encontrado na pasta."
                )
            if len(mensagens_com_anexos_sem_link) > 1:
                raise OutlookClassicError(
                    "Mais de um e-mail sem link possui anexos. Use --id-email para selecionar a mensagem; "
                    "nenhum anexo foi aberto."
                )
            mensagem, links = mensagens_com_anexos_sem_link[0]
            if not mensagem.anexos_pdf:
                mensagem = reader.ler_anexos_pdf_da_mensagem(mensagem, config, folder_override=pasta)
            if len(mensagem.anexos_pdf) != 1:
                raise OutlookClassicError(
                    f"Esperava exatamente 1 anexo PDF na mensagem selecionada, "
                    f"mas encontrei {len(mensagem.anexos_pdf)}. Nenhum PDF foi processado."
                )
            dados = processar_anexo_pdf(mensagem, mensagem.anexos_pdf[0])
    except ErroProcessamentoVoucher as exc:
        raise OutlookClassicError(str(exc)) from exc

    _anotar_links(dados, links)
    return mensagem, dados, links


def extrair_voucher_da_mensagem(
    reader: OutlookClassicReader,
    config: OutlookConfig,
    mensagem: MensagemEmail,
    *,
    pasta: str | None = None,
) -> dict:
    """Extrai o voucher de uma mensagem já escolhida (coleta da interface web).

    Mesmas regras de `selecionar_voucher`: um único link do portal aprovado,
    ou, sem link, exatamente um PDF anexado. Qualquer outra situação levanta
    OutlookClassicError sem abrir nada.
    """
    links = extrair_links(mensagem.corpo_texto, mensagem.corpo_html)
    candidatos = [link for link in links if link.possivel_voucher and link.dominio == PORTAL_HOST]
    if len(candidatos) > 1:
        raise OutlookClassicError("O e-mail contém mais de um link candidato do portal B2B Reservas; nenhum foi aberto.")
    try:
        if candidatos:
            dados = processar(mensagem, candidatos[0])
        else:
            if not mensagem.tem_anexos:
                raise OutlookClassicError(f"O e-mail não tem link de {PORTAL_HOST} nem anexo.")
            if not mensagem.anexos_pdf:
                mensagem = reader.ler_anexos_pdf_da_mensagem(mensagem, config, folder_override=pasta)
            if len(mensagem.anexos_pdf) != 1:
                raise OutlookClassicError(
                    f"Esperava exatamente 1 anexo PDF no e-mail, mas encontrei {len(mensagem.anexos_pdf)}. "
                    "Nenhum PDF foi processado."
                )
            dados = processar_anexo_pdf(mensagem, mensagem.anexos_pdf[0])
    except ErroProcessamentoVoucher as exc:
        raise OutlookClassicError(str(exc)) from exc
    _anotar_links(dados, links)
    return dados


def _anotar_links(dados: dict, links: list[LinkEncontrado]) -> None:
    dados["auditoria"]["links_email"] = [
        {"dominio": item.dominio, "status": item.estado, "possivel_voucher": item.possivel_voucher}
        for item in links
    ]
