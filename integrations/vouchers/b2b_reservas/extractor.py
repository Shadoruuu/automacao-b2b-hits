from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from integrations.vouchers.schema import novo_voucher
from integrations.vouchers.validation import validar


def _norm(valor: str) -> str:
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", valor.casefold())
        if not unicodedata.combining(c)
    )
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sem_acento).split())


_ROTULOS: dict[str, tuple[str, ...]] = {
    "hospede_principal": ("hospede principal", "nome do hospede", "hospede", "guest name", "lead guest"),
    "demais_hospedes": ("demais hospedes", "outros hospedes", "additional guests", "guests"),
    "agencia_nome": ("nome da agencia", "agencia", "agency name", "travel agency"),
    "agencia_email": ("email da agencia", "e mail da agencia", "contato da agencia", "agency email", "agent email"),
    "faturamento_nome": ("nome para faturamento", "faturar para", "billing name", "billing to"),
    "categoria": ("categoria do quarto", "categoria", "room category", "room class"),
    "tipo_apartamento": ("tipo de apartamento", "tipo apartamento", "tipo de apto", "tipo apto", "room type", "accommodation type"),
    "composicao": ("composicao", "tipo de cama", "bed type", "bed configuration"),
    "quantidade_unidades": ("quantidade de unidades", "quantidade de quartos", "numero de quartos", "rooms", "units"),
    "checkin": ("check in", "checkin", "data de entrada", "arrival date", "arrival"),
    "checkout": ("check out", "checkout", "data de saida", "departure date", "departure"),
    "diaria": ("valor da diaria", "valor medio da diaria", "valor medio da diaria para o periodo", "media da diaria", "daily rate", "average daily rate", "room rate"),
    "valor_total": ("valor total", "total da hospedagem", "total accommodation", "total amount"),
    "taxas_adicionais": ("taxas adicionais", "taxa adicional", "taxas", "taxa de turismo", "tax", "tourism tax", "additional fees", "extra charges"),
    "moeda": ("moeda", "currency"),
    "localizador": ("localizador", "localizador da reserva", "booking reference", "reservation locator"),
    "numero_confirmacao": ("numero de confirmacao", "confirmacao da reserva", "confirmation number", "codigo de confirmacao"),
    "identificador_portal": ("id da reserva", "identificador da reserva", "reservation id", "booking id"),
}
_ROTULO_MAP = {_norm(label): campo for campo, aliases in _ROTULOS.items() for label in aliases}


def _linhas(texto: str) -> list[str]:
    saida: list[str] = []
    for linha in texto.splitlines():
        composta = re.match(
            r"(?i)^\s*check[- ]?in\s*:\s*(.*?)\s+check[- ]?out\s*:\s*(.*?)\s*$", linha
        )
        if composta:
            saida.extend((f"Check-In: {composta.group(1)}", f"Check-Out: {composta.group(2)}"))
            continue
        composta = re.match(r"(?i)^\s*categoria\s*:\s*(.*?)\s+tipo\s+apto\s*:\s*(.*?)\s*$", linha)
        if composta:
            saida.extend((f"Categoria: {composta.group(1)}", f"Tipo Apto: {composta.group(2)}"))
            continue
        # O leitor HTML separa células de tabela com |; trate cada uma como campo.
        partes = [parte.strip() for parte in re.split(r"\s*\|\s*", linha) if parte.strip()]
        if len(partes) > 1:
            for indice in range(0, len(partes) - 1, 2):
                saida.append(f"{partes[indice]}: {partes[indice + 1]}")
            if len(partes) % 2:
                saida.append(partes[-1])
        elif partes:
            saida.append(partes[0])
    return saida


def _rotulo_valor(linha: str) -> tuple[str, str] | None:
    divisao = re.match(r"^\s*(.{2,}?)\s*[:：]\s*(.*?)\s*$", linha)
    if not divisao:
        return None
    rotulo = _norm(divisao.group(1))
    campo = _ROTULO_MAP.get(rotulo)
    if rotulo == "cliente":
        campo = "cliente_reserva"
    hospedes_numerados = re.fullmatch(r"hospedes\s+(\d+)\s+adt", rotulo)
    if hospedes_numerados:
        campo = "hospede_principal" if hospedes_numerados.group(1) == "1" else "demais_hospedes"
    if not campo:
        numerado = re.fullmatch(r"(?:hospede|guest)\s+(\d+)", rotulo)
        if numerado:
            campo = "hospede_principal" if numerado.group(1) == "1" else "demais_hospedes"
    valor = divisao.group(2).strip()
    return (campo, valor) if campo and valor else None


