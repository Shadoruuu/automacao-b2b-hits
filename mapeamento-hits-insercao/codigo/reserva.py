"""Modelo da reserva: validação de obrigatórios e chave de deduplicação."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from nucleo.config import settings


@dataclass
class Reserva:
    dados: dict[str, str]
    message_id: str = ""
    assunto: str = ""
    remetente: str = ""

    def campos_faltantes(self) -> list[str]:
        return [
            nome
            for nome, cfg in settings.CAMPOS.items()
            if cfg.get("obrigatorio") and not (self.dados.get(nome) or "").strip()
        ]

    def chave_dedup(self) -> str:
        """Identidade única da reserva para impedir cadastros duplicados."""
        numero = (self.dados.get("numero_reserva") or "").strip()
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
            if campo == "numero_reserva":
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
