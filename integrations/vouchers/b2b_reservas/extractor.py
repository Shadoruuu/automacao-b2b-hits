from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation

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
    "hotel_nome": ("hotel", "nome do hotel", "hotel name", "propriedade"),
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
    cnpjs_empresa: list[tuple[str, str, int]] = []
    nomes_empresa: list[tuple[str, int]] = []
    instrucoes_cobranca: list[tuple[str, str, int]] = []
    composicoes_explicitas: list[tuple[str, str, int]] = []
    contexto = ""
    bloco_hospede = False
    numero_hospede_atual: int | None = None
    quantidade_hospedes_explicita: int | None = None
    cabecalho_agencia_aberto = True

    for indice, linha in enumerate(linhas, start=1):
        normalizada = _norm(linha)
        identificador_hospede = re.match(r"^(?:hospede|guest)\s+(\d+)\b", normalizada)
        if identificador_hospede:
            bloco_hospede = True
            numero_hospede_atual = int(identificador_hospede.group(1))
        elif normalizada in {"hospedes", "guests"}:
            bloco_hospede = True
            numero_hospede_atual = None
        elif any(chave in normalizada for chave in ("forma de pagamento", "dados para emissao", "dados para encaminhamento", "reservado por")):
            bloco_hospede = False
            numero_hospede_atual = None
        contagem = re.match(r"^hospedes\s*:?\s*(\d+)(?:\s*(?:adt|adultos?|guests?)\b)?\s*$", normalizada)
        if not contagem:
            contagem = re.match(r"^(\d+)\s*(?:adt|adultos?|adults?)\b", normalizada)
        if contagem:
            quantidade_hospedes_explicita = int(contagem.group(1))
        if normalizada.startswith(("agencia:", "agencia ", "agency:")):
            cabecalho_agencia_aberto = False

        # Alguns PDFs do portal misturam o nome da tarifa e seu valor na mesma linha.
        diaria_inline = re.search(
            r"(?i)valor m[eé]dio da di[aá]ria(?:\s+para o per[ií]odo)?\s*:\s*(.+)$", linha
        )
        if diaria_inline:
            campos.setdefault("diaria", []).append((diaria_inline.group(1).strip(), linha, indice))

        # O número após "Reserva" é preservado como candidato, sem presumir se
        # o portal o utiliza como localizador ou número de confirmação. O
        # voucher de cancelamento traz "Reserva: N Cancelada" (2026-12-08).
        numero_reserva = re.match(r"(?i)^\s*reserva\s*:\s*(\d{6,})\s+(?:confirmada|cancelada)\b", linha)
        if numero_reserva:
            campos.setdefault("numero_confirmacao", []).append((numero_reserva.group(1), linha, indice))

        if normalizada.startswith(("empresa ", "empresa:")):
            contexto = "empresa"
            empresa = re.match(r"(?i)^\s*empresa\s*:\s*(.*)$", linha)
            if empresa:
                nome = re.split(r"(?i)\s+cnpj\s*:", empresa.group(1), maxsplit=1)[0].strip(" -:|")
                if nome:
                    nomes_empresa.append((nome, indice))
        elif normalizada.startswith(("hotel", "emissor:")):
            contexto = "outro"
        # Só o RÓTULO (palavra inteira) decide o contexto de agência: um valor
        # como "Nome: AGENCIA X VIAGENS" ou um e-mail "x@agenciay.com.br" não
        # pode transformar o CNPJ seguinte (da empresa) em 2º CNPJ da agência.
        elif re.search(r"\b(?:agencia|agency|agente)\b",
                       _norm(linha.split(":", 1)[0]) if ":" in linha else normalizada):
            contexto = "agencia"
        elif any(chave in normalizada for chave in ("hotel", "hospedagem", "check in", "reserva")):
            contexto = normalizada

        # Layout com "Agência:" no fim da linha do Emissor (voucher 25629183, VOLL):
        # "Emissor: X  Email: y  Telefone: z  Agência: VOLL S.A". A linha seguinte
        # ("Ponto de venda: ...  CNPJ: ...") é o CNPJ da agência.
        agencia_inline = None
        if not bloco_hospede and not normalizada.startswith(("agencia", "agency")):
            agencia_inline = re.search(r"(?i)(?<!\S)ag[eê]ncia\s*:\s*(.+?)\s*(?:\s{2,}|$)", linha)
        if agencia_inline:
            contexto = "agencia"
            campos.setdefault("agencia_nome", []).append((agencia_inline.group(1).strip(), linha, indice))

        rotulado = _rotulo_valor(linha)
        if rotulado is None and bloco_hospede and re.match(r"(?i)^\s*nome\s*[:：]", linha):
            valor_nome = re.split(r"[:：]", linha, maxsplit=1)[1].strip()
            if valor_nome:
                campo_nome = "hospede_principal" if numero_hospede_atual in (None, 1) and not campos.get("hospede_principal") else "demais_hospedes"
                rotulado = (campo_nome, valor_nome)
        if rotulado:
            campo, valor = rotulado
            if campo == "agencia_nome" and bloco_hospede:
                campo = "hospede_principal"
            campos.setdefault(campo, []).append((valor, linha, indice))
            if campo in {"tipo_apartamento", "composicao"}:
                config = re.search(r"(?i)\b(casal|twin)\b", valor)
                if config:
                    composicoes_explicitas.append((config.group(1).upper(), linha, indice))

        rotulo_normalizado = _norm(linha.split(":", 1)[0]) if ":" in linha else ""
        if rotulo_normalizado in {"despesas autorizadas", "itens de faturamento", "observacao", "observacoes", "forma de pagamento"}:
            valor_instrucao = linha.split(":", 1)[1].strip() if ":" in linha else ""
            valor_instrucao = re.sub(r"(?i)\btoken\s*:\s*\S+", "[token omitido]", valor_instrucao)
            if rotulo_normalizado == "itens de faturamento" and re.search(r"(?i)\bexceto\s*$", valor_instrucao):
                continuacao = linhas[indice].strip() if indice < len(linhas) else ""
                if continuacao and ":" not in continuacao and len(continuacao) < 100:
                    valor_instrucao = f"{valor_instrucao} {continuacao}"
            if valor_instrucao:
                instrucoes_cobranca.append((rotulo_normalizado, valor_instrucao, indice))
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
            if contexto == "empresa":
                cnpjs_empresa.append((valor_cnpj, linha, indice))
            elif (contexto == "agencia" or "agencia" in normalizada or "agency" in normalizada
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
    outros_hospedes = list(dict.fromkeys(v.strip() for v, _, _ in campos.get("demais_hospedes", []) if v.strip()))
    dados["hospede"]["demais_hospedes"] = outros_hospedes
    nomes_encontrados = int(bool(dados["hospede"]["nome_principal"])) + len(outros_hospedes)
    dados["hospede"]["quantidade_hospedes"] = quantidade_hospedes_explicita or (nomes_encontrados or None)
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
    configs_unicas = list(dict.fromkeys(valor for valor, _, _ in composicoes_explicitas))
    if len(configs_unicas) == 1:
        dados["acomodacao"]["composicao"] = configs_unicas[0]
        item = next(item for item in composicoes_explicitas if item[0] == configs_unicas[0])
        fontes["acomodacao.composicao"] = {"linha": item[2], "rotulo": item[1].split(":", 1)[0].strip()}
    elif len(configs_unicas) > 1:
        dados["auditoria"]["opcoes_candidatas"]["acomodacao.composicao"] = configs_unicas
    atribuir("quantidade_unidades", ("acomodacao", "quantidade_unidades"), lambda v: int(re.search(r"\d+", v).group()) if re.search(r"\d+", v) else None)
    atribuir("checkin", ("periodo", "checkin"), _data, ("periodo", "checkin_original"))
    atribuir("checkout", ("periodo", "checkout"), _data, ("periodo", "checkout_original"))
    _periodo_pelas_diarias(linhas, dados)
    _hotel_do_voucher(linhas, campos, dados)
    atribuir("localizador", ("reserva", "localizador"))
    atribuir("numero_confirmacao", ("reserva", "numero_confirmacao"))
    atribuir("identificador_portal", ("reserva", "identificador_portal"))

    if campos.get("numero_confirmacao"):
        item_confirmacao = campos["numero_confirmacao"][0]
        fontes["reserva.numero_confirmacao"] = {"linha": item_confirmacao[2], "rotulo": "Reserva (status Confirmada)"}

    # Alguns PDFs mostram CASAL/TWIN como valor isolado na área do hotel.
    for indice, linha in enumerate(linhas):
        config = _norm(linha)
        if config in {"casal", "twin"} and "hotel" in _norm(" ".join(linhas[max(0, indice - 4):indice])):
            composicoes_explicitas.append((config.upper(), linha, indice + 1))
    configs_unicas = list(dict.fromkeys(valor for valor, _, _ in composicoes_explicitas))
    if len(configs_unicas) == 1:
        dados["acomodacao"]["composicao"] = configs_unicas[0]
    elif len(configs_unicas) > 1:
        dados["acomodacao"]["composicao"] = None
        dados["auditoria"]["opcoes_candidatas"]["acomodacao.composicao"] = configs_unicas

    quantidade_hospedes = dados["hospede"]["quantidade_hospedes"]
    if quantidade_hospedes == 1:
        dados["hits"]["composicao_quarto"] = "CASAL"
        fontes["hits.composicao_quarto"] = {"regra": "ocupacao de 1 hospede usa quarto CASAL"}
        if dados["acomodacao"]["composicao"] == "TWIN":
            dados["auditoria"]["opcoes_candidatas"]["hits.composicao_quarto"] = [
                "CASAL (regra para 1 hospede)", "TWIN (configuracao explicita no voucher)"
            ]
    elif quantidade_hospedes == 2:
        if dados["acomodacao"]["composicao"] in {"CASAL", "TWIN"}:
            dados["hits"]["composicao_quarto"] = dados["acomodacao"]["composicao"]
            fontes["hits.composicao_quarto"] = {"regra": "configuracao explicita do voucher para 2 hospedes"}
        elif "acomodacao.composicao" not in dados["auditoria"]["opcoes_candidatas"]:
            dados["hits"]["composicao_quarto"] = "TWIN"
            fontes["hits.composicao_quarto"] = {"regra": "TWIN padrao para 2 hospedes, salvo CASAL explicito no voucher"}

    # Alguns formatos imprimem a categoria do quarto sem rótulo entre o
    # endereço do hotel e a pensão. Só aceita as categorias que o robô sabe
    # escolher no HITS (Luxo e Standard); qualquer outra continua bloqueada.
    for indice, linha in enumerate(linhas):
        if (_norm(linha) in {"luxo", "standard", "std"} and indice > 0 and not dados["acomodacao"]["categoria"]
                and ("hotel" in _norm(" ".join(linhas[max(0, indice - 3):indice]))
                     or _CIDADE_UF.match(linhas[indice - 1]))):
            dados["auditoria"]["opcoes_candidatas"]["acomodacao.categoria"] = [linha.strip()]
            dados["acomodacao"]["categoria"] = linha.strip()
            dados["auditoria"]["opcoes_candidatas"].pop("acomodacao.categoria", None)
            fontes.pop("acomodacao.categoria.candidata", None)
            dados["auditoria"]["valores_originais"]["acomodacao.categoria"] = linha.strip()
            fontes["acomodacao.categoria"] = {"linha": indice + 1, "rotulo": "Categoria no bloco do hotel"}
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

    nomes_empresa_unicos = list(dict.fromkeys(nome for nome, _ in nomes_empresa))
    if len(nomes_empresa_unicos) == 1:
        dados["pagamento"]["empresa_nome"] = nomes_empresa_unicos[0]
        fonte_empresa = next(item for item in nomes_empresa if item[0] == nomes_empresa_unicos[0])
        fontes["pagamento.empresa_nome"] = {"linha": fonte_empresa[1], "rotulo": "Empresa"}
    elif len(nomes_empresa_unicos) > 1:
        dados["auditoria"]["opcoes_candidatas"]["pagamento.empresa_nome"] = nomes_empresa_unicos

    cnpjs_empresa_unicos = list(dict.fromkeys(valor for valor, _, _ in cnpjs_empresa))
    if len(cnpjs_empresa_unicos) == 1:
        original = cnpjs_empresa_unicos[0]
        dados["pagamento"]["empresa_cnpj_original"] = original
        dados["pagamento"]["empresa_cnpj"] = _normalizar_cnpj(original) or original
        item_empresa = next(item for item in cnpjs_empresa if item[0] == original)
        fontes["pagamento.empresa_cnpj"] = {"linha": item_empresa[2], "rotulo": "Empresa"}
    elif len(cnpjs_empresa_unicos) > 1:
        dados["auditoria"]["opcoes_candidatas"]["pagamento.empresa_cnpj"] = cnpjs_empresa_unicos

    modalidades: list[str] = []
    textos_instrucao: list[str] = []
    for rotulo_instrucao, valor_instrucao, linha_instrucao in instrucoes_cobranca:
        textos_instrucao.append(f"{rotulo_instrucao}: {valor_instrucao}")
        normal_instrucao = _norm(valor_instrucao)
        # "Forma de pagamento: Cartão de Crédito" (com token) é o cartão virtual do B2B,
        # mesmo sem a linha "DEBITAR NO CARTAO" (confirmado pelo usuário em 2026-12-03).
        if (re.search(r"\bdebit\w*\b.{0,40}\bcartao\b", normal_instrucao)
                or "cartao virtual" in normal_instrucao
                or re.fullmatch(r"cv", normal_instrucao)
                or (rotulo_instrucao == "forma de pagamento" and "cartao de credito" in normal_instrucao)):
            modalidades.append("CV")
        if re.search(r"\bfaturad[oa]\b", normal_instrucao):
            modalidades.append("FATURADO")
        if "pagamento direto" in normal_instrucao:
            modalidades.append("PAGAMENTO_DIRETO")
        if rotulo_instrucao == "forma de pagamento":
            dados["pagamento"]["meio_pagamento_informado"] = valor_instrucao
    dados["pagamento"]["instrucoes_cobranca"] = list(dict.fromkeys(textos_instrucao))
    extras = _despesas_extras(valor for _, valor, _ in instrucoes_cobranca)
    if extras:
        dados["pagamento"]["despesas_extras"] = extras
        fontes["pagamento.despesas_extras"] = {"regra": "Despesas autorizadas incluem extras (2026-12-09)"}
    modalidades_unicas = list(dict.fromkeys(modalidades))
    if len(modalidades_unicas) == 1:
        dados["pagamento"]["modalidade"] = modalidades_unicas[0]
        fontes["pagamento.modalidade"] = {
            "regra": {
                "CV": "voucher orienta debitar no cartão",
                "FATURADO": "voucher indica faturamento",
                "PAGAMENTO_DIRETO": "voucher indica pagamento direto na acomodação",
            }[modalidades_unicas[0]],
        }
    elif len(modalidades_unicas) > 1:
        dados["auditoria"]["opcoes_candidatas"]["pagamento.modalidade"] = modalidades_unicas
    # A empresa no HITS é sempre a agência ("Reservado por"), também no faturado;
    # o CNPJ do bloco Empresa ("Reservado para") fica só em pagamento.empresa_cnpj.

    estacionamento_com_custo = False
    for linha in linhas:
        linha_norm = _norm(linha)
        if "estacionamento" not in linha_norm:
            continue
        if any(termo in linha_norm for termo in ("sem custo", "gratuito", "cortesia")):
            estacionamento_com_custo = False
        elif ("com custo" in linha_norm or "cobrado" in linha_norm or "cobrada" in linha_norm
              or "taxa" in linha_norm or re.search(r"R\s*\$", linha, re.I)):
            estacionamento_com_custo = True
    dados["pagamento"]["estacionamento_com_custo"] = estacionamento_com_custo
    dados["hits"]["observacao_hits"] = _montar_observacao_hits(dados)
    fontes["hits.observacao_hits"] = {"regra": "modelo B2B preenchido com os dados extraidos e regras de ocupacao/pagamento"}

    dados["hits"]["email_contato_hospede"] = dados["agencia"]["email_contato"]
    return validar(dados)


_FAIXA_DIARIAS = re.compile(
    r"(\d{1,2}/\d{1,2}/\d{4})\s*(?:à|a|ate|até|-|–)\s*(\d{1,2}/\d{1,2}/\d{4})", re.IGNORECASE
)


def _periodo_pelas_diarias(linhas: list[str], dados: dict) -> None:
    """Check-in/out pelo bloco "Diárias" (ex.: "07/12/2026 à 10/12/2026 195.00").

    Só preenche o que os rótulos não trouxeram. Várias faixas (tarifas por
    período) precisam ser contíguas: início da primeira, fim da última.
    """
    if dados["periodo"]["checkin"] and dados["periodo"]["checkout"]:
        return
    faixas: list[tuple[str, str, str, int]] = []
    em_diarias = False
    for indice, linha in enumerate(linhas, start=1):
        if _norm(linha).startswith("diarias"):
            em_diarias = True
        encontrada = _FAIXA_DIARIAS.search(linha)
        if encontrada and (em_diarias or _norm(linha).startswith("diarias")):
            inicio, fim = _data(encontrada.group(1)), _data(encontrada.group(2))
            if inicio and fim and (inicio, fim) not in [(f[0], f[1]) for f in faixas]:
                faixas.append((inicio, fim, linha, indice))
        elif em_diarias and faixas and not encontrada:
            break
    if not faixas:
        return
    contiguas = all(faixas[i][1] == faixas[i + 1][0] for i in range(len(faixas) - 1))
    if not contiguas:
        dados["auditoria"]["opcoes_candidatas"]["periodo.diarias"] = [f"{f[0]} a {f[1]}" for f in faixas]
        return
    fontes = dados["auditoria"]["fontes"]
    if not dados["periodo"]["checkin"]:
        dados["periodo"]["checkin"] = faixas[0][0]
        dados["periodo"]["checkin_original"] = _FAIXA_DIARIAS.search(faixas[0][2]).group(1)
        fontes["periodo.checkin"] = {"linha": faixas[0][3], "rotulo": "Diárias (início da faixa)"}
    if not dados["periodo"]["checkout"]:
        dados["periodo"]["checkout"] = faixas[-1][1]
        dados["periodo"]["checkout_original"] = _FAIXA_DIARIAS.search(faixas[-1][2]).group(2)
        fontes["periodo.checkout"] = {"linha": faixas[-1][3], "rotulo": "Diárias (fim da faixa)"}


_CIDADE_UF = re.compile(r"^\s*([^,:|]{2,}),\s*([A-Z]{2})\s*$")


def _hotel_do_voucher(linhas: list[str], campos: dict, dados: dict) -> None:
    """Nome do hotel: rótulo explícito ("Hotel: ...") ou, no PDF do portal,
    o bloco sem rótulo "TRI HOTEL SMART / CHAPECO / CHAPECO, SC" — o nome pode
    vir quebrado em várias linhas, que terminam na linha "CIDADE, UF"."""
    fontes = dados["auditoria"]["fontes"]
    rotulados = list(dict.fromkeys(v.strip() for v, _, _ in campos.get("hotel_nome", []) if v.strip()))
    if len(rotulados) == 1:
        dados["hotel"]["nome"] = " ".join(rotulados[0].split())
        item = next(i for i in campos["hotel_nome"] if i[0].strip() == rotulados[0])
        fontes["hotel.nome"] = {"linha": item[2], "rotulo": item[1].split(":", 1)[0].strip()}
        return
    if len(rotulados) > 1:
        dados["auditoria"]["opcoes_candidatas"]["hotel.nome"] = rotulados
        return

    blocos: list[tuple[str, str | None, int]] = []
    for indice, linha in enumerate(linhas):
        # Achado ao vivo em 2026-12-10 (25634309): o portal também escreve
        # "TRI SMART SANTA / MARIA", sem a palavra HOTEL.
        if not _norm(linha).startswith(("tri hotel", "tri ")) or ":" in linha:
            continue
        partes = [linha.strip()]
        cidade_uf = None
        for seguinte in linhas[indice + 1:indice + 4]:
            cidade = _CIDADE_UF.match(seguinte)
            if cidade:
                cidade_uf = f"{cidade.group(1).strip()}, {cidade.group(2)}"
                break
            if ":" in seguinte or not seguinte.strip() or len(seguinte) > 40:
                break
            partes.append(seguinte.strip())
        if cidade_uf:  # sem a linha "CIDADE, UF" logo abaixo, não é o bloco do hotel
            blocos.append((" ".join(" ".join(partes).split()), cidade_uf, indice + 1))
    nomes = list(dict.fromkeys(b[0] for b in blocos))
    if len(nomes) == 1:
        nome, cidade_uf, numero_linha = blocos[0]
        dados["hotel"]["nome"] = nome
        dados["hotel"]["cidade_uf"] = cidade_uf
        fontes["hotel.nome"] = {"linha": numero_linha, "regra": "bloco do hotel sem rótulo, antes de 'CIDADE, UF'"}
    elif len(nomes) > 1:
        dados["auditoria"]["opcoes_candidatas"]["hotel.nome"] = nomes


def _formatar_valor_observacao(valor: str | None, moeda: str | None) -> str | None:
    if not valor:
        return None
    original = str(valor).replace("\u00a0", "").strip()
    if "," in original and "." in original:
        if original.rfind(",") > original.rfind("."):
            original = original.replace(".", "").replace(",", ".")
        else:
            original = original.replace(",", "")
    elif "," in original:
        original = original.replace(",", ".")
    try:
        numero = Decimal(original)
    except InvalidOperation:
        return None
    formatado = f"{numero:,.2f}"
    if moeda == "BRL":
        formatado = formatado.replace(",", "X").replace(".", ",").replace("X", ".")
        return f"R$ {formatado}"
    return f"{moeda} {formatado}" if moeda else formatado


def _despesas_extras(instrucoes) -> str | None:
    """"Despesas autorizadas: FATURAR DIARIAS E EXTRAS (EXCETO BEBIDAS
    ALCOOLICAS)" -> "EXTRAS (EXCETO BEBIDAS ALCOOLICAS)". None quando o
    voucher autoriza só diárias (com ou sem café)."""
    for texto in instrucoes:
        trecho = re.split(r"(?i)despesas\s+autorizadas\s*:", texto)[-1]
        achado = re.search(r"(?i)\bextras?\b(.*)", trecho)
        if not achado or re.search(r"(?i)\bsem\s+extras?\b", trecho):
            continue
        excecao = re.search(r"(?i)\(?\s*exceto\s+([^)]+?)\s*\)?\s*$", achado.group(1))
        texto_extras = "EXTRAS"
        if excecao:
            texto_extras += f" (EXCETO {' '.join(excecao.group(1).split()).upper()})"
        return texto_extras
    return None


def _montar_observacao_hits(dados: dict) -> str:
    linhas: list[str] = []
    modalidade = dados["pagamento"].get("modalidade")
    extras = dados["pagamento"].get("despesas_extras")
    # Faturada (modelo do usuário, 2026-12-09): a observação abre com o que
    # faturar, "FATURAR DIÁRIAS" ou "FATURAR DIÁRIAS E EXTRAS (EXCETO ...)",
    # e não leva a linha PAGTO.
    if modalidade == "FATURADO":
        linhas.append(f"FATURAR DIÁRIAS E {extras}" if extras else "FATURAR DIÁRIAS")
    quantidade = dados["hospede"].get("quantidade_hospedes")
    if quantidade == 1:
        tipo_ocupacao = "SGL"
    elif quantidade == 2:
        tipo_ocupacao = dados["hits"].get("composicao_quarto")
    else:
        tipo_ocupacao = dados["hits"].get("composicao_quarto")

    primeira_linha = [valor for valor in (
        tipo_ocupacao,
        dados["acomodacao"].get("categoria"),
        _formatar_valor_observacao(
            dados["financeiro"].get("valor_diaria"), dados["financeiro"].get("moeda")
        ),
    ) if valor]
    if primeira_linha:
        linhas.append(" ".join(str(valor).upper() if indice < 2 else str(valor) for indice, valor in enumerate(primeira_linha)))
    confirmacao = dados["reserva"].get("numero_confirmacao") or dados["reserva"].get("localizador")
    linhas.append(f"B2B ({confirmacao})" if confirmacao else "B2B")
    # Cartão que autoriza debitar extras: a linha do pagamento diz quais, com
    # a exceção do voucher (pedido de 2026-12-09).
    if modalidade == "CV":
        cobertura = f"DAS DIÁRIAS E {extras}" if extras else "DAS DIÁRIAS"
        linhas.append(f"PAGTO {cobertura} VIA CV (B2B)")
    elif modalidade == "PAGAMENTO_DIRETO":
        linhas.append("PAGTO DIRETO PELO HÓSPEDE NA ACOMODAÇÃO (B2B)")
    linhas.append("NF CONFORME VOUCHER")
    # Padrão da equipe: entra em toda observação, cobre o voucher ou não.
    linhas.append("ESTACIONAMENTO COM CUSTO")
    return "\n".join(linhas)

