from __future__ import annotations

import argparse
import json
import sys

from integrations.outlook.config import OutlookConfig
from integrations.outlook.link_extractor import extrair_links
from integrations.outlook.outlook_classic import OutlookClassicError, OutlookClassicReader
from integrations.outlook.privacy import mascarar_email, mascarar_nome, redigir_assunto
from integrations.vouchers.b2b_reservas.processor import (
    ErroProcessamentoVoucher,
    PORTAL_HOST,
    processar as processar_voucher,
    processar_anexo_pdf,
)
from integrations.vouchers.b2b_reservas.report import imprimir_relatorio


def main() -> int:
    parser = argparse.ArgumentParser(description="Lista metadados de e-mails do Outlook Classic, sem alterá-los.")
    parser.add_argument("--listar-emails", action="store_true", help="Lista os 20 e-mails mais recentes da pasta piloto.")
    parser.add_argument("--extrair-voucher", action="store_true", help="Acessa o primeiro link candidato B2B Reservas e extrai os campos.")
    parser.add_argument("--extrair-nao-lido", action="store_true", help="Lê o único e-mail não lido; usa link B2B ou PDF anexado.")
    parser.add_argument("--pasta", help="Nome da pasta diretamente dentro da Caixa de Entrada; padrão da configuração.")
    parser.add_argument("--id-email", help="Processa somente a mensagem com este EntryID do Outlook.")
    parser.add_argument("--mostrar-dados-pessoais", action="store_true", help="Exibe dados pessoais sem mascaramento no relatório local.")
    args = parser.parse_args()
    modos = [args.listar_emails, args.extrair_voucher, args.extrair_nao_lido]
    if sum(modos) != 1:
        parser.error("informe exatamente uma opção: --listar-emails, --extrair-voucher ou --extrair-nao-lido")

    config = OutlookConfig.from_env()
    reader = None
    try:
        reader = OutlookClassicReader(config.mailbox_name)
        mensagens = reader.listar_emails(
            config, folder_override=args.pasta, somente_nao_lidos=args.extrair_nao_lido
        )
        if args.extrair_voucher or args.extrair_nao_lido:
            if args.id_email:
                mensagens = [mensagem for mensagem in mensagens if mensagem.id == args.id_email]
                if not mensagens:
                    raise OutlookClassicError("O EntryID informado não foi encontrado entre os e-mails recentes da pasta.")
            escolhido = None
            links_email = []
            mensagens_com_anexos_sem_link = []
            for mensagem in mensagens:
                links = extrair_links(mensagem.corpo_texto, mensagem.corpo_html)
                candidatos = [link for link in links if link.possivel_voucher and link.dominio == PORTAL_HOST]
                if len(candidatos) > 1:
                    raise OutlookClassicError(
                        "A mensagem contém mais de um link candidato do portal B2B Reservas; nenhum foi aberto."
                    )
                if candidatos:
                    escolhido = (mensagem, candidatos[0])
                    links_email = links
                    break
                if mensagem.tem_anexos:
                    mensagens_com_anexos_sem_link.append((mensagem, links))
            if not escolhido:
                if not mensagens_com_anexos_sem_link:
                    raise OutlookClassicError(
                        f"Nenhum link candidato de {PORTAL_HOST} ou e-mail com anexo foi encontrado na pasta."
                    )
                if len(mensagens_com_anexos_sem_link) > 1:
                    raise OutlookClassicError(
                        "Mais de um e-mail sem link possui anexos. Use --id-email para selecionar a mensagem; "
                        "nenhum anexo foi aberto."
                    )
                mensagem, links_email = mensagens_com_anexos_sem_link[0]
                if not mensagem.anexos_pdf:
                    mensagem = reader.ler_anexos_pdf_da_mensagem(
                        mensagem, config, folder_override=args.pasta
                    )
                if len(mensagem.anexos_pdf) != 1:
                    raise OutlookClassicError(
                        f"Esperava exatamente 1 anexo PDF na mensagem selecionada, "
                        f"mas encontrei {len(mensagem.anexos_pdf)}. Nenhum PDF foi processado."
                    )
                try:
                    dados = processar_anexo_pdf(mensagem, mensagem.anexos_pdf[0])
                except ErroProcessamentoVoucher as exc:
                    raise OutlookClassicError(str(exc)) from exc
            else:
                mensagem, link = escolhido
                try:
                    dados = processar_voucher(mensagem, link)
                except ErroProcessamentoVoucher as exc:
                    raise OutlookClassicError(str(exc)) from exc
            dados["auditoria"]["links_email"] = [
                {"dominio": item.dominio, "status": item.estado, "possivel_voucher": item.possivel_voucher}
                for item in links_email
            ]
            imprimir_relatorio(mensagem, len(links_email), dados, revelar=args.mostrar_dados_pessoais)
            return 0

        for mensagem in mensagens:
            links = extrair_links(mensagem.corpo_texto, mensagem.corpo_html)
            registro = {
                "sender_name": mascarar_nome(mensagem.remetente_nome),
                "sender_email": mascarar_email(mensagem.remetente_email),
                "subject": redigir_assunto(mensagem.assunto),
                "received_at": mensagem.recebido_em.isoformat() if mensagem.recebido_em else None,
                "id": mensagem.id,
                "links_count": len(links),
                "links": [link.como_dict() for link in links],
                "has_attachments": mensagem.tem_anexos,
            }
            print(json.dumps(registro, ensure_ascii=False))
        print(f"Total listado: {len(mensagens)} (limite: {config.email_limit}).")
        return 0
    except OutlookClassicError as exc:
        print(f"Erro Outlook: {exc}", file=sys.stderr)
        return 2
    finally:
        if reader is not None:
            reader.fechar()


if __name__ == "__main__":
    raise SystemExit(main())

