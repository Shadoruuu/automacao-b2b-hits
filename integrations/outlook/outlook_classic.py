from __future__ import annotations

import unicodedata
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from integrations.outlook.config import OutlookConfig
from integrations.outlook.message import AnexoPDF, MensagemEmail


OL_FOLDER_INBOX = 6
PR_SMTP_ADDRESS = "http://schemas.microsoft.com/mapi/proptag/0x39FE001E"


class OutlookClassicError(RuntimeError):
    pass


def _normalizar(valor: str) -> str:
    sem_acentos = "".join(
        caractere for caractere in unicodedata.normalize("NFKD", valor.casefold())
        if not unicodedata.combining(caractere)
    )
    return " ".join(sem_acentos.split())


class OutlookClassicReader:
    """Consulta apenas a pasta filha configurada da Inbox no Outlook Classic."""

    def __init__(self, mailbox_name: str):
        try:
            import pythoncom
            import win32com.client
        except ImportError as exc:
            raise OutlookClassicError(
                "pywin32 não está instalado neste ambiente. Instale requirements.txt no .venv."
            ) from exc

        pythoncom.CoInitialize()
        self._pythoncom = pythoncom
        try:
            # Não iniciar uma segunda instância: o primeiro startup pode abrir
            # diálogos de perfil/credencial invisíveis e deixar a automação presa.
            self._outlook = win32com.client.GetActiveObject("Outlook.Application")
            self._session = self._outlook.GetNamespace("MAPI")
        except Exception as exc:
            self._pythoncom.CoUninitialize()
            raise OutlookClassicError(
                "Não consegui obter o Outlook Classic ativo via COM. Abra o Outlook Classic no mesmo usuário "
                "e sessão do terminal, conclua qualquer solicitação de perfil/login e execute novamente. "
                "O leitor não inicia outra instância automaticamente."
            ) from exc
        self._mailbox_name = mailbox_name

    def _store(self) -> Any:
        lojas = self._session.Stores
        nomes = [str(lojas.Item(i).DisplayName) for i in range(1, lojas.Count + 1)]
        alvo = _normalizar(self._mailbox_name)
        exatos = [lojas.Item(i) for i in range(1, lojas.Count + 1)
                  if _normalizar(str(lojas.Item(i).DisplayName)) == alvo]
        candidatos = exatos or [lojas.Item(i) for i in range(1, lojas.Count + 1)
                               if alvo and alvo in _normalizar(str(lojas.Item(i).DisplayName))]
        if len(candidatos) == 1:
            return candidatos[0]
        if len(candidatos) > 1:
            raise OutlookClassicError(
                f"Mais de uma caixa corresponde a '{self._mailbox_name}'. Ajuste OUTLOOK_MAILBOX_NAME."
            )
        disponiveis = ", ".join(nomes) if nomes else "nenhuma caixa no perfil"
        raise OutlookClassicError(
            f"A caixa '{self._mailbox_name}' não foi encontrada no perfil Outlook. "
            f"Caixas disponíveis: {disponiveis}. Ajuste OUTLOOK_MAILBOX_NAME."
        )

    @staticmethod
    def _pasta_direta(pai: Any, nome: str) -> Any | None:
        alvo = _normalizar(nome)
        pastas = pai.Folders
        for indice in range(1, pastas.Count + 1):
            pasta = pastas.Item(indice)
            if _normalizar(str(pasta.Name)) == alvo:
                return pasta
        return None

    def _pai_configurado(self, inbox: Any, caminho: str) -> Any:
        partes = [parte.strip() for parte in caminho.replace("\\", "/").split("/") if parte.strip()]
        if not partes or _normalizar(partes[0]) != "inbox":
            raise OutlookClassicError(
                "OUTLOOK_FOLDER_PARENT deve começar com Inbox; o leitor só percorre o caminho configurado."
            )
        atual = inbox
        for parte in partes[1:]:
            atual = self._pasta_direta(atual, parte)
            if atual is None:
                raise OutlookClassicError(
                    f"A pasta pai '{parte}' não existe no caminho '{caminho}'. "
                    "Crie a estrutura dentro da Caixa de Entrada antes de executar."
                )
        return atual

    @staticmethod
    def _email_smtp(item: Any) -> str:
        endereco = str(getattr(item, "SenderEmailAddress", "") or "").strip()
        if str(getattr(item, "SenderEmailType", "")).upper() != "EX":
            return endereco
        try:
            sender = item.Sender
            usuario = sender.GetExchangeUser() if sender else None
            smtp = str(usuario.PrimarySmtpAddress or "").strip() if usuario else ""
            if smtp:
                return smtp
        except Exception:
            pass
        try:
            return str(item.PropertyAccessor.GetProperty(PR_SMTP_ADDRESS) or endereco).strip()
        except Exception:
            return endereco

    @staticmethod
    def _ler_anexos_pdf(item: Any, limite_bytes: int = 15_000_000) -> tuple[AnexoPDF, ...]:
        """Lê somente anexos .pdf do e-mail selecionado, usando arquivo temporário descartável."""
        anexos = item.Attachments
        pdfs: list[AnexoPDF] = []
        for indice in range(1, anexos.Count + 1):
            anexo = anexos.Item(indice)
            nome = str(getattr(anexo, "FileName", "") or "")
            if Path(nome).suffix.casefold() != ".pdf":
                continue
            try:
                tamanho = int(getattr(anexo, "Size", 0) or 0)
                if tamanho > limite_bytes:
                    raise OutlookClassicError(
                        f"O anexo PDF {indice} excede o limite de leitura de {limite_bytes} bytes."
                    )
                descritor, caminho = tempfile.mkstemp(prefix="outlook_b2b_", suffix=".pdf")
                os.close(descritor)
                arquivo = Path(caminho)
                try:
                    anexo.SaveAsFile(str(arquivo))
                    conteudo = arquivo.read_bytes()
                    if len(conteudo) > limite_bytes:
                        raise OutlookClassicError(
                            f"O anexo PDF {indice} excede o limite de leitura de {limite_bytes} bytes."
                        )
                    pdfs.append(AnexoPDF(nome=nome, conteudo=conteudo))
                finally:
                    arquivo.unlink(missing_ok=True)
            except OutlookClassicError:
                raise
            except Exception as exc:
                raise OutlookClassicError(
                    f"Falha ao ler o anexo PDF {indice} do e-mail selecionado."
                ) from exc
        return tuple(pdfs)

    def listar_emails(self, config: OutlookConfig, folder_override: str | None = None,
                      *, somente_nao_lidos: bool = False, exigir_unico: bool = True) -> list[MensagemEmail]:
        """Lista até `config.email_limit` e-mails, do mais recente ao mais antigo.

        Com `somente_nao_lidos`, só os não lidos; por padrão exige que haja
        exatamente um (fluxo de linha de comando). A coleta da interface web
        passa `exigir_unico=False` para receber todos.
        """
        nome_pasta = folder_override.strip() if folder_override else config.folder_name
        try:
            inbox = self._store().GetDefaultFolder(OL_FOLDER_INBOX)
            pai = self._pai_configurado(inbox, config.folder_parent)
            pasta = self._pasta_direta(pai, nome_pasta)
        except OutlookClassicError:
            raise
        except Exception as exc:
            raise OutlookClassicError(
                f"Não consegui abrir a Caixa de Entrada da caixa '{config.mailbox_name}'."
            ) from exc
        if pasta is None:
            raise OutlookClassicError(
                f"A pasta '{nome_pasta}' não existe como filha direta de '{config.folder_parent}' "
                f"na caixa '{config.mailbox_name}'. Crie '{nome_pasta}' dentro da Caixa de Entrada e tente novamente."
            )

        try:
            itens = pasta.Items
            if somente_nao_lidos:
                # Restringe no Outlook antes de ler o corpo de qualquer mensagem.
                itens = itens.Restrict("[UnRead] = True")
            itens.Sort("[ReceivedTime]", True)
            quantidade_disponivel = int(itens.Count)
            if somente_nao_lidos:
                emails_nao_lidos = []
                for indice in range(1, quantidade_disponivel + 1):
                    item = itens.Item(indice)
                    if int(getattr(item, "Class", 0)) == 43:
                        emails_nao_lidos.append(item)
                if exigir_unico and len(emails_nao_lidos) != 1:
                    raise OutlookClassicError(
                        f"Esperava exatamente 1 e-mail não lido na pasta '{nome_pasta}', "
                        f"mas encontrei {len(emails_nao_lidos)}. Nenhum corpo foi lido."
                    )
                itens_selecionados = emails_nao_lidos
            else:
                itens_selecionados = None
            mensagens: list[MensagemEmail] = []
            indice = 1
            while (indice <= quantidade_disponivel if itens_selecionados is None
                   else indice <= len(itens_selecionados)) and len(mensagens) < config.email_limit:
                item = itens.Item(indice) if itens_selecionados is None else itens_selecionados[indice - 1]
                indice += 1
                # 43 é olMail; ignora convites e outros tipos sem abrir conteúdo.
                if int(getattr(item, "Class", 0)) != 43:
                    continue
                mensagens.append(self._mensagem_de_item(item))
            return mensagens
        except OutlookClassicError:
            raise
        except Exception as exc:
            raise OutlookClassicError(
                f"Falha ao listar mensagens da pasta '{nome_pasta}' no Outlook Classic."
            ) from exc

    def _mensagem_de_item(self, item: Any) -> MensagemEmail:
        return MensagemEmail(
            id=str(getattr(item, "EntryID", "") or ""),
            remetente_nome=str(getattr(item, "SenderName", "") or ""),
            remetente_email=self._email_smtp(item),
            assunto=str(getattr(item, "Subject", "") or ""),
            recebido_em=getattr(item, "ReceivedTime", None),
            tem_anexos=int(item.Attachments.Count) > 0,
            corpo_texto=str(getattr(item, "Body", "") or ""),
            corpo_html=str(getattr(item, "HTMLBody", "") or ""),
        )

    def obter_mensagem(self, entry_id: str) -> MensagemEmail:
        """Relê um e-mail pelo EntryID (corpo incluído, anexos não)."""
        try:
            item = self._session.GetItemFromID(entry_id, self._store().StoreID)
        except Exception as exc:
            raise OutlookClassicError("O e-mail não foi encontrado no Outlook (movido ou excluído?).") from exc
        if int(getattr(item, "Class", 0)) != 43:
            raise OutlookClassicError("O EntryID informado não é de um e-mail.")
        return self._mensagem_de_item(item)

    def ler_anexos_pdf_da_mensagem(
        self, mensagem: MensagemEmail, config: OutlookConfig, folder_override: str | None = None
    ) -> MensagemEmail:
        """Carrega PDFs somente da mensagem escolhida na pasta piloto configurada."""
        nome_pasta = folder_override.strip() if folder_override else config.folder_name
        try:
            inbox = self._store().GetDefaultFolder(OL_FOLDER_INBOX)
            pai = self._pai_configurado(inbox, config.folder_parent)
            pasta = self._pasta_direta(pai, nome_pasta)
            if pasta is None:
                raise OutlookClassicError(
                    f"A pasta '{nome_pasta}' não existe como filha direta de '{config.folder_parent}'."
                )
            itens = pasta.Items
            for indice in range(1, int(itens.Count) + 1):
                item = itens.Item(indice)
                if int(getattr(item, "Class", 0)) == 43 and str(getattr(item, "EntryID", "") or "") == mensagem.id:
                    return replace(mensagem, anexos_pdf=self._ler_anexos_pdf(item))
            raise OutlookClassicError("A mensagem selecionada não foi encontrada na pasta piloto configurada.")
        except OutlookClassicError:
            raise
        except Exception as exc:
            raise OutlookClassicError("Falha ao carregar os anexos PDF da mensagem selecionada.") from exc

    def marcar_como_lido(self, entry_id: str) -> bool:
        """Marca a mensagem `entry_id` como lida (sem ler corpo nem anexos).
        Devolve True se mudou, False se já estava lida."""
        try:
            item = self._session.GetItemFromID(entry_id, self._store().StoreID)
            if int(getattr(item, "Class", 0)) != 43:
                raise OutlookClassicError("O EntryID informado não é de um e-mail.")
            if not bool(item.UnRead):
                return False
            item.UnRead = False
            item.Save()
            return True
        except OutlookClassicError:
            raise
        except Exception as exc:
            raise OutlookClassicError("Não consegui marcar o e-mail como lido no Outlook Classic.") from exc

    def enviar_email(self, para: str, assunto: str, corpo: str) -> None:
        """Envia um e-mail de texto simples pela conta padrão do Outlook
        (aviso do Crédito, 2026-12-15). `para`: endereços separados por ';'."""
        try:
            item = self._outlook.CreateItem(0)   # 0 = olMailItem
            item.To = para
            item.Subject = assunto
            item.Body = corpo
            item.Send()
        except Exception as exc:
            raise OutlookClassicError("Não consegui enviar o e-mail pelo Outlook Classic.") from exc

    def fechar(self) -> None:
        try:
            self._pythoncom.CoUninitialize()
        except Exception:
            pass