def _data(valor: str) -> str | None:
    valor_data = re.search(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\b", valor)
    if not valor_data:
        return None
    original = valor_data.group(1)
    for formato in ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(original, formato).date().isoformat()
        except ValueError:
            continue
    return None


def _normalizar_cnpj(valor: str) -> str | None:
    caracteres = re.sub(r"[^A-Za-z0-9]", "", valor).upper()
    return caracteres if len(caracteres) == 14 and caracteres[-2:].isdigit() else None


def _email_agencia(valor: str) -> str | None:
    encontrados = re.findall(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", valor)
    return encontrados[0].casefold() if len(set(encontrados)) == 1 else None


def _valor_monetario(valor: str) -> tuple[str | None, str | None]:
    moeda = None
    if re.search(r"(?i)\bBRL\b|R\$", valor):
        moeda = "BRL"
    elif re.search(r"(?i)\bUSD\b", valor):
        moeda = "USD"
    elif re.search(r"(?i)\bEUR\b|€", valor):
        moeda = "EUR"
    match = re.search(r"(?:R\$|US\$|\$|€|BRL|USD|EUR)?\s*([0-9][0-9.,]*)", valor, re.I)
    return (match.group(1), moeda) if match else (None, moeda)


def extrair(texto: str, email_remetente: str | None = None) -> dict:
    dados = novo_voucher("B2B_RESERVAS")
    linhas = _linhas(texto)
    campos: dict[str, list[tuple[str, str, int]]] = {}
    emails: list[tuple[str, str, int]] = []
    cnpjs_agencia: list[tuple[str, str, int]] = []
    cnpjs_genericos: list[str] = []
    contexto = ""
    bloco_hospede = False
    cabecalho_agencia_aberto = True

    for indice, linha in enumerate(linhas, start=1):
        normalizada = _norm(linha)
        if normalizada.startswith(("hospede ", "guest ")):
            bloco_hospede = True
        elif any(chave in normalizada for chave in ("forma de pagamento", "dados para emissao", "dados para encaminhamento", "reservado por")):
            bloco_hospede = False
        if normalizada.startswith(("agencia:", "agencia ", "agency:")):
            cabecalho_agencia_aberto = False

        # Alguns PDFs do portal misturam o nome da tarifa e seu valor na mesma linha.
        diaria_inline = re.search(
            r"(?i)valor m[eé]dio da di[aá]ria(?:\s+para o per[ií]odo)?\s*:\s*(.+)$", linha
        )
        if diaria_inline:
            campos.setdefault("diaria", []).append((diaria_inline.group(1).strip(), linha, indice))

        # O número após "Reserva" é preservado como candidato, sem presumir se
        # o portal o utiliza como localizador ou número de confirmação.
        numero_reserva = re.match(r"(?i)^\s*reserva\s*:\s*(\d{6,})\s+confirmada\b", linha)
        if numero_reserva:
            campos.setdefault("numero_confirmacao", []).append((numero_reserva.group(1), linha, indice))

        if normalizada.startswith(("empresa ", "empresa:", "hotel", "emissor:")):
            contexto = "outro"
        elif any(chave in normalizada for chave in ("agencia", "agency", "agente")):
            contexto = "agencia"
        elif any(chave in normalizada for chave in ("hotel", "hospedagem", "check in", "reserva")):
            contexto = normalizada

        rotulado = _rotulo_valor(linha)
        if rotulado is None and bloco_hospede and re.match(r"(?i)^\s*nome\s*[:：]", linha):
            valor_nome = re.split(r"[:：]", linha, maxsplit=1)[1].strip()
            if valor_nome:
                rotulado = ("hospede_principal", valor_nome)
        if rotulado:
            campo, valor = rotulado
            if campo == "agencia_nome" and bloco_hospede:
                campo = "hospede_principal"
            campos.setdefault(campo, []).append((valor, linha, indice))
        for email in re.findall(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", linha):
            emails.append((email.casefold(), linha, indice))
        if cabecalho_agencia_aberto and re.search(r"(?i)\b(?:emissor|e-?mail)\b", linha):
            emails_topo = re.findall(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", linha)
            if emails_topo:
                campos.setdefault("agencia_email", []).append((emails_topo[0].casefold(), linha, indice))
                cabecalho_agencia_aberto = False
        cnpj_patterns = (
            r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)",
            r"(?<![A-Z0-9])[A-Z0-9]{12}\d{2}(?![A-Z0-9])",
        )
        cnpj_textos = [match.group(0) for pattern in cnpj_patterns for match in re.finditer(pattern, linha, re.I)]
        for valor_cnpj in dict.fromkeys(cnpj_textos):
            if (contexto == "agencia" or "agencia" in normalizada or "agency" in normalizada
                    or "faturamento" in normalizada):
                cnpjs_agencia.append((valor_cnpj, linha, indice))
            else:
                cnpjs_genericos.append(valor_cnpj)
        if re.match(r"(?i)^e?\s*mail\s*[:：]", linha) and contexto == "agencia":
            for email in re.findall(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", linha):
                campos.setdefault("agencia_email", []).append((email, linha, indice))

    fontes = dados["auditoria"]["fontes"]

    def atribuir(campo: str, destino: tuple[str, str], transform=lambda v: v.strip(), original_destino: tuple[str, str] | None = None) -> None:
        opcoes = campos.get(campo, [])
        valores = list(dict.fromkeys(item[0].strip() for item in opcoes if item[0].strip()))
        if len(valores) == 1:
            valor_original, linha, numero_linha = next(item for item in opcoes if item[0].strip() == valores[0])
            valor = transform(valor_original)
            if valor is not None:
                grupo, chave = destino
                dados[grupo][chave] = valor
                dados["auditoria"]["valores_originais"][f"{grupo}.{chave}"] = valor_original
                fontes[f"{grupo}.{chave}"] = {"linha": numero_linha, "rotulo": linha.split(":", 1)[0].strip()}
                if original_destino:
                    grupo_o, chave_o = original_destino
                    dados[grupo_o][chave_o] = valor_original
            else:
                dados["auditoria"]["opcoes_candidatas"][f"{destino[0]}.{destino[1]}"] = [valor_original]
                if original_destino:
                    grupo_o, chave_o = original_destino
                    dados[grupo_o][chave_o] = valor_original
        elif len(valores) > 1:
            dados["auditoria"]["opcoes_candidatas"][f"{destino[0]}.{destino[1]}"] = valores

    atribuir("hospede_principal", ("hospede", "nome_principal"))
    atribuir("demais_hospedes", ("hospede", "demais_hospedes"), lambda v: [x.strip() for x in re.split(r"[;,\n]+", v) if x.strip()])
    atribuir("agencia_nome", ("agencia", "nome"), lambda v: re.split(r"(?i)\s+(?:ponto de venda|cnpj)\s*:", v, maxsplit=1)[0].strip())
    cliente_opcoes = list(dict.fromkeys(v.strip() for v, _, _ in campos.get("cliente_reserva", []) if v.strip()))
    if cliente_opcoes:
        dados["auditoria"]["opcoes_candidatas"]["agencia.nome"] = cliente_opcoes
        cliente_linha = next(item for item in campos["cliente_reserva"] if item[0].strip() == cliente_opcoes[0])
        fontes["agencia.nome.candidato"] = {"linha": cliente_linha[2], "rotulo": "Cliente (requer confirmação de que corresponde à agência)"}
    atribuir("agencia_email", ("agencia", "email_contato"), _email_agencia)
    atribuir("faturamento_nome", ("agencia", "nome_faturamento"))
    atribuir("categoria", ("acomodacao", "categoria"))
    categoria = dados["acomodacao"]["categoria"]
    if categoria:
        detalhe = re.match(r"^\s*(.*?)\s*\(([^()]*)\)\s*$", categoria)
        if detalhe:
            dados["acomodacao"]["categoria"] = detalhe.group(1).strip() or None
            dados["acomodacao"]["descricao_categoria"] = detalhe.group(2).strip() or None
    atribuir("tipo_apartamento", ("acomodacao", "tipo_apartamento"))
    atribuir("composicao", ("acomodacao", "composicao"))
    atribuir("quantidade_unidades", ("acomodacao", "quantidade_unidades"), lambda v: int(re.search(r"\d+", v).group()) if re.search(r"\d+", v) else None)
    atribuir("checkin", ("periodo", "checkin"), _data, ("periodo", "checkin_original"))
    atribuir("checkout", ("periodo", "checkout"), _data, ("periodo", "checkout_original"))
    atribuir("localizador", ("reserva", "localizador"))
    atribuir("numero_confirmacao", ("reserva", "numero_confirmacao"))
    atribuir("identificador_portal", ("reserva", "identificador_portal"))

    if campos.get("numero_confirmacao"):
        item_confirmacao = campos["numero_confirmacao"][0]
        fontes["reserva.numero_confirmacao"] = {"linha": item_confirmacao[2], "rotulo": "Reserva (status Confirmada)"}

    # Alguns formatos imprimem a categoria do quarto sem rótulo entre o
    # endereço do hotel e a pensão. Preserva como candidata para conferência.
    for indice, linha in enumerate(linhas):
        if _norm(linha) == "luxo" and indice > 0 and "hotel" in _norm(" ".join(linhas[max(0, indice - 3):indice])):
            dados["auditoria"]["opcoes_candidatas"]["acomodacao.categoria"] = [linha.strip()]
            fontes["acomodacao.categoria.candidata"] = {"linha": indice + 1, "rotulo": "Categoria sem rótulo explícito"}
            break

    diarias = campos.get("diaria", [])
    if len({v for v, _, _ in diarias}) == 1 and diarias:
        original, linha, numero_linha = diarias[0]
        valor, moeda = _valor_monetario(original)
        if valor is None:
            dados["auditoria"]["opcoes_candidatas"]["financeiro.valor_diaria"] = [original]
        else:
            dados["financeiro"]["valor_diaria"] = valor
            dados["financeiro"]["valor_diaria_original"] = original
            dados["financeiro"]["moeda"] = moeda
            fontes["financeiro.valor_diaria"] = {"linha": numero_linha, "rotulo": linha.split(":", 1)[0].strip()}
    elif len({v for v, _, _ in diarias}) > 1:
        dados["auditoria"]["opcoes_candidatas"]["financeiro.valor_diaria"] = list(dict.fromkeys(v for v, _, _ in diarias))

    atribuir("valor_total", ("financeiro", "valor_total"), lambda v: _valor_monetario(v)[0], ("financeiro", "valor_total_original"))
    taxas = campos.get("taxas_adicionais", [])
    dados["financeiro"]["taxas_adicionais"] = list(dict.fromkeys(v for v, _, _ in taxas))
    atribuir("moeda", ("financeiro", "moeda"), lambda v: (
        "BRL" if _norm(v) in {"brl", "real", "reais", "real brasileiro"} or "r$" in v.casefold()
        else "USD" if _norm(v) in {"usd", "dolar", "dolares", "us dollar"}
        else "EUR" if _norm(v) in {"eur", "euro", "euros"} or "€" in v
        else v.strip()
    ))

    if not dados["agencia"]["email_contato"] and emails:
        dominio_remetente = (email_remetente or "").rsplit("@", 1)[-1].casefold()
        candidatos_email = list(dict.fromkeys(
            email for email, _, _ in emails
            if email.rsplit("@", 1)[-1] != dominio_remetente
            and email.rsplit("@", 1)[-1] not in {"b2breservas.com.br", "portal.b2breservas.com.br"}
        ))
        nomes_agencia = [
            _norm(dados["agencia"].get("nome") or ""),
            _norm(dados["agencia"].get("nome_faturamento") or ""),
        ]
        email_por_nome = []
        for email in candidatos_email:
            parte_dominio = email.rsplit("@", 1)[-1].split(".", 1)[0]
            if any(parte_dominio and parte_dominio in nome for nome in nomes_agencia):
                email_por_nome.append(email)
        if len(email_por_nome) == 1:
            email_agencia = email_por_nome[0]
            dados["agencia"]["email_contato"] = email_agencia
            dados["hits"]["email_contato_hospede"] = email_agencia
            linha_email = next(item for item in emails if item[0] == email_agencia)
            fontes["agencia.email_contato"] = {
                "linha": linha_email[2],
                "regra": "domínio do e-mail coincide com o nome comercial/faturamento",
            }
        elif candidatos_email:
            dados["auditoria"]["opcoes_candidatas"]["agencia.email_contato"] = candidatos_email
    cnpjs_agencia_unicos = list(dict.fromkeys(item[0] for item in cnpjs_agencia))
    if len(cnpjs_agencia_unicos) == 1:
        original = cnpjs_agencia_unicos[0]
        cnpj = _normalizar_cnpj(original)
        dados["agencia"]["cnpj_original"] = original
        dados["agencia"]["cnpj"] = cnpj or original
        dados["hits"]["empresa_cnpj"] = cnpj
        linha_cnpj = next(item for item in cnpjs_agencia if item[0] == original)
        fontes["agencia.cnpj"] = {"linha": linha_cnpj[2], "rotulo": linha_cnpj[1].split(":", 1)[0].strip()}
        if not cnpj:
            dados["auditoria"]["opcoes_candidatas"]["agencia.cnpj"] = [original]
    elif len(cnpjs_agencia_unicos) > 1:
        dados["auditoria"]["opcoes_candidatas"]["agencia.cnpj"] = cnpjs_agencia_unicos
    elif cnpjs_genericos:
        dados["auditoria"]["opcoes_candidatas"]["agencia.cnpj"] = list(dict.fromkeys(cnpjs_genericos))

    dados["hits"]["email_contato_hospede"] = dados["agencia"]["email_contato"]
    return validar(dados)

