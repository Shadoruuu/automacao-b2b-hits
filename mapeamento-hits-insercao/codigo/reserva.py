"""Modelo da reserva: validação de obrigatórios e chave de deduplicação."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nucleo.config import settings


@dataclass
class Reserva:
    dados: dict[str, Any]
    message_id: str = ""
    assunto: str = ""
    remetente: str = ""

    def arquivo_pdf_b2b(self) -> tuple[Path, str] | None:
        """Retorna o PDF arquivado do anexo Outlook B2B, se a origem for PDF.

        O caminho vem da auditoria do processador de vouchers; PDFs obtidos por
        link HTTP não são anexados automaticamente à reserva.
        """
        auditoria = self.dados.get("auditoria") or {}
        documento = auditoria.get("documento") or {}
        if documento.get("origem") != "ANEXO_PDF_OUTLOOK":
            return None

        caminho_raw = documento.get("conteudo_registrado_em")
        if not caminho_raw:
            raise ValueError("O PDF do e-mail B2B não possui arquivo arquivado para anexar.")
        caminho = Path(str(caminho_raw)).resolve(strict=True)
        raiz_dados = (Path(__file__).resolve().parents[2] / "data" / "vouchers").resolve()
        if not caminho.is_relative_to(raiz_dados) or caminho.suffix.casefold() != ".pdf":
            raise ValueError("O PDF do voucher está fora da pasta de arquivos B2B autorizada.")
        if not caminho.is_file() or caminho.stat().st_size > 15_000_000:
            raise ValueError("O PDF do voucher não existe ou excede o limite de 15 MB.")

        nome = str(documento.get("nome_original") or caminho.name)
        nome = re.split(r"[/\\]", nome)[-1]
        nome = re.sub(r"[^A-Za-z0-9._-]+", "_", nome).strip("._") or "voucher.pdf"
        if not nome.lower().endswith(".pdf"):
            nome = "voucher.pdf"
        return caminho, nome[:120]

    def campos_faltantes(self) -> list[str]:
        return [
            nome
            for nome, cfg in settings.CAMPOS.items()
            if cfg.get("obrigatorio") and not (self.dados.get(nome) or "").strip()
        ]

    def localizador_canal(self) -> str:
        """Resolve o valor a pesquisar e gravar no Localizador do Canal.

        Para B2B Reservas, usa o número de confirmação do portal. O campo de
        origem `numero_confirmacao` permanece preservado e separado.
        """
        portal_reserva = self.dados.get("reserva")
        numero_confirmacao = self.dados.get("numero_confirmacao")
        if isinstance(portal_reserva, dict):
            numero_confirmacao = numero_confirmacao or portal_reserva.get("numero_confirmacao")
        if str(self.dados.get("portal") or "").strip().upper() == "B2B_RESERVAS" and numero_confirmacao:
            return str(numero_confirmacao).strip()
        return str(
            self.dados.get("localizador_canal")
            or self.dados.get("numero_reserva")
            or numero_confirmacao
            or ""
        ).strip()

    def canal_vendas(self) -> str:
        """Resolve o canal comercial HITS conforme a origem da reserva."""
        portal = str(self.dados.get("portal") or "").strip().upper()
        if portal == "B2B_RESERVAS":
            return "B2B"
        return str(self.dados.get("canal_vendas") or "COOBRASTUR").strip()

    def chave_dedup(self) -> str:
        """Identidade única da reserva para impedir cadastros duplicados."""
        numero = self.localizador_canal()
        if settings.ESTRATEGIA_DEDUP == "numero_reserva" and numero:
            return f"num:{numero.lower()}"
        base = "|".join(
            (self.dados.get(campo) or "").strip().lower()
            for campo in ("nome_hospede", "hotel", "data_entrada", "data_saida")
        )
        return "cmp:" + hashlib.sha1(base.encode("utf-8")).hexdigest()

    def campos_alterados(self, anteriores: dict[str, str]) -> dict[str, tuple[str, str]]:
        """Compara self.dados com os dados extraídos da vez anterior (mesma
        chave_dedup) e devolve só os campos que mudaram de fato, como
        {campo: (novo, antigo)}. Ignora numero_reserva — é o que define a
        própria chave de deduplicação, não pode ter "mudado" dentro dela."""
        mudancas: dict[str, tuple[str, str]] = {}
        for campo in settings.CAMPOS:
            if campo in {"numero_reserva", "numero_confirmacao", "localizador_canal"}:
                continue
            novo = (self.dados.get(campo) or "").strip()
            antigo = (anteriores.get(campo) or "").strip()
            if novo.casefold() != antigo.casefold():
                mudancas[campo] = (novo, antigo)
        return mudancas

    def como_json(self) -> str:
        return json.dumps(self.dados, ensure_ascii=False, indent=2)

    def resumo(self) -> str:
        return (
            f"{self.dados.get('nome_hospede') or '?'} | {self.dados.get('hotel') or '?'} | "
            f"{self.dados.get('data_entrada') or '?'} -> {self.dados.get('data_saida') or '?'}"
        )
