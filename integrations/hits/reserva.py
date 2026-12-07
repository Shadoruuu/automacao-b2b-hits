"""Modelo da reserva a gravar no HITS: validação, localizador e deduplicação.

`dados` é um dicionário plano (nome_hospede, hotel, data_entrada dd/mm/aaaa,
qtd_hospedes, valor "585,00"...). Para vouchers B2B, quem monta esse
dicionário é adaptador_b2b.py.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config


def _texto(valor: Any) -> str:
    return "" if valor is None else str(valor).strip()


@dataclass
class Reserva:
    dados: dict[str, Any]
    message_id: str = ""
    assunto: str = ""
    remetente: str = ""

    def arquivo_pdf_b2b(self) -> tuple[Path, str] | None:
        """PDF do voucher guardado em data/vouchers/, para anexar na reserva.

        Vale o PDF anexado ao e-mail, o PDF local e o PDF baixado pelo link
        do portal (desde 2026-12-07: toda reserva leva o voucher anexado).
        None se não há PDF: origem desconhecida ou o link devolveu uma página.
        Só aceita arquivo dentro de data/vouchers/, com extensão .pdf e até 15 MB.
        """
        documento = (self.dados.get("auditoria") or {}).get("documento") or {}
        origem = documento.get("origem")
        if origem not in ("ANEXO_PDF_OUTLOOK", "ARQUIVO_PDF_LOCAL", "LINK_HTTP"):
            return None
        if origem == "LINK_HTTP" and documento.get("formato") != "PDF":
            return None
        caminho_raw = documento.get("conteudo_registrado_em")
        if not caminho_raw:
            raise ValueError("O PDF do e-mail B2B não possui arquivo arquivado para anexar.")
        caminho = Path(str(caminho_raw)).resolve(strict=True)
        raiz = config.PASTA_VOUCHERS.resolve()
        if not caminho.is_relative_to(raiz) or caminho.suffix.casefold() != ".pdf":
            raise ValueError("O PDF do voucher está fora da pasta de arquivos B2B autorizada.")
        if not caminho.is_file() or caminho.stat().st_size > 15_000_000:
            raise ValueError("O PDF do voucher não existe ou excede o limite de 15 MB.")
        nome = re.split(r"[/\\]", str(documento.get("nome_original") or caminho.name))[-1]
        nome = re.sub(r"[^A-Za-z0-9._-]+", "_", nome).strip("._") or "voucher.pdf"
        if not nome.lower().endswith(".pdf"):
            nome = "voucher.pdf"
        return caminho, nome[:120]

    def campos_faltantes(self) -> list[str]:
        return [
            nome for nome, cfg in config.CAMPOS.items()
            if cfg.get("obrigatorio") and not _texto(self.dados.get(nome))
        ]

    def localizador_canal(self) -> str:
        """Valor pesquisado e gravado no Localizador do Canal do HITS.

        Para B2B Reservas, é o número de confirmação do portal.
        """
        portal_reserva = self.dados.get("reserva")
        numero_confirmacao = self.dados.get("numero_confirmacao")
        if isinstance(portal_reserva, dict):
            numero_confirmacao = numero_confirmacao or portal_reserva.get("numero_confirmacao")
        if self.e_b2b() and numero_confirmacao:
            return _texto(numero_confirmacao)
        return _texto(
            self.dados.get("localizador_canal")
            or self.dados.get("numero_reserva")
            or numero_confirmacao
        )

    def e_b2b(self) -> bool:
        return _texto(self.dados.get("portal")).upper() == "B2B_RESERVAS"

    def canal_vendas(self) -> str:
        """Canal de Vendas do HITS conforme a origem da reserva."""
        if self.e_b2b():
            return "B2B"
        return _texto(self.dados.get("canal_vendas")) or "COOBRASTUR"

    def chave_dedup(self) -> str:
        """Identidade única da reserva para impedir cadastros duplicados."""
        numero = self.localizador_canal()
        if config.ESTRATEGIA_DEDUP == "numero_reserva" and numero:
            return f"num:{numero.lower()}"
        base = "|".join(
            _texto(self.dados.get(campo)).lower()
            for campo in ("nome_hospede", "hotel", "data_entrada", "data_saida")
        )
        return "cmp:" + hashlib.sha1(base.encode("utf-8")).hexdigest()

    def campos_alterados(self, anteriores: dict[str, Any]) -> dict[str, tuple[str, str]]:
        """Campos que mudaram em relação a uma versão anterior da mesma
        reserva, como {campo: (novo, antigo)}. Ignora os identificadores."""
        mudancas: dict[str, tuple[str, str]] = {}
        for campo in config.CAMPOS:
            if campo in {"numero_reserva", "numero_confirmacao", "localizador_canal"}:
                continue
            novo, antigo = _texto(self.dados.get(campo)), _texto(anteriores.get(campo))
            if novo.casefold() != antigo.casefold():
                mudancas[campo] = (novo, antigo)
        return mudancas

    def como_json(self) -> str:
        return json.dumps(self.dados, ensure_ascii=False, indent=2, default=str)

    def resumo(self) -> str:
        return (
            f"{self.dados.get('nome_hospede') or '?'} | {self.dados.get('hotel') or '?'} | "
            f"{self.dados.get('data_entrada') or '?'} -> {self.dados.get('data_saida') or '?'}"
        )
