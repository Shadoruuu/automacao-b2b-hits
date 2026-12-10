"""Regras puras da inserção no HITS (sem navegador, sem I/O).

Extraídas de sistema_reservas.py para poderem ser testadas isoladamente.
Os comentários com data registram de onde veio cada regra (pedidos da
equipe e achados ao vivo do projeto de origem).
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher

from .erros import ErroTemporario, ErroValidacao

# ------------------------------------------------------------- texto/nomes


def sem_acento(texto: str | None) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c))


def normalizar_nome_hotel(nome: str | None) -> str:
    """A grafia do hotel no voucher/e-mail pode divergir da do HITS em
    acento/espaçamento/maiúscula (o HITS muda acento sem aviso — 2026-09-12).
    "&" vale "e": o voucher B2B escreve "TRI HOTEL E FLAT CAXIAS" para o
    "Tri Hotel & Flat Caxias" do HITS (2026-12-08)."""
    texto = (nome or "").replace("&", " e ")
    return sem_acento(re.sub(r"\s+", " ", texto).strip().casefold())


def normalizar_nome_empresa(nome: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", normalizar_nome_hotel(nome)).strip()


def normalizar_espacos(texto: str | None) -> str:
    return re.sub(r"\s+", " ", texto or "").strip()


def so_digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def so_digitos_ou_texto(valor: str | None) -> str:
    """Compara contato sem a máscara que o HITS põe no telefone ("(54) 9..."):
    telefone vira só dígitos; e-mail fica minúsculo."""
    valor = str(valor or "").strip()
    return valor.lower() if "@" in valor else so_digitos(valor)


def pontuacao_empresa(consulta: str, sugestao: str) -> float:
    """Compara nomes mesmo quando a sugestão inclui CNPJ, e-mail ou endereço."""
    a = normalizar_nome_empresa(consulta)
    b = normalizar_nome_empresa(sugestao)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if b.startswith(a) or a.startswith(b):
        return 0.96
    tokens_a, tokens_b = set(a.split()), set(b.split())
    cobertura = len(tokens_a & tokens_b) / max(len(tokens_a), 1)
    sequencia = SequenceMatcher(None, a, b).ratio()
    return max(cobertura, sequencia)


def resolver_hotel(hotel_bruto: str, hoteis: list[dict]) -> str:
    """Grafia exata do catálogo (hoteis_rede.yaml) para o nome lido do voucher.
    Sem correspondência, ErroValidacao: reserva no hotel errado é dado real
    incorreto no sistema — não adivinhar."""
    alvo = normalizar_nome_hotel(hotel_bruto)
    for hotel in hoteis:
        if normalizar_nome_hotel(hotel.get("nome", "")) == alvo:
            return hotel["nome"]
    # Achado ao vivo em 2026-12-10 (25634309): o voucher B2B também escreve
    # "TRI SMART SANTA MARIA", sem "HOTEL". Vale só se casar uma unidade só.
    sem_hotel = lambda nome: re.sub(r"^tri hotel ", "tri ", normalizar_nome_hotel(nome))
    iguais = [hotel["nome"] for hotel in hoteis if sem_hotel(hotel.get("nome", "")) == sem_hotel(hotel_bruto)]
    if len(iguais) == 1:
        return iguais[0]
    raise ErroValidacao(
        f"Hotel {hotel_bruto!r} não corresponde a nenhuma unidade de hoteis_rede.yaml — reserva não criada."
    )


# ------------------------------------------------------------ categoria

# Regra de categoria (pedido de 2026-11-23: "as coobrastur devem sempre estar
# em categoria standard"). No HITS, 12 dos 23 hotéis não têm Standard — a
# básica deles é a Luxo. Então: Standard quando o hotel tem; senão a Luxo
# básica. Nunca Superior, Suíte, Master, Flat, Slim nem PNE.
NIVEIS_ACIMA = ("SUPERIOR", "SUITE", "MASTER", "FLAT", "SLIM", "EXECUTIVA", "TEMATICA", "PNE")
# B2B (pedido de 2026-12-07): sem quarto na categoria vendida, sobe um nível
# nesta ordem. Nunca desce: Standard só quando o voucher vendeu Standard.
ORDEM_UPGRADE = ("STANDARD", "LUXO", "SUPERIOR")
ROTULO_NIVEL = {"STANDARD": "STD", "LUXO": "LUXO", "SUPERIOR": "SUP"}
TIPOS = {
    "SINGLE": re.compile(r"\bSGL\b|\bSINGLE\b"),
    "CASAL": re.compile(r"\bCA(SAL)?\b(?!\s*\+\s*\d)"),
    "CASAL +1": re.compile(r"\bCA(SAL)?\s*\+\s*1\b|\bC\+1"),
    "CASAL +2": re.compile(r"\bCA(SAL)?\s*\+\s*2\b|\bC\+2"),
    "TWIN": re.compile(r"\bTW(IN)?\b"),
    "TRIPLO": re.compile(r"\bTPL\b|\bTRIPL"),
}
# Reserva SINGLE no B2B (pedido de 2026-12-08), dentro de cada nível: categoria
# SGL do hotel → CASAL ou TWIN, a que tiver mais quartos disponíveis → CASAL+1
# e afins. Levantamento ao vivo dos 23 hotéis no mesmo dia: SGL em Smart
# Caxias, Lajeado, Florianópolis, Xanxerê e Brusque; o Brusque é exceção
# (pedido do usuário). SLIM nunca, em nenhum hotel (já em NIVEIS_ACIMA).
# Todas as categorias SGL/CA/TW olhadas têm a arrumação SINGLE.
HOTEIS_SEM_SINGLE = ("Tri Hotel Executive Brusque",)
DEPOIS_DE_CASAL_TWIN = ("CASAL +1", "TRIPLO", "CASAL +2")
# Categorias que servem para qualquer composição, por código do bloco (pedido
# de 2026-12-08): a "LUXO" do Canela tem sempre 4 camas e todas as arrumações
# (CASAL, CASAL+1, CASAL+2, QUADRUPLO SOLTEIRO, SINGLE, TRIPLO SOLTEIRO, TWIN —
# lidas ao vivo no mesmo dia); o robô só escolhe a arrumação certa.
CATEGORIAS_TODAS_COMPOSICOES = {"Tri Hotel Canela": ("LUXO",)}
# Hotéis que só têm Standard (pedido de 2026-12-08): voucher de outro nível
# vai para a Standard, com aviso na observação para conferir.
HOTEIS_SO_STANDARD = ("Tri Hotel Smart Santa Maria",)


def _do_hotel(hotel: str, nomes) -> bool:
    return normalizar_nome_hotel(hotel) in {normalizar_nome_hotel(h) for h in nomes}


def _codigo_bloco(descricao: str) -> str:
    return next((l.strip() for l in (descricao or "").split("\n") if l.strip()), "").upper()


def quartos_disponiveis(descricao: str) -> int:
    """"12 Disponível" do bloco da busca; 0 se o bloco não disser."""
    achado = re.search(r"(?i)(?<!\d)(\d+)\s+dispon", descricao or "")
    return int(achado.group(1)) if achado else 0


def _escolha_single(elegiveis: list[int], cabecalhos: list[str], descricoes: list[str],
                    aceita_sgl: bool, flexiveis: frozenset[int] = frozenset()) -> tuple[int | None, str]:
    """Categoria para 1 hóspede entre as `elegiveis` de um nível."""
    def mais_vagas(indices: list[int]) -> int:
        return max(indices, key=lambda i: quartos_disponiveis(descricoes[i]))   # empate: a 1ª

    def do_tipo(tipo: str) -> list[int]:
        return [i for i in elegiveis if i in flexiveis or (TIPOS[tipo].search(cabecalhos[i])
                and (tipo == "SINGLE" or not TIPOS["SINGLE"].search(cabecalhos[i])))]

    singles = do_tipo("SINGLE") if aceita_sgl else []
    if singles:
        return mais_vagas(singles), "SINGLE"
    casais, twins = do_tipo("CASAL"), do_tipo("TWIN")
    if casais or twins:
        vagas_casal = sum(quartos_disponiveis(descricoes[i]) for i in casais)
        vagas_twin = sum(quartos_disponiveis(descricoes[i]) for i in twins)
        if twins and (not casais or vagas_twin > vagas_casal):
            return mais_vagas(twins), "TWIN"
        return mais_vagas(casais), "CASAL"
    for tipo in DEPOIS_DE_CASAL_TWIN:
        candidatas = do_tipo(tipo)
        if candidatas:
            return mais_vagas(candidatas), tipo
    return None, ""


def cabecalho_categoria(descricao: str) -> str:
    """Código + nome da categoria (1ª e 2ª linha do bloco da busca)."""
    linhas = [linha.strip() for linha in descricao.split("\n") if linha.strip()]
    return sem_acento(" ".join(linhas[:2])).upper()


def e_standard(cabecalho: str) -> bool:
    return bool(re.search(r"\bSTANDARD\b|\bSTD\b", cabecalho))


def nivel_da_categoria_vendida(categoria: str | None) -> str | None:
    """Nível do HITS para a categoria escrita no voucher ("LUXO", "STANDARD",
    "STD"). Outras (Superior, Suíte...) ficam None: o robô não as escolhe
    sozinho, e o adaptador B2B bloqueia antes."""
    texto = sem_acento(categoria or "").upper()
    if re.search(r"\bLUXO\b", texto) and not any(m in texto for m in NIVEIS_ACIMA):
        return "LUXO"
    if e_standard(texto) and not any(m in texto for m in NIVEIS_ACIMA):
        return "STANDARD"
    return None


def nivel_da_categoria_hits(nome: str | None) -> str | None:
    """Nível (STANDARD, LUXO ou SUPERIOR) de uma categoria do HITS pelo nome
    ("LUXO CA", "CASAL STANDARD", "SUPERIOR CA"), pela mesma regra da
    escolha: sem Standard e sem nível acima, é a Luxo básica. Suíte, Master,
    PNE etc. ficam None."""
    cab = sem_acento(nome or "").upper().strip()
    if not cab:
        return None
    if "SUPERIOR" in cab and not any(m in cab for m in NIVEIS_ACIMA if m != "SUPERIOR"):
        return "SUPERIOR"
    if any(m in cab for m in NIVEIS_ACIMA):
        return None
    return "STANDARD" if e_standard(cab) else "LUXO"


def categoria_diferente(vendida: str | None, alocada: str | None) -> bool | None:
    """True se a categoria em que a reserva ficou no HITS não é do nível
    vendido no voucher; None quando falta um dos dois para comparar."""
    if not vendida or not alocada:
        return None
    nivel_vendido = nivel_da_categoria_vendida(vendida)
    return nivel_vendido is None or nivel_da_categoria_hits(alocada) != nivel_vendido


def nivel_coobrastur(nomes_categorias: list[str]) -> str:
    """"STANDARD" se o hotel tem alguma categoria Standard; senão "LUXO"."""
    return "STANDARD" if any(e_standard(cabecalho_categoria(n)) for n in nomes_categorias) else "LUXO"


def escolher_categoria(
    descricoes: list[str], qtd_hospedes: int, tipo_quarto: str = "", nivel: str | None = None,
    nivel_obrigatorio: str | None = None, indisponiveis: set[int] | frozenset[int] = frozenset(),
    hotel: str = "", canal: str = "",
) -> tuple[int, str, bool, str | None]:
    """Escolhe a categoria entre os blocos devolvidos pela busca do HITS.

    `tipo_quarto` com TWIN/SOLTEIRO pede twin. `nivel` é só palpite externo e
    não manda na escolha (pedido de 2026-11-23). Preferência: Standard → Luxo
    básica, pela composição (casal / casal+1 / twin / triplo).

    Devolve (índice, rótulo da observação, montar_casal, motivo_conferir).
    montar_casal é sempre False desde 2026-11-26 (casal nunca vai em twin).
    motivo_conferir vem preenchido quando nada do padrão servia e foi usada
    qualquer categoria disponível (pedido de 2026-11-23). Levanta
    ErroTemporario só quando não há categoria utilizável.

    `nivel_obrigatorio` ("STANDARD" ou "LUXO") vem da categoria VENDIDA no
    voucher (B2B). Pedido de 2026-12-03: o B2B vendeu LUXO e o robô criou em
    CAST (Casal Standard) no Xanxerê — incorreto. Pedido de 2026-12-07: se a
    busca não trouxer quarto do nível vendido (a categoria some da tela ou
    aparece com 0 disponível), sobe na ORDEM_UPGRADE (Standard → Luxo →
    Superior) e avisa na observação; nunca desce, nunca "qualquer categoria".

    Só no canal B2B (`canal="B2B"`, pedido de 2026-12-08: os limites de
    composição são do B2B; outros canais virão pelo código-mãe e aceitam mais
    pessoas): 1 hóspede → em cada nível, SGL (menos nos HOTEIS_SEM_SINGLE) →
    CASAL ou TWIN, o que tiver mais quartos disponíveis → CASAL+1, TRIPLO,
    CASAL+2; 4 hóspedes → CASAL+2; exceções por hotel (Canela, Smart Santa
    Maria). SLIM nunca, em nenhum canal.
    """
    b2b = (canal or "").strip().upper() == "B2B"
    # Categoria esgotada pode vir na lista com "0 Disponível": não serve.
    # `indisponiveis`: blocos cuja janela de apartamentos já veio vazia.
    sem_vaga = {i for i, d in enumerate(descricoes) if re.search(r"(?i)(?<!\d)0\s+dispon", d)} | set(indisponiveis)
    cabecalhos = [cabecalho_categoria(d) for d in descricoes]
    pede_twin = bool(re.search(r"\bTWIN\b|SOLTEIRO", sem_acento(tipo_quarto).upper()))

    def do_nivel(cab: str, nivel_alvo: str) -> bool:
        if nivel_alvo == "SUPERIOR":
            return "SUPERIOR" in cab and not any(m in cab for m in NIVEIS_ACIMA if m != "SUPERIOR")
        if any(m in cab for m in NIVEIS_ACIMA):
            return False
        if nivel_alvo == "STANDARD":
            return e_standard(cab)
        return not e_standard(cab)

    if qtd_hospedes <= 2:
        ordem = [("TWIN", False)] if pede_twin else [("CASAL", False), ("CASAL +1", False)]
    elif qtd_hospedes == 3:
        ordem = [("CASAL +1", False), ("TRIPLO", False)]
    elif qtd_hospedes == 4 and b2b:   # arrumação CASAL+2 (arrumacoes_da_composicao, B2B)
        ordem = [("CASAL +2", False)]
    else:
        ordem = []

    # Hotel que só tem Standard: o nível vendido não existe lá (2026-12-08).
    aviso_hotel = None
    if b2b and nivel_obrigatorio and nivel_obrigatorio != "STANDARD" and _do_hotel(hotel, HOTEIS_SO_STANDARD):
        aviso_hotel = f"CONFERIR CATEGORIA - VOUCHER {nivel_obrigatorio}, O HOTEL SÓ TEM STANDARD"
        nivel_obrigatorio = "STANDARD"
    if nivel_obrigatorio in ORDEM_UPGRADE:
        niveis = ORDEM_UPGRADE[ORDEM_UPGRADE.index(nivel_obrigatorio):]
    elif nivel_obrigatorio:
        niveis = (nivel_obrigatorio,)
    else:
        niveis = ("STANDARD", "LUXO")
    codigos_flexiveis = {c.upper() for h, cods in CATEGORIAS_TODAS_COMPOSICOES.items()
                         if b2b and _do_hotel(hotel, (h,)) for c in cods}
    flexiveis = frozenset(i for i, d in enumerate(descricoes) if _codigo_bloco(d) in codigos_flexiveis)
    regra_single = b2b and qtd_hospedes <= 1 and bool(nivel_obrigatorio)
    aceita_sgl = not _do_hotel(hotel, HOTEIS_SEM_SINGLE)

    def motivo_de(nivel_alvo: str, i: int) -> str | None:
        upgrade = None
        if nivel_obrigatorio and nivel_alvo != nivel_obrigatorio:
            upgrade = (f"UPGRADE - SEM DISPONIBILIDADE EM {nivel_obrigatorio}, "
                       f"ALOCADO EM {nivel_alvo} ({cabecalhos[i]})")
        return "\n".join(m for m in (aviso_hotel, upgrade) if m) or None

    for nivel_alvo in niveis:
        elegiveis = [i for i, cab in enumerate(cabecalhos) if i not in sem_vaga and do_nivel(cab, nivel_alvo)]
        if regra_single:
            i, tipo = _escolha_single(elegiveis, cabecalhos, descricoes, aceita_sgl, flexiveis)
            if i is None:
                continue
            return i, f"{tipo} {ROTULO_NIVEL[nivel_alvo]}", False, motivo_de(nivel_alvo, i)
        for tipo, montar_casal in ordem:
            for i in elegiveis:
                if i in flexiveis or TIPOS[tipo].search(cabecalhos[i]):
                    pedido = "TWIN" if pede_twin else ("CASAL" if qtd_hospedes <= 2 else tipo)
                    return i, f"{pedido} {ROTULO_NIVEL[nivel_alvo]}", montar_casal, motivo_de(nivel_alvo, i)

    if nivel_obrigatorio:
        raise ErroTemporario(
            f"O voucher vendeu {nivel_obrigatorio} e a busca não devolveu quarto em "
            f"{' nem '.join(niveis)} para {qtd_hospedes} hóspede(s){' TWIN' if pede_twin else ''} "
            "nessas datas — reserva não criada, escolha a categoria manualmente."
        )
    nao_pne = [i for i, cab in enumerate(cabecalhos) if "PNE" not in cab and "SLIM" not in cab and i not in sem_vaga
               and (pede_twin or not TIPOS["TWIN"].search(cab))]
    if nao_pne:
        i = nao_pne[0]
        pedido = "TWIN" if pede_twin else "CASAL"
        motivo = (
            f"CONFERIR CATEGORIA - SEM STD/LUXO P/ {qtd_hospedes} HÓSPEDE(S)"
            f"{' TWIN' if pede_twin else ''}, USEI {cabecalhos[i]}"
        )
        return i, f"{pedido} {'STD' if e_standard(cabecalhos[i]) else 'LUXO'}", False, motivo
    raise ErroTemporario(
        f"A busca não devolveu categoria utilizável para {qtd_hospedes} hóspede(s) nessas datas "
        f"(só PNE{'' if pede_twin else '/TWIN — casal nunca vai em twin'}/indisponível) — "
        "reserva não criada, confira manualmente."
    )


# ------------------------------------------------------------- arrumação
def arrumacoes_da_composicao(qtd_hospedes: int, composicao: str = "") -> list[str]:
    """Arrumação do HITS (o <select> da categoria expandida) que corresponde
    à composição da reserva B2B, em ordem de preferência (só o canal B2B:
    outros canais, com mais pessoas, terão a regra deles). Pedido do usuário
    em 2026-12-03: a arrumação segue a composição do voucher (1 hóspede =
    SINGLE, como o "SGL" da observação), não a 1ª opção da lista.

    Opções vistas ao vivo no Xanxerê: SINGLE, CASAL, CASAL+1, CASAL+2, TWIN,
    TRIPLO SOLTEIRO (a grafia varia: "casal", "CASAL")."""
    twin = bool(re.search(r"\bTWIN\b|SOLTEIRO", sem_acento(composicao).upper()))
    if qtd_hospedes <= 1:
        return ["SINGLE"]
    if qtd_hospedes == 2:
        return ["TWIN"] if twin else ["CASAL"]
    if qtd_hospedes == 3:
        return ["TRIPLO SOLTEIRO"] if twin else ["CASAL+1", "TRIPLO SOLTEIRO"]
    if qtd_hospedes == 4:
        return ["CASAL+2"]
    return []


def arrumacoes_da_reserva(dados: dict) -> list[str]:
    """Arrumação pelas pessoas que ocupam cama (pedido de 2026-12-08): o bebê
    de até IDADE_SEM_CAMA anos completos não conta, igual à escolha da categoria
    (ocupantes_de_cama). Sem as idades das crianças, conta todo mundo."""
    try:
        total = int(dados.get("qtd_hospedes") or 0)
    except (TypeError, ValueError):
        total = 0
    return arrumacoes_da_composicao(ocupantes_de_cama(dados, total) if total else 0, dados.get("tipo_quarto") or "")


def escolher_opcao_arrumacao(opcoes: list[str], desejadas: list[str]) -> int:
    """Índice da 1ª opção de `opcoes` que bate com `desejadas` (na ordem de
    preferência; ignora maiúsculas, acentos e espaços). Sem nenhuma, levanta
    ErroTemporario — antes de confirmar a tarifa, nada foi gravado."""
    def chave(texto: str) -> str:
        return re.sub(r"\s+", "", sem_acento(texto).upper())

    chaves = [chave(o) for o in opcoes]
    for desejada in desejadas:
        if chave(desejada) in chaves:
            return chaves.index(chave(desejada))
    disponiveis = ", ".join(o.strip() for o in opcoes if o.strip()) or "nenhuma"
    raise ErroTemporario(
        f"Arrumação {' ou '.join(desejadas) or '(sem regra)'} não existe nesta categoria "
        f"(opções: {disponiveis}) — reserva não criada, escolha a arrumação manualmente."
    )


def arrumacao_confere(atual: str, desejadas: list[str]) -> bool:
    """A arrumação gravada é uma das aceitas pela composição do voucher?"""
    def chave(texto: str) -> str:
        return re.sub(r"\s+", "", sem_acento(texto or "").upper())

    return bool(atual and atual.strip()) and chave(atual) in {chave(d) for d in desejadas}


# --------------------------------------------------- conferência final

def _data_curta(data: str) -> str:
    """'08/12/2026' ou '08/12/26 14:00' -> '08/12/26'."""
    achado = re.search(r"(\d{2})/(\d{2})/(\d{2,4})", data or "")
    if not achado:
        return (data or "").strip()
    dia, mes, ano = achado.groups()
    return f"{dia}/{mes}/{ano[-2:]}"


def escolher_linha_ativa(linhas: list[dict[str, str]]) -> dict[str, str]:
    """Linha da reserva a conferir quando a lista do HITS traz o mesmo
    voucher em mais de uma linha. Achado em 2026-12-07 (765423): depois de
    uma troca de apartamento (0308 → 0322) a lista mostra o apto antigo como
    "Cancelada" e o novo como "Confirmada"; ler a primeira dava falsa
    divergência de status. Vale a primeira linha não cancelada; se todas
    estiverem canceladas, a reserva está cancelada mesmo."""
    if not linhas:
        raise ValueError("Nenhuma linha da reserva na lista.")
    ativas = [l for l in linhas if (l.get("Status") or "").strip().casefold() != "cancelada"]
    return (ativas or linhas)[0]


STATUS_REALIZADA = "Realizada"
CHECKIN_EFETUADO = "Check-in efetuado (Realizada)"


def conferir_linha_lista(linha: dict[str, str], dados: dict,
                         categoria_codigo: str = "") -> dict[str, tuple[str, str, str]]:
    """Compara a linha da reserva na lista do HITS (cabeçalho -> texto da
    célula) com os dados do voucher. Devolve campo -> (esperado, gravado,
    "correto"|"divergente"). Coluna ausente conta como divergente: a
    conferência não pode dar por certo o que não leu."""
    def item(esperado: str, coluna: str, normalizar, igual=None):
        bruto = linha.get(coluna)
        if bruto is None:
            return (esperado, "(coluna não lida)", "divergente")
        obtido = normalizar(bruto)
        ok = igual(esperado, obtido) if igual else normalizar(esperado) == obtido
        return (esperado, obtido, "correto" if ok else "divergente")

    def valor_igual(esperado: str, obtido: str) -> bool:
        try:
            return abs(valor_texto_para_float(esperado) - valor_texto_para_float(obtido)) < 0.01
        except ValueError:
            return False

    def hospedes(texto: str) -> str:
        return str(sum(int(n) for n in re.findall(r"\d+", texto or ""))) if re.search(r"\d", texto or "") else ""

    status = item("Confirmada", "Status", lambda t: (t or "").strip())
    if status[1].casefold() == STATUS_REALIZADA.casefold():
        # Pedido de 2026-12-08: "Realizada" = o check-in já foi processado no
        # hotel. Não é divergência: só registra o check-in efetuado.
        status = (status[0], CHECKIN_EFETUADO, "correto")
    resultado = {
        "check_in": item(dados.get("data_entrada", ""), "Check-in", _data_curta),
        "check_out": item(dados.get("data_saida", ""), "Check-out", _data_curta),
        "status": status,
        "hospedes": item(str(dados.get("qtd_hospedes", "")), "Adt./Cr.", hospedes,
                         lambda e, o: (e or "").strip() == o),
        "valor": item(dados.get("valor", ""), "Valor", lambda t: re.sub(r"[^\d.,]", "", t or ""), valor_igual),
    }
    if categoria_codigo:
        resultado["categoria"] = item(categoria_codigo, "Categoria de apartamento",
                                      lambda t: (t or "").strip().upper())
    return resultado


# ------------------------------------------- segmento e canal de origem
# Pedido de 2026-12-08: toda reserva lida da pasta B2B tem Canal de origem
# "B2B" e Segmento "Agência de Viagens"; "Operadoras" só quando o nome da
# empresa (o que o HITS puxou pelo CNPJ) traz a palavra OPERADORA.
SEGMENTO_AGENCIA = "Agência de Viagens"
SEGMENTO_OPERADORA = "Operadoras"
CANAL_ORIGEM_B2B = "B2B"


def nome_empresa_hits(valor_campo: str) -> str:
    """Nome da empresa no campo Empresa da reserva, que o HITS mostra como
    'ORINTER VIAGENS E TURISMO S/A - CNPJ: 82170291000120'."""
    return re.split(r"\s+-\s+CNPJ\b", valor_campo or "", maxsplit=1, flags=re.IGNORECASE)[0].strip()


def segmento_esperado(nome_empresa: str) -> str:
    """Operadoras se o nome da empresa traz OPERADORA (ou OPERADORAS),
    sem diferenciar acento e maiúsculas; senão Agência de Viagens."""
    if re.search(r"\bOPERADORA", sem_acento(nome_empresa or "").upper()):
        return SEGMENTO_OPERADORA
    return SEGMENTO_AGENCIA


def _chave_rm(texto: str) -> str:
    """'Agência de Viagens (Segmentação de Mercado)' -> 'AGENCIADEVIAGENS':
    sem o grupo entre parênteses no fim, acento, espaço e maiúsculas."""
    sem_grupo = re.sub(r"\s*\([^()]*\)\s*$", "", texto or "")
    return re.sub(r"\s+", "", sem_acento(sem_grupo).upper())


def opcao_rm_confere(texto: str, desejado: str) -> bool:
    """O valor de Segmento/Canal de origem lido no HITS é o desejado?"""
    return bool(_chave_rm(texto)) and _chave_rm(texto) == _chave_rm(desejado)


def escolher_opcao_rm(opcoes: list[str], desejado: str) -> int | None:
    """Índice da opção de Segmento/Canal de origem igual a `desejado`."""
    for indice, opcao in enumerate(opcoes):
        if opcao_rm_confere(opcao, desejado):
            return indice
    return None


# --------------------------------------------------------- cancelamento
def conferir_antes_de_cancelar(linha: dict[str, str], check_in: str) -> list[str]:
    """Motivos para NÃO cancelar a linha da lista do HITS achada pelo
    localizador do e-mail de cancelamento (lista vazia = pode cancelar).
    Coluna que não foi lida impede: cancelar não tem volta."""
    problemas = []
    lido = linha.get("Check-in")
    if lido is None:
        problemas.append("a coluna Check-in não foi lida")
    elif _data_curta(lido) != _data_curta(check_in):
        problemas.append(f"check-in no HITS {_data_curta(lido)} difere do e-mail ({_data_curta(check_in)})")
    status = (linha.get("Status") or "").strip()
    if not status:
        problemas.append("a coluna Status não foi lida")
    elif status.casefold() != "confirmada":
        problemas.append(f"a reserva está '{status}' no HITS (o robô só cancela reserva Confirmada)")
    return problemas


def escolher_motivo_cancelamento(opcoes: list[str], motivo: str) -> int | None:
    """Índice da opção do "Motivo do cancelamento" com o texto pedido,
    sem diferenciar acento e maiúsculas; None se não houver."""
    alvo = normalizar_espacos(sem_acento(motivo)).casefold()
    for indice, opcao in enumerate(opcoes):
        if normalizar_espacos(sem_acento(opcao)).casefold() == alvo:
            return indice
    return None


# ------------------------------------------------------------- ocupação

IDADE_SEM_CAMA = 5   # criança até 5 anos completos não conta como cama (2026-11-26; "até 5 completos" em 2026-12-08)


def criancas_da_reserva(dados: dict, total: int) -> tuple[int, list[int]]:
    """(nº de crianças, idades lidas). `idades_criancas` vem como lista ou
    texto "5, 8"; sempre sobra ao menos 1 adulto no total."""
    bruto = dados.get("idades_criancas") or []
    if isinstance(bruto, str):
        bruto = re.findall(r"\d+", bruto)
    idades = [int(i) for i in bruto]
    criancas = min(max(len(idades), int(dados.get("criancas") or 0)), max(total - 1, 0))
    return criancas, idades[:criancas]


def ocupantes_de_cama(dados: dict, total: int) -> int:
    """Criança de até 5 anos completos entra no HITS com a idade mas não conta como cama
    (2 adultos + bebê = CASAL). Criança sem idade conta (na dúvida, cama)."""
    _, idades = criancas_da_reserva(dados, total)
    return total - sum(1 for i in idades if i <= IDADE_SEM_CAMA)


def calcular_noites(data_entrada: str, data_saida: str, formato: str = "%d/%m/%Y") -> int:
    noites = (datetime.strptime(data_saida, formato) - datetime.strptime(data_entrada, formato)).days
    if noites <= 0:
        raise ErroValidacao(
            f"Datas inválidas: check-out ({data_saida}) não é depois do check-in ({data_entrada})."
        )
    return noites


# ---------------------------------------------------------------- valores


def valor_texto_para_float(valor: str) -> float:
    """'1.850,00' -> 1850.0"""
    return float(valor.replace(".", "").replace(",", "."))


def formatar_valor_brl(valor: float) -> str:
    """1850.5 -> '1.850,50'"""
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def distribuir_centavos_por_noite(valor_total: float, noites: int) -> list[int]:
    """Centavos por diária; o resto do arredondamento fica nas primeiras,
    para a soma bater exatamente com o total."""
    total_centavos = round(valor_total * 100)
    base, resto = divmod(total_centavos, noites)
    return [base + 1 if i < resto else base for i in range(noites)]


# ------------------------------------------------------------- observação


def acrescentar_linha(texto_atual: str | None, linha: str) -> str | None:
    """Observação com `linha` no fim (após linha em branco), ou None se já está lá."""
    atual = (texto_atual or "").rstrip()
    if normalizar_espacos(linha) in normalizar_espacos(atual):
        return None
    return f"{atual}\n\n{linha}" if atual else linha


def remover_linha(texto_atual: str | None, linha: str) -> str | None:
    """Observação sem as linhas iguais a `linha`, ou None se não está lá.
    Compara a linha inteira: anotação manual parecida nunca é apagada."""
    alvo = normalizar_espacos(linha)
    linhas = (texto_atual or "").split("\n")
    restantes = [item for item in linhas if normalizar_espacos(item) != alvo]
    if len(restantes) == len(linhas):
        return None
    return "\n".join(restantes).rstrip()


# Linhas que o modelo B2B põe DEPOIS da marca "B2B (localizador)".
_FIM_BLOCO_B2B = re.compile(r"^(PAGTO\b|NF CONFORME VOUCHER$|ESTACIONAMENTO COM CUSTO$)")


def observacao_corrigida(texto_atual: str | None, esperado: str, marca: str) -> str | None:
    """Observação com o bloco do robô trocado por `esperado` (pedido de
    2026-12-09: a conferência corrige a observação errada).

    O robô cria o cartão, então o bloco dele começa no início do texto e vai
    até a última linha do modelo depois da `marca` ("B2B (25609884)"). O que
    vem depois (avisos, anotações da equipe como "Cartão inválido") é mantido.
    None se a `marca` não está no texto: o cartão não é do robô.

    Achado ao vivo em 2026-12-10 (25627594): no modelo antigo o bloco vinha
    numa linha só ("SGL LUXO R$ 229,00 - B2B (25627594) - PAGTO ... CUSTO.");
    a marca no meio da linha também vale, e a linha inteira é o bloco."""
    linhas = (texto_atual or "").rstrip().split("\n")
    alvo = normalizar_espacos(marca).casefold()
    indice = next((i for i, linha in enumerate(linhas) if normalizar_espacos(linha).casefold() == alvo), None)
    if indice is None:
        indice = next((i for i, linha in enumerate(linhas) if alvo in normalizar_espacos(linha).casefold()), None)
    if indice is None:
        return None
    fim = indice
    while fim + 1 < len(linhas) and _FIM_BLOCO_B2B.match(normalizar_espacos(linhas[fim + 1]).upper()):
        fim += 1
    do_esperado = {normalizar_espacos(linha) for linha in esperado.split("\n") if linha.strip()}
    resto = [linha for linha in linhas[fim + 1:] if normalizar_espacos(linha) not in do_esperado]
    return "\n".join([esperado.rstrip(), *resto]).rstrip()


def montar_texto_observacao_coobrastur(
    numero_reserva: str,
    categoria_usada: str,
    valor_diaria: str,
    motivo_fallback: str | None = None,
    montar_casal: bool = False,
) -> str:
    """Observação no padrão da equipe para Coobrastur (vista em 19 hotéis em
    2026-11-23). Sem valor, entra "VALOR A DEFINIR - CONFERIR VOUCHER"."""
    primeira = f"{categoria_usada} R${valor_diaria}" if valor_diaria else categoria_usada
    linhas = [
        primeira,
        f"COOBRASTUR {numero_reserva}",
        "PGTO DE DIÁRIAS VIA DEPÓSITO BANCÁRIO",
        "TRF CONFIDENCIAL",
        "ESTACIONAMENTO COM CUSTO",
    ]
    if not valor_diaria:
        linhas.insert(1, "VALOR A DEFINIR - CONFERIR VOUCHER")
    if motivo_fallback:
        linhas.append(motivo_fallback)
    if montar_casal:
        linhas.append("MONTAR CASAL")
    linhas += ["", "PILOTO"]
    return "\n".join(linhas)


def observacao_com_avisos(texto_base: str, avisos: str | None) -> str:
    """Acrescenta avisos de conferência (CONFERIR CATEGORIA/IDADE...) ao fim
    de uma observação já montada, sem repetir linha que já esteja lá."""
    texto = texto_base.rstrip()
    for aviso in (avisos or "").split("\n"):
        if aviso.strip() and normalizar_espacos(aviso) not in normalizar_espacos(texto):
            texto = f"{texto}\n{aviso.strip()}"
    return texto


def texto_observacao(
    reserva,
    *,
    categoria_usada: str,
    valor_diaria: str,
    avisos: str | None = None,
    montar_casal: bool = False,
) -> str:
    """Observação Recepção a gravar na reserva.

    B2B: usa `observacao_hits` montada pelo extrator do voucher (modelo B2B:
    ocupação + categoria + diária, "B2B (confirmação)", pagamento, NF) e só
    acrescenta os avisos de conferência. Sem ela, modelo Coobrastur.
    """
    base_b2b = str(reserva.dados.get("observacao_hits") or "").strip()
    if base_b2b:
        extras = "\n".join(a for a in (avisos, "MONTAR CASAL" if montar_casal else None) if a)
        return observacao_com_avisos(base_b2b, extras or None)
    return montar_texto_observacao_coobrastur(
        numero_reserva=reserva.localizador_canal(),
        categoria_usada=categoria_usada,
        valor_diaria=valor_diaria,
        motivo_fallback=avisos,
        montar_casal=montar_casal,
    )


# ------------------------------------------------------- leitura de cards


def parsear_card_apartamento(texto: str) -> dict[str, str]:
    """Campos do card de apartamento de uma reserva existente, por regex
    (o card mistura ícones de fonte com texto, sem sub-seletor por campo).

    Exemplo real (2026-08-01, voucher 680346): "hotel CALX ,Apartamento 0201
    BRL 585,00 date_range In 20/01/27 14:00 qua | Out 23/01/27 12:00 sáb ...
    2 Ad. / 0 Cr. ... Confirmada ..." — datas com ano de 2 dígitos.
    """
    limpo = re.sub("[​﻿ ]", " ", texto)
    limpo = re.sub(r"\s+", " ", limpo).strip()
    campos: dict[str, str] = {}

    if m := re.search(r"\b([A-Z]{2,8})\s*,\s*Apartamento", limpo):
        campos["categoria"] = m.group(1)
    if m := re.search(r"Apartamento\s*(\d+)", limpo):
        campos["numero_apartamento"] = m.group(1)
    if m := re.search(r"\bIn\s+(\d{2}/\d{2}/\d{2})\s+(\d{2}:\d{2})", limpo):
        campos["check_in"], campos["check_in_hora"] = m.group(1), m.group(2)
    if m := re.search(r"\bOut\s+(\d{2}/\d{2}/\d{2})\s+(\d{2}:\d{2})", limpo):
        campos["check_out"], campos["check_out_hora"] = m.group(1), m.group(2)
    if m := re.search(r"(\d+)\s*Ad\.\s*/\s*(\d+)\s*Cr\.", limpo):
        campos["adultos"], campos["criancas"] = m.group(1), m.group(2)
    if m := re.search(r"BRL\s*([\d.,]+)", limpo):
        campos["valor"] = m.group(1)
    # "Check-in realizado" aparece no lugar de "Confirmada" no dia do
    # check-in (2026-08-24). Outros estados podem precisar ser incluídos.
    if m := re.search(
        r"\b(Confirmada|Cancelada|Pendente|No[- ]?[Ss]how|Check-?in realizado|Check-?out realizado)\b",
        limpo, re.IGNORECASE,
    ):
        campos["status"] = m.group(1)
    return campos
