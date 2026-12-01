"""Automação do sistema real de reservas — HITS PMS (Tri Hotéis/Coobrastur) —
via Playwright (API síncrona).

Todos os seletores vêm de config/selectors.yaml — nada de seletor no código.
A sessão do navegador é salva em config/storage_state.json e reaproveitada,
o que evita logins repetidos e contorna 2FA (veja login_manual.py).

O fluxo real do HITS PMS é separado em duas etapas públicas, de propósito:
criar_reserva() pesquisa se o Localizador do Canal já existe (evita
duplicidade), cadastra a reserva e gera o voucher; corrigir_reserva()
localiza esse voucher depois e aplica o valor de diária (nasce zerado na
criação) + a observação padrão + Gestor de Canal. Se a correção falhar, o
voucher já existe e não precisa ser recriado.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
import unicodedata
from datetime import datetime
from pathlib import Path

from nucleo.config import settings
from automacao_insercao.parser.reserva import Reserva
from nucleo.utils.erros import ErroDuplicado, ErroSistema, ErroTemporario, ErroValidacao
from nucleo.utils import popups
from nucleo.utils.logger import obter_logger

log = obter_logger(__name__)


def _sem_acento(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c))


def _normalizar_nome_hotel(nome: str) -> str:
    # Mesma normalização de automacao_conferencia/executar.py::_normalizar —
    # a grafia do hotel no e-mail (livre) pode divergir da grafia exata do
    # HITS (nucleo/config/hoteis_rede.yaml) em acento/espaçamento.
    texto = re.sub(r"\s+", " ", nome or "").strip().casefold()
    texto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in texto if not unicodedata.combining(c))


def _normalizar_nome_empresa(nome: str) -> str:
    """Normaliza nomes para comparar a empresa lida com o autocomplete do HITS."""
    texto = _normalizar_nome_hotel(nome)
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def _pontuacao_empresa(consulta: str, sugestao: str) -> float:
    """Compara nomes mesmo quando a sugestão inclui CNPJ, e-mail ou endereço."""
    a = _normalizar_nome_empresa(consulta)
    b = _normalizar_nome_empresa(sugestao)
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


# Regra de categoria da Coobrastur (pedido de 2026-11-23: "as coobrastur devem
# sempre estar em categoria standard"). No HITS, 12 dos 23 hotéis não têm
# Standard — a categoria básica deles é a Luxo, e é nela que a equipe lança a
# Coobrastur (ex.: Antônio Prado "CASAL LUXO R$210,00"). Então o NÍVEL é:
# Standard quando o hotel tem Standard; senão a Luxo básica. Nunca Superior,
# Suíte, Master, Flat, Slim nem PNE.
_NIVEIS_ACIMA = ("SUPERIOR", "SUITE", "MASTER", "FLAT", "SLIM", "EXECUTIVA", "TEMATICA", "PNE")
_TIPOS = {
    "CASAL": re.compile(r"\bCA(SAL)?\b(?!\s*\+\s*\d)"),
    "CASAL +1": re.compile(r"\bCA(SAL)?\s*\+\s*1\b|\bC\+1"),
    "TWIN": re.compile(r"\bTW(IN)?\b"),
    "TRIPLO": re.compile(r"\bTPL\b|\bTRIPL"),
}


def _cabecalho_categoria(descricao: str) -> str:
    """Código + nome da categoria (1ª e 2ª linha do bloco da busca), sem o
    resto do bloco (disponibilidade, "A partir de BRL..."), que só atrapalha."""
    linhas = [l.strip() for l in descricao.split("\n") if l.strip()]
    return _sem_acento(" ".join(linhas[:2])).upper()


def _e_standard(cabecalho: str) -> bool:
    return bool(re.search(r"\bSTANDARD\b|\bSTD\b", cabecalho))


def nivel_coobrastur(nomes_categorias: list[str]) -> str:
    """"STANDARD" se o hotel tem alguma categoria Standard; senão "LUXO"."""
    return "STANDARD" if any(_e_standard(_cabecalho_categoria(n)) for n in nomes_categorias) else "LUXO"


def _escolher_categoria(
    descricoes: list[str], qtd_hospedes: int, tipo_quarto: str = "", nivel: str | None = None,
) -> tuple[int, str, bool, str | None]:
    """Escolhe a categoria da reserva Coobrastur. Função pura (sem navegador).

    `descricoes`: blocos de categoria da busca de disponibilidade, na ordem
    da tela — essa busca é o nível do que de fato EXISTE pra aquelas datas.
    `tipo_quarto`: texto do voucher ("Double Twin (Quarto duplo de solteiro)"
    pede twin). `nivel` ("STANDARD"/"LUXO") é só um palpite vindo de fora e
    NÃO manda mais na escolha: o nível é decidido pelos próprios blocos da
    busca (pedido de 2026-11-23 — um cálculo à parte pelo mapa do dia vinha
    "LUXO" errado em hotel que tem Standard e fazia a reserva falhar).

    Preferência: Standard → Luxo básica, sempre pela composição do hóspede
    (casal / casal+1 / twin / triplo). Nunca Superior/Suíte/Master/Flat/Slim
    nem PNE enquanto houver outra opção.

    Devolve (índice, rótulo da observação, montar_casal, motivo_conferir):
    - rótulo no padrão da equipe com o nível usado ("CASAL STD", "TWIN STD",
      ou "CASAL LUXO" em hotel sem Standard — pedido de 2026-11-26);
    - montar_casal: sempre False desde 2026-11-26 (casal nunca vai em twin;
      antes caía no twin com "MONTAR CASAL" na observação);
    - motivo_conferir: None na escolha limpa; quando nada do padrão servia e
      foi preciso usar QUALQUER categoria disponível (pedido de 2026-11-23:
      "quando ele não acha a categoria, adicione em alguma que esteja
      disponível e deixe avisado"), vem o texto do aviso — a reserva é criada
      assim mesmo e o aviso vai na observação + alerta por e-mail.

    Só levanta ErroTemporario quando a busca não devolveu nenhuma categoria
    utilizável (só PNE) — aí não há o que escolher.
    """
    cabecalhos = [_cabecalho_categoria(d) for d in descricoes]
    pede_twin = bool(re.search(r"\bTWIN\b|SOLTEIRO", _sem_acento(tipo_quarto).upper()))

    def do_nivel(cab: str, nivel_alvo: str) -> bool:
        if any(m in cab for m in _NIVEIS_ACIMA):     # Superior/Suíte/.../PNE: nunca
            return False
        if nivel_alvo == "STANDARD":
            return _e_standard(cab)
        return not _e_standard(cab)                  # LUXO: a básica do hotel (com ou sem a palavra LUXO)

    if qtd_hospedes <= 2:
        # Casal NUNCA vai pra twin (pedido de 2026-11-26) — antes caía no twin
        # com "MONTAR CASAL" na observação.
        ordem = [("TWIN", False)] if pede_twin else [("CASAL", False), ("CASAL +1", False)]
    elif qtd_hospedes == 3:
        ordem = [("CASAL +1", False), ("TRIPLO", False)]
    else:
        ordem = []                                   # composição sem regra → cai no fallback avisado

    # Standard primeiro; depois a Luxo básica do hotel. Decidido pelos blocos
    # da busca, não por um nível passado de fora.
    for nivel_alvo in ("STANDARD", "LUXO"):
        elegiveis = [i for i, cab in enumerate(cabecalhos) if do_nivel(cab, nivel_alvo)]
        for tipo, montar_casal in ordem:
            for i in elegiveis:
                if _TIPOS[tipo].search(cabecalhos[i]):
                    # O rótulo descreve o que o hóspede tem, não o quarto usado: casal
                    # num CA+1 (Canela) a equipe escreve "CASAL STD". O nível é o da
                    # categoria usada — a menor do hotel (pedido de 2026-11-26: no
                    # Vittoria, que só tem Luxo, vai "CASAL LUXO"; antes era sempre STD).
                    pedido = "TWIN" if pede_twin else ("CASAL" if qtd_hospedes <= 2 else tipo)
                    return i, f"{pedido} {'STD' if nivel_alvo == 'STANDARD' else 'LUXO'}", montar_casal, None

    # Fallback avisado: nada do padrão servia (categoria esgotada pra essas
    # datas, ou composição fora da regra). Em vez de falhar e deixar um voucher
    # órfão, usa QUALQUER categoria disponível que não seja PNE e marca pra
    # conferência manual (pedido de 2026-11-23).
    nao_pne = [i for i, cab in enumerate(cabecalhos) if "PNE" not in cab
               and (pede_twin or not _TIPOS["TWIN"].search(cab))]   # casal nunca em twin
    if nao_pne:
        i = nao_pne[0]
        pedido = "TWIN" if pede_twin else "CASAL"
        motivo = (
            f"CONFERIR CATEGORIA - SEM STD/LUXO P/ {qtd_hospedes} HÓSPEDE(S)"
            f"{' TWIN' if pede_twin else ''}, USEI {cabecalhos[i]}"
        )
        return i, f"{pedido} {'STD' if _e_standard(cabecalhos[i]) else 'LUXO'}", False, motivo
    raise ErroTemporario(
        f"A busca não devolveu categoria utilizável para {qtd_hospedes} hóspede(s) nessas datas "
        f"(só PNE{'' if pede_twin else '/TWIN — casal nunca vai em twin'}/indisponível) — "
        "reserva não criada, confira manualmente."
    )


def _criancas_da_reserva(dados: dict, total: int) -> tuple[int, list[int]]:
    """(nº de crianças, idades lidas) da reserva. `idades_criancas` vem como
    lista ou texto "5, 8"; sempre sobra ao menos 1 adulto no total."""
    bruto = dados.get("idades_criancas") or []
    if isinstance(bruto, str):
        bruto = re.findall(r"\d+", bruto)
    idades = [int(i) for i in bruto]
    criancas = min(max(len(idades), int(dados.get("criancas") or 0)), max(total - 1, 0))
    return criancas, idades[:criancas]


IDADE_SEM_CAMA = 5   # criança abaixo disso não conta como cama (pedido de 2026-11-26)


def _ocupantes_de_cama(dados: dict, total: int) -> int:
    """Pessoas que ocupam cama, pra escolher a categoria: criança com menos de
    5 anos entra no HITS com a idade mas não conta como cama adicional
    (2 adultos + bebê = CASAL). Criança sem idade conta (na dúvida, cama)."""
    _, idades = _criancas_da_reserva(dados, total)
    return total - sum(1 for i in idades if i < IDADE_SEM_CAMA)


def _calcular_noites(data_entrada: str, data_saida: str) -> int:
    """Quantidade de noites a partir das datas já formatadas (FORMATO_DATA_SISTEMA)."""
    fmt = settings.FORMATO_DATA_SISTEMA
    entrada = datetime.strptime(data_entrada, fmt)
    saida = datetime.strptime(data_saida, fmt)
    noites = (saida - entrada).days
    if noites <= 0:
        raise ErroValidacao(
            f"Datas inválidas: check-out ({data_saida}) não é depois do check-in ({data_entrada})."
        )
    return noites


def _normalizar_espacos(texto: str | None) -> str:
    return re.sub(r"\s+", " ", texto or "").strip()


def _so_digitos_ou_texto(valor: str | None) -> str:
    """Compara contato sem a máscara que o HITS põe no telefone ("(54) 9..."):
    telefone vira só dígitos; e-mail fica minúsculo."""
    valor = str(valor or "").strip()
    return valor.lower() if "@" in valor else re.sub(r"\D", "", valor)


def acrescentar_linha(texto_atual: str | None, linha: str) -> str | None:
    """Texto da observação com `linha` no fim, depois de uma linha em
    branco — ou None se `linha` já está lá (não escreve duas vezes)."""
    atual = (texto_atual or "").rstrip()
    if _normalizar_espacos(linha) in _normalizar_espacos(atual):
        return None
    return f"{atual}\n\n{linha}" if atual else linha


def remover_linha(texto_atual: str | None, linha: str) -> str | None:
    """Texto da observação sem as linhas iguais a `linha` (e sem as linhas
    em branco que sobrarem no fim) — ou None se `linha` não está lá.
    Compara a linha inteira, sem diferença de espaços: uma anotação manual
    parecida, mas não igual, nunca é apagada."""
    alvo = _normalizar_espacos(linha)
    linhas = (texto_atual or "").split("\n")
    restantes = [l for l in linhas if _normalizar_espacos(l) != alvo]
    if len(restantes) == len(linhas):
        return None
    return "\n".join(restantes).rstrip()


def _parsear_card_apartamento(texto: str) -> dict[str, str]:
    """Extrai os campos do card de apartamento de uma reserva já existente
    (ver config/selectors.yaml -> detalhe_apartamento.card) via regex — o
    card mistura ícones de fonte (Material Icons, ex. "date_range") com o
    texto de verdade, sem sub-seletor por campo, então não dá pra ler campo
    a campo. Devolve só os campos que conseguiu achar (dict pode vir
    incompleto se o card tiver um formato inesperado).

    Texto real do card (achado ao vivo em 2026-08-01, voucher 680346):
    "hotel CALX ,Apartamento 0201 BRL 585,00 date_range In 20/01/27 14:00
    qua | Out 23/01/27 12:00 sáb ... 2 Ad. / 0 Cr. ... Confirmada ..."
    — datas vêm com ano de 2 dígitos (formato "shortYear" do Angular).
    """
    limpo = re.sub("[​﻿ ]", " ", texto)
    limpo = re.sub(r"\s+", " ", limpo).strip()

    campos: dict[str, str] = {}

    categoria = re.search(r"\b([A-Z]{2,8})\s*,\s*Apartamento", limpo)
    if categoria:
        campos["categoria"] = categoria.group(1)

    apartamento = re.search(r"Apartamento\s*(\d+)", limpo)
    if apartamento:
        campos["numero_apartamento"] = apartamento.group(1)

    checkin = re.search(r"\bIn\s+(\d{2}/\d{2}/\d{2})\s+(\d{2}:\d{2})", limpo)
    if checkin:
        campos["check_in"] = checkin.group(1)
        campos["check_in_hora"] = checkin.group(2)

    checkout = re.search(r"\bOut\s+(\d{2}/\d{2}/\d{2})\s+(\d{2}:\d{2})", limpo)
    if checkout:
        campos["check_out"] = checkout.group(1)
        campos["check_out_hora"] = checkout.group(2)

    ocupacao = re.search(r"(\d+)\s*Ad\.\s*/\s*(\d+)\s*Cr\.", limpo)
    if ocupacao:
        campos["adultos"] = ocupacao.group(1)
        campos["criancas"] = ocupacao.group(2)

    valor = re.search(r"BRL\s*([\d.,]+)", limpo)
    if valor:
        campos["valor"] = valor.group(1)

    # Achado ao vivo em 2026-08-24, comparando conferência OMNIBEES x HITS:
    # reserva com check-in no dia mostra "Check-in realizado" no card em
    # vez de "Confirmada" — status operacional do HITS que não tinha
    # entrado nesse regex ainda, ficando sem "status" no resultado (campo
    # ausente vira divergência falsa, ver comparador.py::_campos_batem).
    # Não necessariamente exaustivo — outros estados operacionais podem
    # aparecer e precisar ser adicionados aqui se achados ao vivo.
    status = re.search(
        r"\b(Confirmada|Cancelada|Pendente|No[- ]?[Ss]how|Check-?in realizado|Check-?out realizado)\b",
        limpo, re.IGNORECASE,
    )
    if status:
        campos["status"] = status.group(1)

    return campos


def _valor_texto_para_float(valor: str) -> float:
    """Converte um valor em formato brasileiro ('1.850,00') para float."""
    return float(valor.replace(".", "").replace(",", "."))


def _formatar_valor_brl(valor: float) -> str:
    """Formata um float como valor brasileiro ('1850.5' -> '1.850,50')."""
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _distribuir_centavos_por_noite(valor_total: float, noites: int) -> list[int]:
    """Divide o valor total (em reais) em centavos inteiros por diária.

    O resto do arredondamento fica nas primeiras diárias, pra soma dos
    campos bater exatamente com o valor total em vez de perder centavos.
    """
    total_centavos = round(valor_total * 100)
    base, resto = divmod(total_centavos, noites)
    return [base + 1 if i < resto else base for i in range(noites)]


def _montar_texto_observacao(
    numero_reserva: str,
    categoria_usada: str,
    valor_diaria: str,
    motivo_fallback: str | None = None,
    montar_casal: bool = False,
) -> str:
    """Observação no mesmo padrão que a equipe usa nas Coobrastur do HITS
    (vista em 19 hotéis em 2026-11-23), ex.:
        CASAL STD R$210,00
        COOBRASTUR 45020953
        PGTO DE DIÁRIAS VIA DEPÓSITO BANCÁRIO
        TRF CONFIDENCIAL
        ESTACIONAMENTO COM CUSTO

        PILOTO          <- no lugar das iniciais de quem lançou
    """
    # Sem valor (Coobrastur pelo e-mail): a 1ª linha fica só com a categoria e
    # entra "VALOR A DEFINIR - CONFERIR VOUCHER"; a equipe preenche depois.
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


# Únicos campos confirmados editáveis numa reserva já criada, sem precisar
# de uma sessão ao vivo pra descobrir seletor novo (mesmo passo que
# corrigir_reserva já faz). Datas/hóspede/categoria não têm fluxo de edição
# pós-criação confirmado na UI — alterar_reserva não mexe neles.
CAMPOS_EDITAVEIS_POS_CRIACAO = {"valor"}


class SistemaReservas:
    def __init__(
        self,
        usuario: str | None = None,
        senha: str | None = None,
        storage_state_path=None,
        multi_propriedade: bool = False,
    ) -> None:
        """Sem argumentos, comportamento idêntico ao de sempre: conta de
        inserção/conferência (settings.SISTEMA_USUARIO/SENHA), escopada a
        UM hotel só (achado ao vivo em 2026-08-05, ver
        automacao_ocupacao/web/sistema_ocupacao.py). `usuario`/`senha`/
        `storage_state_path` permitem logar com outra conta — usado por
        automacao_conferencia/executar.py com a conta de REDE
        (settings.REDE_SISTEMA_USUARIO/SENHA), que enxerga os 25 hotéis.
        `multi_propriedade=True` avisa que essa conta cai numa tela extra
        "Select brand" após o login (ver _garantir_login) e que é preciso
        trocar de unidade antes de cada busca (ver trocar_unidade) — sem
        isso, o caminho de login fica exatamente como sempre foi, sem
        nenhuma espera extra pra quem usa a conta de 1 hotel só."""
        self._usuario = usuario if usuario is not None else settings.SISTEMA_USUARIO
        self._senha = senha if senha is not None else settings.SISTEMA_SENHA
        self._storage_state_path = storage_state_path if storage_state_path is not None else settings.STORAGE_STATE_PATH
        self._multi_propriedade = multi_propriedade
        self._playwright = None
        self._browser = None
        self._contexto = None
        self._pagina = None
        self.ultimo_screenshot: str | None = None
        # True depois da primeira confirmação de login nesta sessão de
        # navegador — _garantir_login() pula a navegação de volta pro login
        # nas próximas reservas do mesmo ciclo (não precisa "sair e entrar
        # de novo" a cada reserva). Volta a False em qualquer falha
        # (capturar_tela), pra próxima tentativa reconferir o login do zero.
        self._sessao_confirmada: bool = False
        # True depois que buscar_reserva_por_localizador abre a aba
        # "reservas" pela primeira vez nesta sessão — chamadas seguintes não
        # reabrem a aba (evita fechar+reabrir a cada busca, que revelava o
        # dashboard por baixo e quebrava a navegação seguinte — achado ao
        # vivo em 2026-08-03). Só essa própria função usa/reseta esta flag.
        self._aba_reservas_aberta_para_busca: bool = False
        # Preenchidos por criar_reserva(), usados depois por corrigir_reserva():
        self.usou_fallback_luxo: bool = False
        self.motivo_fallback: str | None = None
        self.usou_fallback_twin: bool = False
        self.aviso_criancas: str | None = None
        self.categoria_usada: str | None = None
        self.valor_diaria: str | None = None
        # campo -> (valor_email, valor_sistema, "correto"|"divergente"|"nao_aplicavel")
        self._verificacao: dict[str, tuple[str, str, str]] = {}

    # ------------------------- ciclo de vida -------------------------
    def __enter__(self) -> "SistemaReservas":
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        estado = self._storage_state_path
        if settings.HEADLESS:
            self._browser = self._playwright.chromium.launch(headless=True)
            self._contexto = self._browser.new_context(
                storage_state=str(estado) if estado.exists() else None,
                viewport={"width": 1500, "height": 950},
            )
        else:
            # Com o navegador visível, abre maximizado (sem viewport lógico
            # fixo) — o layout do HITS PMS é responsivo e alguns elementos
            # de menu só renderizam certo com a janela em tamanho real.
            self._browser = self._playwright.chromium.launch(
                headless=False, args=["--start-maximized"]
            )
            self._contexto = self._browser.new_context(
                storage_state=str(estado) if estado.exists() else None,
                no_viewport=True,
            )
        self._contexto.set_default_timeout(settings.TIMEOUT_PADRAO_MS)
        # Widgets de fora do HITS (popups/hotspots) — ver nucleo/utils/popups.py.
        popups.preparar_contexto(self._contexto)
        self._pagina = self._contexto.new_page()
        return self

    def __exit__(self, *_exc) -> None:
        # _garantir_login só salva storage_state logo após o login — sem
        # atualizar de novo aqui, uma sessão fechada e reaberta em seguida
        # (ex.: um ciclo de criação e depois um ciclo de conferência,
        # cada um no seu próprio "with SistemaReservas()") carregaria a
        # sessão do jeito que ela estava só no momento do login, perdendo
        # cookies/estado renovados durante o uso (achado ao vivo em
        # 2026-08-03 na conferência OMNIBEES x HITS).
        try:
            if self._contexto and self._sessao_confirmada:
                self._contexto.storage_state(path=str(self._storage_state_path))
        except Exception:
            pass
        for recurso in (self._contexto, self._browser):
            try:
                if recurso:
                    recurso.close()
            except Exception:
                pass
        if self._playwright:
            self._playwright.stop()

    # ------------------------- fluxo de criação ------------------------
    def criar_reserva(self, reserva: Reserva) -> str:
        """Login -> nova reserva -> contato -> busca -> categoria -> apartamento
        -> diária -> voucher. Retorna o número do voucher gerado.

        Lança ErroTemporario (vale retry), ErroValidacao (não vale retry) ou
        ErroSistema (erro de negócio). Em qualquer falha, um screenshot é
        salvo e o caminho fica disponível em self.ultimo_screenshot.
        """
        from playwright.sync_api import Error as ErroPlaywright
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        self.ultimo_screenshot = None
        self.usou_fallback_luxo = False
        self.motivo_fallback = None
        self.usou_fallback_twin = False
        self.categoria_usada = None
        self.valor_diaria = None
        self.aviso_criancas = None
        # Depois que o HITS recebe a confirmação do apartamento, a reserva
        # pode existir mesmo que a navegação/voucher falhe. Não repetir a
        # criação automaticamente nesse estado incerto.
        self._confirmacao_criacao_disparada = False
        # Para B2B, localizador_canal() mapeia o numero de confirmacao do portal
        # para o campo Localizador do Canal do HITS.
        localizador = reserva.localizador_canal()
        if not localizador:
            raise ErroValidacao(
                "Insercao bloqueada: o voucher nao trouxe numero de confirmacao B2B nem Localizador do Canal. "
                "Sem identificador confiavel, nao e possivel confirmar no HITS que a reserva ainda nao existe."
            )
        # Campos sem contrapartida confirmada no sistema (a observação
        # salva é um texto padronizado, não o texto bruto do e-mail; a
        # categoria é decidida pela regra da Coobrastur, não comparável ao
        # texto livre de tipo_quarto) — marcados de saída, os demais campos
        # são preenchidos por _registrar_verificacao ao longo do fluxo.
        self._verificacao = {
            campo: (reserva.dados.get(campo, ""), "", "nao_aplicavel")
            for campo in ("tipo_quarto", "agencia", "forma_pagamento", "observacoes")
        }
        try:
            self._garantir_login()
            if self._multi_propriedade:
                self.trocar_unidade(self._hotel_hits(reserva.dados.get("hotel", "")))
            self._ir_para_lista_reservas()
            log.info(
                "Pré-checagem de duplicidade no HITS (hotel=%s, localizador_canal=%s).",
                reserva.dados.get("hotel", ""), localizador,
            )
            vouchers_existentes = self._pesquisar_localizador_canal(localizador)
            if vouchers_existentes:
                raise ErroDuplicado(
                    f"Localizador do canal '{localizador}' já existe no HITS "
                    f"(voucher(s): {', '.join(vouchers_existentes)}). "
                    "Esta reserva não foi criada, para evitar duplicidade."
                )
            log.info("Pré-checagem concluída: nenhum registro encontrado para o localizador do canal.")
            self._pagina.click(settings.SELETORES["navegacao"]["botao_nova_reserva"])
            self._preencher_contato(reserva)
            self._preencher_busca_apartamento(reserva)
            self._selecionar_categoria(reserva)
            self._selecionar_apartamento()
            self._fechar_modal_pagamento_se_aparecer()
            return self._extrair_voucher()
        except ErroTemporario as erro:
            self.capturar_tela(reserva)
            if self._confirmacao_criacao_disparada:
                raise ErroSistema(
                    "O HITS recebeu a confirmação da criação, mas o resultado não foi confirmado. "
                    "Consulte a lista pelo localizador/voucher antes de qualquer nova tentativa; "
                    "a criação não será repetida automaticamente."
                ) from erro
            raise
        except (ErroSistema, ErroValidacao, ErroDuplicado):
            self.capturar_tela(reserva)
            raise
        except TimeoutPlaywright as erro:
            self.capturar_tela(reserva)
            if self._confirmacao_criacao_disparada:
                raise ErroSistema(
                    "Tempo esgotado após confirmar a criação. O resultado é incerto; "
                    "consulte o HITS antes de tentar novamente."
                ) from erro
            raise ErroTemporario(f"Tempo esgotado aguardando o sistema: {erro}") from erro
        except ErroPlaywright as erro:
            self.capturar_tela(reserva)
            if self._confirmacao_criacao_disparada:
                raise ErroSistema(
                    "Falha do navegador após confirmar a criação. O resultado é incerto; "
                    "consulte o HITS antes de tentar novamente."
                ) from erro
            raise ErroTemporario(f"Falha do navegador: {erro}") from erro

    # ------------------------ fluxo de correção -------------------------
    def corrigir_reserva(
        self,
        voucher: str,
        reserva: Reserva,
        usou_fallback_luxo: bool = False,
        motivo: str | None = None,
        usou_fallback_twin: bool = False,
        com_valor: bool = True,
    ) -> None:
        """Localiza o voucher já criado e aplica o valor de diária + a
        Observação padrão + Gestor de Canal. Não recria a reserva — se
        falhar, o voucher continua válido e só a correção precisa ser
        repetida (reabrir e regravar o valor da diária não duplica nada).

        Se a página já estiver aberta na própria reserva (caso comum: chamado
        logo em seguida de criar_reserva, sem nada mais ter navegado entre os
        dois) pula o login novamente e a busca do voucher — sair e voltar a
        entrar no sistema só pra reabrir a mesma tela já aberta era lento e
        desnecessário. Se a página não estiver nessa URL (ex.: retry depois
        de uma falha real de navegação), cai no fluxo completo de sempre.
        """
        from playwright.sync_api import Error as ErroPlaywright
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        try:
            if not re.search(rf"reservations/{re.escape(voucher)}/edit", self._pagina.url):
                self._garantir_login()
                if self._multi_propriedade:
                    self.trocar_unidade(self._hotel_hits(reserva.dados.get("hotel", "")))
                self._buscar_voucher(voucher)
            self._fechar_modal_pagamento_se_aparecer()
            # com_valor=False (Coobrastur pelo e-mail, 2026-11-23): a reserva
            # fica com o valor zerado que nasce da criação; a equipe preenche
            # depois pelo voucher. A observação marca "VALOR A DEFINIR".
            if com_valor:
                self._corrigir_valor_diaria(reserva)
            else:
                self.valor_diaria = None
            self._remover_taxa_estacionamento_se_vinculada()
            self._adicionar_observacao(reserva, usou_fallback_luxo, motivo, usou_fallback_twin, com_valor=com_valor)
            self._editar_gestor_canal(reserva)
            self._anexar_pdf_b2b_se_disponivel(reserva)
            try:
                self._fechar_aba()
            except Exception:
                # Fechar a aba é só arrumação — a correção já foi salva.
                log.warning("Não consegui fechar a aba ao final da correção.")
        except (ErroTemporario, ErroSistema, ErroValidacao):
            self.capturar_tela(reserva)
            raise
        except TimeoutPlaywright as erro:
            self.capturar_tela(reserva)
            raise ErroTemporario(f"Tempo esgotado aguardando o sistema: {erro}") from erro
        except ErroPlaywright as erro:
            self.capturar_tela(reserva)
            raise ErroTemporario(f"Falha do navegador: {erro}") from erro

    def obter_verificacao(self) -> dict[str, tuple[str, str, str]]:
        """Resultado da conferência acumulada durante criar_reserva/
        corrigir_reserva: campo -> (valor_email, valor_sistema, status)."""
        return dict(self._verificacao)

    # ------------------------ fluxo de alteração -------------------------
    def alterar_reserva(
        self, voucher: str, reserva: Reserva, alterados: dict[str, tuple[str, str]]
    ) -> dict[str, str]:
        """Reaplica numa reserva já criada só os campos que sabemos editar
        depois da criação (hoje, só o valor da diária — mesmos passos de
        corrigir_reserva/_corrigir_valor_diaria). Datas, hóspede e categoria
        não têm um fluxo de edição pós-criação confirmado na UI do HITS
        PMS, então ficam marcados "manual" em vez de arriscar uma
        automação nunca testada sobre uma reserva real.

        Não regrava a Observação (usaria self.categoria_usada/
        usou_fallback_luxo, que podem estar obsoletos aqui — pertencem à
        última reserva CRIADA nesta mesma sessão, não necessariamente a
        que está sendo alterada agora).

        Retorna {campo: "aplicado"|"manual"} pra cada campo em `alterados`.
        """
        from playwright.sync_api import Error as ErroPlaywright
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        resultado = {campo: "manual" for campo in alterados}
        try:
            self._garantir_login()
            if self._multi_propriedade:
                self.trocar_unidade(self._hotel_hits(reserva.dados.get("hotel", "")))
            self._buscar_voucher(voucher)
            self._fechar_modal_pagamento_se_aparecer()
            if "valor" in alterados:
                self._corrigir_valor_diaria(reserva)
                resultado["valor"] = "aplicado"
            try:
                self._fechar_aba()
            except Exception:
                log.warning("Não consegui fechar a aba ao final da alteração.")
            return resultado
        except (ErroTemporario, ErroSistema, ErroValidacao):
            self.capturar_tela(reserva)
            raise
        except TimeoutPlaywright as erro:
            self.capturar_tela(reserva)
            raise ErroTemporario(f"Tempo esgotado aguardando o sistema: {erro}") from erro
        except ErroPlaywright as erro:
            self.capturar_tela(reserva)
            raise ErroTemporario(f"Falha do navegador: {erro}") from erro

    # ------------------------------ login -------------------------------
    def _garantir_login(self) -> None:
        if self._sessao_confirmada:
            # Já confirmamos o login nesta mesma sessão de navegador — não
            # precisa sair pra tela de login e voltar a cada reserva nova do
            # ciclo (achado ao vivo: isso deixava o processamento de um lote
            # bem mais lento sem necessidade nenhuma, já que o cookie de
            # sessão continua o mesmo entre uma reserva e outra).
            return
        cfg = settings.SELETORES["login"]
        self._pagina.goto(settings.SISTEMA_URL)
        if self._visivel(cfg["seletor_pos_login"], timeout=3000):
            self._sessao_confirmada = True
            self._dispensar_popup_userguiding()
            return  # a sessão salva ainda é válida
        self._submeter_login(cfg)
        if not self._pos_login_confirmado(cfg):
            # Achado ao vivo em 2026-09-10 (ver SistemaOcupacao.garantir_login):
            # o SSO do HITS às vezes volta pra uma segunda tela de login em
            # vez de completar a autenticação na primeira submissão, mesmo
            # com usuário/senha corretos — reenviar o formulário (sem
            # recarregar a página do zero) resolveu de forma confiável.
            log.warning("Login não confirmado na 1ª submissão, tentando reenviar o formulário...")
            self._submeter_login(cfg)
            if not self._pos_login_confirmado(cfg):
                raise ErroTemporario(
                    "Login não confirmado — verifique as credenciais ou a disponibilidade do site"
                )
        self._contexto.storage_state(path=str(self._storage_state_path))
        self._sessao_confirmada = True
        log.info("Login realizado e sessão salva.")
        self._dispensar_popup_userguiding()

    def _dispensar_popup_userguiding(self) -> None:
        """O HITS às vezes mostra, logo após o login, um popup de marketing
        de TERCEIROS (widget "UserGuiding", hoje um convite pro WhatsApp da
        appsistemas — nada a ver com reserva) — achado ao vivo em
        2026-10-01 (ver SistemaOcupacao.garantir_login: 3 coletas de
        ocupação seguidas falharam em TODO hotel, sempre no mesmo passo,
        porque o fundo escurecido desse popup
        (`themes-preview-reflect-backdrop`) intercepta QUALQUER clique
        seguinte na página inteira até ser fechado). O conteúdo mora dentro
        de um iframe próprio do widget. Clica em "Não exibir novamente"
        quando aparece, senão no X — melhor esforço, não levanta erro se o
        popup não aparecer (a maioria dos logins não mostra nada pra
        fechar)."""
        try:
            wrapper = self._pagina.locator('[class*="ug-frame-wrapper"]:visible').first
            if wrapper.count() == 0:
                return
            frame = wrapper.element_handle().content_frame()
            if frame is None:
                return
            alvo = frame.locator('[class*="ug-preview-guide-dismiss-text"]')
            if alvo.count() == 0:
                alvo = frame.locator('[class*="ug-preview-quit-button"]')
            if alvo.count() > 0:
                alvo.first.click(timeout=2000)
                self._pagina.wait_for_timeout(500)
        except Exception:
            pass

    def _submeter_login(self, cfg: dict) -> None:
        self._pagina.fill(cfg["seletor_usuario"], self._usuario)
        self._pagina.fill(cfg["seletor_senha"], self._senha)
        self._pagina.click(cfg["seletor_botao"])

    def _pos_login_confirmado(self, cfg: dict) -> bool:
        # Contas com acesso a mais de um hotel (ex.: REDE_SISTEMA_USUARIO)
        # caem numa tela "Select brand" (escolher propriedade) logo após o
        # login — mesmo achado ao vivo em 2026-08-05 já tratado em
        # SistemaOcupacao.garantir_login. A conta de 1 hotel só não passa
        # por isso, por isso esse bloco só roda com multi_propriedade=True
        # (não adiciona nenhuma espera ao caminho padrão da inserção).
        timeout_pos_login = settings.TIMEOUT_PADRAO_MS
        if self._multi_propriedade:
            if self._visivel(".card-property", timeout=20000):
                self._pagina.wait_for_timeout(800)
                self._pagina.locator(".card-property").first.click()
            timeout_pos_login = max(settings.TIMEOUT_PADRAO_MS, 30000)
        return self._visivel(cfg["seletor_pos_login"], timeout=timeout_pos_login)

    def _hotel_hits(self, hotel_bruto: str) -> str:
        """Resolve o nome de hotel extraído do e-mail (grafia livre, ver
        campos.yaml) pra grafia exata de nucleo/config/hoteis_rede.yaml,
        exigida por trocar_unidade — só chamada com multi_propriedade=True
        (conta com acesso a mais de um hotel). Ao contrário de
        automacao_conferencia/executar.py::_nome_hits (que só lê dados e
        tolera nome sem correspondência, logando aviso), aqui uma reserva
        cadastrada no hotel errado seria um dado real incorreto no sistema —
        sem correspondência, levanta ErroValidacao (não cria a reserva, fica
        pra revisão manual) em vez de adivinhar."""
        alvo = _normalizar_nome_hotel(hotel_bruto)
        for hotel in settings.HOTEIS_REDE:
            if _normalizar_nome_hotel(hotel.get("nome", "")) == alvo:
                return hotel["nome"]
        raise ErroValidacao(
            f"Hotel {hotel_bruto!r} (do e-mail) não corresponde a nenhuma unidade "
            "cadastrada em nucleo/config/hoteis_rede.yaml — reserva não criada."
        )

    def trocar_unidade(self, nome_hotel_hits: str) -> None:
        """Troca a propriedade/unidade selecionada no HITS pra
        `nome_hotel_hits` (grafia exata de nucleo/config/hoteis_rede.yaml)
        — só faz sentido com uma conta multi-propriedade (ver
        multi_propriedade em __init__). Mesma técnica já provada em
        SistemaOcupacao._clicar_cartao_propriedade/selecionar_unidade
        (achado ao vivo em 2026-08-08): o campo de busca do modal filtra
        por substring contra um cadastro com espaçamento inconsistente
        logo após "Tri Hotel", então busca só pela parte distintiva do
        nome; o clique em si compara o atributo `id` de cada cartão
        normalizando espaços, não depende do resultado da busca.
        Implementado direto aqui (não importado de sistema_ocupacao.py) —
        cada automação deste projeto mantém sua própria classe de sessão
        web autocontida, mesmo padrão já usado em todo o projeto."""
        import re

        nome_busca = re.sub(r"(?i)^tri hotel\s*&?\s*", "", nome_hotel_hits).strip() or nome_hotel_hits
        # _normalizar_nome_hotel (usada também por _hotel_hits) ignora acento
        # além de espaço/maiúscula — achado ao vivo em 2026-09-12: o cadastro
        # do hotel no HITS pode ganhar ou perder acento sem aviso, quebrando
        # uma comparação exata.
        alvo = _normalizar_nome_hotel(nome_hotel_hits)
        try:
            self._pagina.locator(".my-hotels:visible").click()
            self._pagina.wait_for_timeout(1000)
            self._pagina.fill("#modalMyBrandSearchFor", nome_busca)
            self._pagina.wait_for_timeout(1200)
            for _ in range(40):
                encontrado = False
                for cartao in self._pagina.locator(".card-property").all():
                    if not cartao.is_visible():
                        continue
                    id_attr = cartao.get_attribute("id") or ""
                    if _normalizar_nome_hotel(id_attr) == alvo:
                        cartao.click()
                        encontrado = True
                        break
                if encontrado:
                    break
                self._pagina.wait_for_timeout(250)
            else:
                raise ErroTemporario(f"Não achei o cartão do hotel {nome_hotel_hits!r} pra trocar de unidade.")
            self._pagina.wait_for_timeout(1000)
        except ErroTemporario:
            try:
                self._pagina.keyboard.press("Escape")
            except Exception:
                pass
            raise
        except Exception as erro:
            try:
                self._pagina.keyboard.press("Escape")
            except Exception:
                pass
            raise ErroTemporario(f"Falha ao trocar de unidade pra {nome_hotel_hits!r}: {erro}") from erro

    def _ir_para_lista_reservas(self) -> None:
        # Reabrir menu > Reserva > Reservas com uma aba "reservas" já aberta
        # (de uma tentativa anterior, com formulário em andamento) apenas
        # refoca essa aba em vez de abrir a listagem — fecha primeiro pra
        # garantir estado limpo (confirmado pelo usuário em 2026-07-25).
        self._fechar_aba_se_existir()
        cfg = settings.SELETORES["navegacao"]
        self._pagina.click(cfg["seletor_menu"])
        self._pagina.wait_for_timeout(2000)
        if not self._clicar_texto_visivel(cfg["texto_submenu_reserva"]):
            raise ErroTemporario(f"Não encontrei '{cfg['texto_submenu_reserva']}' visível no menu.")
        self._pagina.wait_for_timeout(2000)
        if not self._clicar_texto_visivel(cfg["texto_item_reservas"]):
            raise ErroTemporario(f"Não encontrei '{cfg['texto_item_reservas']}' visível no submenu.")
        self._pagina.wait_for_timeout(1500)

    def _localizador_canal_em_uso(self, localizador: str) -> bool:
        return bool(self._pesquisar_localizador_canal(localizador))

    def _pesquisar_localizador_canal(self, localizador: str) -> list[str]:
        # Pressupõe que já está na listagem de reservas (chamar
        # _ir_para_lista_reservas() de novo aqui duplicava a navegação —
        # com o menu já aberto pela primeira chamada, o segundo clique no
        # ícone de menu/"Reserva" se perdia, achado ao vivo em 2026-07-27).
        # Filtra por Status "todos" (mesmo passo inicial de _buscar_voucher)
        # e depois pelo filtro "Localizador do canal", escondido atrás do
        # link "Mais" (achado ao vivo em 2026-07-27). O contador
        # "N registro(s)" no rodapé da grade diz se já existe alguma
        # reserva com esse localizador; devolve os vouchers encontrados
        # (lista vazia se nenhum), lidos dos botões de editar da grade
        # (mesma técnica usada por buscar_reserva_por_localizador).
        cfg = settings.SELETORES["busca_voucher"]
        # Tenta o texto exato primeiro (caminho de sempre, comprovado
        # confiável — inclusive ao vivo, ver achado abaixo) e só cai pro
        # regex (prefixo "Status (") se não achar: depois da primeira busca
        # de localizador na mesma aba, o chip passa a mostrar todos os
        # status selecionados ("Status (Confirmada)" vira "Status
        # (Confirmada, Cancel...)") e o texto exato para de bater. O regex
        # sozinho, porém, achou-se ao vivo em 2026-08-03 que falha até no
        # caso do texto exato inalterado (razão não confirmada — possível
        # particularidade do get_by_text com regex nesse elemento real) —
        # por isso NÃO troca o exato pelo regex, só usa como fallback.
        if not self._clicar_texto_visivel(cfg["texto_filtro_status"]):
            padrao_filtro_status = re.compile(r"^" + re.escape(cfg["texto_filtro_status"].split(" (")[0]) + r" \(")
            if not self._clicar_texto_visivel(padrao_filtro_status):
                raise ErroTemporario(f"Não encontrei '{cfg['texto_filtro_status']}' visível.")
        self._pagina.wait_for_timeout(500)
        self._pagina.click(cfg["filtro_selecionar_todos"])
        self._pagina.wait_for_timeout(300)
        self._pagina.click(cfg["filtro_aplicar"])
        self._pagina.wait_for_timeout(1000)
        self._clicar_texto_visivel(cfg["texto_botao_remover_chip"])
        self._pagina.wait_for_timeout(500)

        cfg_loc = settings.SELETORES["busca_localizador_canal"]
        if not self._clicar_texto_visivel(cfg_loc["texto_filtro_mais"]):
            raise ErroTemporario(f"Não encontrei '{cfg_loc['texto_filtro_mais']}' visível.")
        self._pagina.wait_for_timeout(500)
        if not self._clicar_texto_visivel(cfg_loc["texto_filtro_localizador"]):
            raise ErroTemporario(f"Não encontrei '{cfg_loc['texto_filtro_localizador']}' visível.")
        self._pagina.wait_for_timeout(500)

        self._pagina.get_by_placeholder("Pesquisar por...").fill(localizador)
        self._pagina.wait_for_timeout(300)
        if not self._clicar_texto_visivel(cfg_loc["texto_confirmar_busca"], tentativas=5, intervalo_ms=200):
            self._pagina.keyboard.press("Enter")
        self._pagina.wait_for_timeout(1500)

        # Um único snapshot logo após a busca pode pegar o contador ainda
        # não atualizado (mostrando a contagem de ANTES do filtro aplicar —
        # ex.: o total geral de reservas do hotel, sempre > 0) — falso
        # positivo de duplicidade que bloqueia a reserva pra sempre, já que
        # ErroDuplicado nunca é reprocessado automaticamente (achado ao vivo
        # em 2026-08-01: TESTE-CAX-06 e TESTE-CAX-09 foram recusados como
        # duplicados, mas buscar de novo, com mais tempo, mostrava "0
        # registro(s)" — a reserva nunca existiu). Só confia no contador
        # depois de duas leituras seguidas baterem (texto realmente parou de
        # mudar), não num tempo fixo.
        texto_contador = self._contador_estavel()
        casamento = re.search(r"(\d+)\s*registro", texto_contador)
        if not casamento:
            raise ErroTemporario(
                f"Não foi possível interpretar o resultado da busca de duplicidade ({texto_contador!r}); "
                "criação bloqueada."
            )
        if int(casamento.group(1)) == 0:
            return []
        botoes = self._pagina.locator('[id^="btn_edit_"]')
        vouchers = []
        for i in range(botoes.count()):
            id_attr = botoes.nth(i).get_attribute("id") or ""
            m = re.match(r"btn_edit_(\d+)", id_attr)
            if m:
                vouchers.append(m.group(1))
        if not vouchers:
            raise ErroTemporario(
                "A busca do HITS indica registros para o localizador, mas não foi possível ler os vouchers. "
                "Criação bloqueada por resultado inconclusivo."
            )
        return vouchers

    def buscar_reserva_por_localizador(
        self, localizador: str, hotel: str | None = None,
    ) -> dict[str, str] | None:
        """Procura uma reserva já existente no HITS pelo Localizador do
        Canal (mesmo conceito usado pela pré-checagem de duplicidade) e
        devolve os campos legíveis pra comparação com outra fonte (ex.:
        OMNIBEES) — ou None se não encontrar nenhuma. Se houver mais de uma
        reserva com o mesmo localizador (não deveria acontecer, mas o
        sistema não impede de fato), usa a primeira encontrada na grade.

        `hotel` (grafia exata de hoteis_rede.yaml) só é usado quando esta
        sessão foi aberta com multi_propriedade=True — troca de unidade
        antes de buscar (ver trocar_unidade). Com a conta de 1 hotel só,
        `hotel` é ignorado (não tem unidade pra trocar).

        Lança ErroTemporario em qualquer falha de navegador/timeout — quem
        chama em loop (automacao_conferencia/executar.py) deve envolver isso com
        com_retry, do mesmo jeito que criar_reserva/corrigir_reserva.
        """
        from playwright.sync_api import Error as ErroPlaywright
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        # Importante: NÃO reseta _aba_reservas_aberta_para_busca aqui numa
        # falha. Uma falha típica (ex.: o clique no filtro "Status" não
        # pegou a tempo) não significa que a aba "reservas" fechou — resetar
        # a flag fazia a PRÓXIMA tentativa chamar _ir_para_lista_reservas()
        # de novo, que FECHA a aba (ainda perfeitamente aberta) e revela o
        # dashboard, entrando no estado quebrado permanente descrito acima.
        # Deixar a flag como está faz o retry tentar de novo NA MESMA aba,
        # que é sempre recuperável (achado ao vivo em 2026-08-03).
        try:
            return self._buscar_reserva_por_localizador_interno(localizador, hotel)
        except ErroTemporario:
            self.capturar_tela(invalidar_sessao=False)
            raise
        except TimeoutPlaywright as erro:
            self.capturar_tela(invalidar_sessao=False)
            raise ErroTemporario(f"Tempo esgotado aguardando o sistema: {erro}") from erro
        except ErroPlaywright as erro:
            self.capturar_tela(invalidar_sessao=False)
            raise ErroTemporario(f"Falha do navegador: {erro}") from erro

    def _buscar_reserva_por_localizador_interno(
        self, localizador: str, hotel: str | None = None,
    ) -> dict[str, str] | None:
        # Achado ao vivo em 2026-08-03, rodando a conferência real contra o
        # Smart Caxias: fechar a aba "reservas" entre buscas (com
        # _fechar_aba, seja aqui ou na próxima chamada) revela o DASHBOARD
        # analítico por baixo — e nessa tela o clique em "Reserva" não
        # expande o submenu "Reservas" a tempo (nem esperando 10s, nem
        # recarregando com goto()). A solução que funcionou de verdade:
        # NUNCA fechar a aba "reservas" entre buscas — abrir só uma vez por
        # sessão de navegador e, ao final de cada busca, fechar só a
        # VISUALIZAÇÃO da reserva (_fechar_visualizacao_reserva, ícone
        # flutuante "close" do card de resumo — diferente do "close" que
        # fecha a aba inteira), voltando pra grade dentro da MESMA aba.
        self._garantir_login()
        if not self._aba_reservas_aberta_para_busca:
            # Trocar de unidade PRECISA acontecer antes de abrir "Reservas"
            # — trocar de dentro da aba "reservas" não funciona direito
            # (achado ao vivo em 2026-08-17: o clique em ".my-hotels" volta
            # pro dashboard em vez de abrir o modal). Só roda com conta
            # multi-propriedade e hotel informado (ver buscar_reserva_por_localizador).
            if self._multi_propriedade and hotel:
                self.trocar_unidade(hotel)
            self._ir_para_lista_reservas()
            self._aba_reservas_aberta_para_busca = True
        vouchers = self._pesquisar_localizador_canal(localizador)
        if not vouchers:
            return None
        voucher = vouchers[0]
        self._pagina.click(
            settings.SELETORES["busca_voucher"]["botao_editar_template"].format(voucher=voucher)
        )
        self._pagina.wait_for_timeout(1500)

        cfg_contato = settings.SELETORES["contato"]
        # O nome do contato é o primeiro campo a popular quando a tela abre
        # — espera ele deixar de estar vazio antes de ler o resto, em vez
        # de confiar num tempo fixo (achado ao vivo em 2026-08-01: 1.5s às
        # vezes não é suficiente pro Angular preencher os campos vindos da
        # reserva já existente).
        nome = ""
        for _ in range(10):
            nome = self._pagina.input_value(cfg_contato["nome"])
            if nome.strip():
                break
            self._pagina.wait_for_timeout(500)
        resultado: dict[str, str] = {
            "voucher": voucher,
            "nome_hospede": nome,
            "email_hospede": self._pagina.input_value(cfg_contato["email"]),
            "celular_hospede": self._pagina.input_value(cfg_contato["celular"]),
        }

        # Reservas com mais de um quarto têm um card [id^="cardRoomType"]
        # por quarto — ler só ".first" (como era antes) pegava um quarto só
        # e comparava com o total da OMNIBEES (soma de todos os quartos),
        # gerando divergência de valor falsa em reservas multi-quarto
        # (achado ao vivo em 2026-08-04, ver plano de conferência OMNIBEES
        # x HITS: RES043341-7450, 2 quartos, comparação batia 692,88 contra
        # 1.305,76). Agora soma o valor de todos os cards encontrados; os
        # demais campos (check-in/out, status, categoria) vêm do primeiro
        # card, que são iguais em todos os quartos da mesma reserva.
        seletor_cards = settings.SELETORES["detalhe_apartamento"]["card"]
        # Salvaguarda contra o card ainda não ter o status renderizado no
        # momento da leitura (_parsear_card_apartamento só acha "status" se
        # o texto já tiver uma das palavras reconhecidas — sem isso, o
        # campo fica ausente e a conferência marca divergência falsa).
        # Mesmo padrão já usado acima pro nome do contato: espera por
        # CONDIÇÃO, não por um tempo fixo. Na prática, a causa real de um
        # caso investigado ao vivo em 2026-08-24 não foi timing — era
        # "Check-in realizado" faltando no regex de status (corrigido em
        # _parsear_card_apartamento) — mas o wait continua válido como
        # rede de segurança pra card genuinamente lento.
        for _ in range(10):
            cards_agora = self._pagina.locator(seletor_cards)
            if cards_agora.count() and "status" in _parsear_card_apartamento(cards_agora.first.inner_text()):
                break
            self._pagina.wait_for_timeout(500)

        cards = self._pagina.locator(seletor_cards)
        quartos: list[dict[str, str]] = []
        for indice in range(cards.count()):
            campos_quarto = _parsear_card_apartamento(cards.nth(indice).inner_text())
            if campos_quarto:
                quartos.append(campos_quarto)

        if quartos:
            resultado.update(quartos[0])
            resultado["quartos"] = quartos
            valores = [_valor_texto_para_float(q["valor"]) for q in quartos if q.get("valor")]
            if valores:
                resultado["valor"] = _formatar_valor_brl(sum(valores))

        # Fecha só a visualização da reserva (não a aba) — deixa a grade da
        # aba "reservas" pronta pra próxima busca sem nunca revelar o
        # dashboard (ver comentário no topo do método).
        try:
            self._fechar_visualizacao_reserva()
        except Exception as erro:
            log.warning("Não consegui fechar a visualização da reserva ao final da busca por localizador: %s", erro)
        return resultado

    def _fechar_visualizacao_reserva(self) -> None:
        # Ícone "close" flutuante do card de resumo da reserva (canto
        # superior direito, junto de info/print/olho/clipe) — diferente do
        # "close" que fecha a aba inteira (li.close-tabs a.material-icons),
        # que tem o MESMO texto de ligature do Material Icons. Distingue os
        # dois via DOM (closest('li.close-tabs')), não por posição na tela
        # (achado ao vivo em 2026-08-03, ver plano de conferência OMNIBEES
        # x HITS).
        candidatos = self._pagina.locator(".material-icons")
        for i in range(candidatos.count()):
            elemento = candidatos.nth(i)
            try:
                if (elemento.inner_text() or "").strip() != "close":
                    continue
                if not elemento.is_visible():
                    continue
                if elemento.evaluate("el => !!el.closest('li.close-tabs')"):
                    continue
                elemento.click()
                return
            except Exception:
                continue
        raise ErroTemporario("Não encontrei o ícone de fechar a visualização da reserva.")

    def _contador_estavel(self, tentativas: int = 6, intervalo_ms: int = 400) -> str:
        anterior = None
        for _ in range(tentativas):
            atual = self._pagina.get_by_text(re.compile(r"registro\(s\)")).first.inner_text()
            if anterior is not None and atual == anterior:
                return atual
            anterior = atual
            self._pagina.wait_for_timeout(intervalo_ms)
        raise ErroTemporario(
            "O contador da busca de duplicidade não estabilizou; não é possível confirmar ausência de reserva."
        )

    # -------------------------- etapas de criação ------------------------
    def _preencher_contato(self, reserva: Reserva) -> None:
        cfg = settings.SELETORES["contato"]
        self._pagina.fill(cfg["nome"], reserva.dados.get("nome_hospede", ""))
        # O sistema exige pelo menos um contato (e-mail, telefone ou celular)
        # pra confirmar a tarifa — sem isso a validação bloqueia o fluxo.
        email = (reserva.dados.get("email_hospede") or "").strip()
        if email:
            self._pagina.fill(cfg["email"], email)
        celular = (reserva.dados.get("celular_hospede") or "").strip()
        if celular:
            self._pagina.fill(cfg["celular"], celular)
        # Confere se o que foi digitado realmente ficou nos campos (pega
        # truncamento/reformatação silenciosos) antes de seguir pra Empresa.
        self._registrar_verificacao("nome_hospede", reserva.dados.get("nome_hospede", ""), self._pagina.input_value(cfg["nome"]))
        self._registrar_verificacao("email_hospede", email, self._pagina.input_value(cfg["email"]))
        self._registrar_verificacao("celular_hospede", celular, self._pagina.input_value(cfg["celular"]))
        # Empresa é opcional no conteúdo de alguns pedidos. Sem nome lido,
        # preserva a seleção padrão do HITS em vez de associar uma empresa fixa.
        empresa_lida = next(
            (
                str(reserva.dados.get(chave) or "").strip()
                for chave in (
                    "empresa",
                    "nome_empresa",
                    "empresa_nome",
                    "empresa_agencia",
                    "agencia_empresa",
                    "agencia",
                    "nome_agencia",
                )
                if str(reserva.dados.get(chave) or "").strip()
            ),
            "",
        )
        if not empresa_lida:
            return

        self._pagina.click(cfg["empresa_botao_limpar"])
        self._pagina.fill(cfg["empresa_input"], empresa_lida)
        self._pagina.wait_for_timeout(800)

        # O autocomplete do HITS renderiza li.auto-complete-item. Restringir
        # a busca a esses itens impede que um hotel homônimo no cabeçalho seja
        # confundido com a empresa. Ainda conferimos posição relativa ao campo
        # para cobrir listas ocultas ou instâncias duplicadas do componente.
        campo = self._pagina.locator(cfg["empresa_input"])
        caixa = campo.bounding_box()
        candidatos = self._pagina.locator(cfg["empresa_sugestao_item"])
        melhor = None
        melhor_pontuacao = -1.0
        melhor_rotulo = ""
        for i in range(candidatos.count()):
            item = candidatos.nth(i)
            try:
                if not item.is_visible():
                    continue
                box = item.bounding_box()
                if not box or not caixa:
                    continue
                if box["y"] < caixa["y"] + caixa["height"] - 1:
                    continue
                if box["x"] + box["width"] < caixa["x"] - 10:
                    continue
                if box["x"] > caixa["x"] + caixa["width"] + 200:
                    continue

                rotulo = item.locator(cfg["empresa_sugestao_rotulo"])
                texto = (rotulo.first.inner_text() if rotulo.count() else item.inner_text()).strip()
                pontuacao = _pontuacao_empresa(empresa_lida, texto)
                if pontuacao > melhor_pontuacao:
                    melhor = item
                    melhor_pontuacao = pontuacao
                    melhor_rotulo = texto
            except Exception:
                continue

        if melhor is None or melhor_pontuacao < 0.45:
            raise ErroTemporario(
                f"Não encontrei sugestão compatível de empresa abaixo do campo Empresa para '{empresa_lida}'."
            )
        melhor.click()
        valor_selecionado = self._pagina.input_value(cfg["empresa_input"])
        if _pontuacao_empresa(empresa_lida, valor_selecionado) < 0.45:
            raise ErroTemporario(
                f"O HITS não confirmou a empresa '{melhor_rotulo}' no campo Empresa."
            )
        log.info("Empresa associada pela sugestão do campo: %s", melhor_rotulo)

    def _preencher_busca_apartamento(self, reserva: Reserva) -> None:
        cfg = settings.SELETORES["busca_apartamento"]
        entrada = reserva.dados["data_entrada"]
        saida = reserva.dados["data_saida"]
        noites = _calcular_noites(entrada, saida)
        self._pagina.fill(cfg["checkin"], entrada)
        self._pagina.fill(cfg["noites"], str(noites))
        self._pagina.fill(cfg["qtd_quartos"], "1")
        # Crianças com a idade no HITS (pedido de 2026-11-26): qtd_hospedes é o
        # total de pessoas; as crianças saem dele e cada uma ganha o campo de
        # idade que o HITS abre ao mudar "Criança".
        total = int(reserva.dados["qtd_hospedes"])
        criancas, idades = _criancas_da_reserva(reserva.dados, total)
        self._pagina.fill(cfg["adultos"], str(total - criancas))
        self._pagina.fill(cfg["criancas"], str(criancas))
        if criancas:
            campo = self._pagina.locator(cfg["criancas"])
            campo.dispatch_event("change")
            campo.press("Tab")
            for n in range(1, criancas + 1):
                idade = self._pagina.locator(cfg["idade_crianca"].format(n=n))
                idade.wait_for(state="visible", timeout=10000)
                idade.fill(str(idades[n - 1]) if n <= len(idades) else "0")
            if len(idades) < criancas:
                self.aviso_criancas = "CONFERIR IDADE DA(S) CRIANÇA(S) - NÃO VEIO NO VOUCHER"
        self._registrar_verificacao("data_entrada", entrada, self._pagina.input_value(cfg["checkin"]))
        # checkout é recalculado automaticamente a partir de checkin+noites
        # (não é preenchido pelo código) — dá um instante pro binding do
        # sistema recalcular antes de ler, só pra conferência.
        self._pagina.wait_for_timeout(300)
        self._registrar_verificacao("data_saida", saida, self._pagina.input_value(cfg["checkout"]))
        no_form = int(self._pagina.input_value(cfg["adultos"]) or 0) + int(self._pagina.input_value(cfg["criancas"]) or 0)
        self._registrar_verificacao("qtd_hospedes", reserva.dados["qtd_hospedes"], str(no_form))
        self._pagina.click(cfg["botao_buscar"])

    def _selecionar_categoria(self, reserva: Reserva) -> None:
        cfg = settings.SELETORES["resultado_categoria"]
        blocos = self._pagina.locator(cfg["bloco"])
        try:
            # A busca demora um instante (chamada ao servidor) — espera o
            # primeiro bloco de categoria aparecer antes de contar.
            blocos.first.wait_for(state="visible", timeout=12000)
        except Exception:
            pass
        total = blocos.count()
        if total == 0:
            raise ErroTemporario("Nenhuma categoria de quarto retornada pela busca de disponibilidade.")

        descricoes = [blocos.nth(i).inner_text() for i in range(total)]
        # Pela composição de camas: criança < 5 anos não conta (2026-11-26).
        qtd_hospedes = _ocupantes_de_cama(reserva.dados, int(reserva.dados["qtd_hospedes"]))
        # Regra de 2026-11-23: sempre Standard (ou a Luxo básica de hotel sem
        # Standard) — ver _escolher_categoria. O nível é decidido pelos blocos
        # da própria busca; `categoria_nivel` é só um palpite (não manda mais).
        # motivo_conferir vem preenchido quando nada do padrão servia e foi
        # preciso usar qualquer categoria disponível (fica avisado).
        indice, rotulo, montar_casal, motivo_conferir = _escolher_categoria(
            descricoes, qtd_hospedes, reserva.dados.get("tipo_quarto", ""), reserva.dados.get("categoria_nivel"),
        )
        # O aviso de idade de criança que faltou vai junto (observação + e-mail).
        self.motivo_fallback = "\n".join(m for m in (motivo_conferir, self.aviso_criancas) if m) or None
        self.usou_fallback_luxo = bool(self.motivo_fallback)
        self.usou_fallback_twin = montar_casal
        # O bloco traz código + descrição + disponibilidade + "A partir de /
        # BRL X,00" tudo junto no inner_text (ex.: "CALX\nLUXO CA\n...\n2
        # Max.\n...\n12 Disponível\nA partir de\nBRL 20,00"). A 1ª linha é o
        # código (ex.: CALX) e a 2ª é a descrição (ex.: LUXO CA) — só ela vai
        # na Observação.
        linhas = [l.strip() for l in descricoes[indice].split("\n") if l.strip()]
        # Na Observação vai o rótulo no padrão da equipe ("CASAL STD"); o nome
        # da categoria no HITS fica em categoria_hits (registro/planilha).
        self.categoria_hits = linhas[1] if len(linhas) > 1 else linhas[0]
        self.categoria_usada = rotulo

        bloco = blocos.nth(indice)
        bloco.locator(cfg["preco_texto"]).first.click()
        self._pagina.wait_for_timeout(1000)
        # O <select> de Arrumação só aparece para a categoria EXPANDIDA (achado
        # ao vivo em 2026-11-23, Vittoria Bento: o HITS mudou — antes havia um
        # <select> por bloco e o código usava o N-ésimo; agora só o do bloco
        # clicado existe/fica visível). Pegamos o único select visível no
        # momento (no fake dos testes, o do bloco escolhido). force=True por
        # segurança (o real é um select nativo visível).
        select = self._pagina.locator("select:visible").last
        select.wait_for(state="visible", timeout=10000)
        select.select_option(index=1, force=True)
        botao_confirmar = self._pagina.locator(cfg["botao_confirmar_tarifa"]).first
        botao_confirmar.wait_for(state="visible", timeout=10000)
        botao_confirmar.click()

    def _selecionar_apartamento(self) -> None:
        cfg = settings.SELETORES["modal_apartamento"]
        self._pagina.locator(cfg["botao_selecionar_apto_qualquer"]).first.click()
        # A partir da tentativa do clique, o servidor pode ter gravado mesmo
        # que o navegador reporte timeout. Tratar como resultado incerto.
        self._confirmacao_criacao_disparada = True
        self._pagina.click(cfg["botao_confirmar"])
        # A "Atualização de diária" que aparece em seguida se autoconfirma
        # sozinha rápido demais pra dar tempo de preencher nada — a reserva
        # sempre nasce com BRL 0,00 por diária (achado ao vivo em
        # 2026-07-27, vouchers 675749 e 675763). O valor certo é aplicado
        # depois, em corrigir_reserva -> _corrigir_valor_diaria, reabrindo
        # pelo botão "Atualizar valor de diária" do card do apartamento
        # (só existe depois que a reserva já tem voucher).
        self._pagina.wait_for_url(re.compile(r"reservations/\d+/edit"), timeout=15000)

    def _extrair_voucher(self) -> str:
        casamento = re.search(r"reservations/(\d+)", self._pagina.url)
        if not casamento:
            raise ErroSistema("Não foi possível identificar o número do voucher após a confirmação.")
        return casamento.group(1)

    # -------------------------- etapas de correção -----------------------
    def _buscar_voucher(self, voucher: str) -> None:
        self._ir_para_lista_reservas()
        cfg = settings.SELETORES["busca_voucher"]

        if not self._clicar_texto_visivel(cfg["texto_filtro_status"]):
            raise ErroTemporario(f"Não encontrei o filtro '{cfg['texto_filtro_status']}' visível.")
        self._pagina.wait_for_timeout(500)
        self._pagina.click(cfg["filtro_selecionar_todos"])
        self._pagina.wait_for_timeout(300)
        self._pagina.click(cfg["filtro_aplicar"])
        self._pagina.wait_for_timeout(1000)

        # Remove o chip de Check-in: nesse ponto do fluxo é o único "x"
        # visível na tela (testado ao vivo em 2026-07-24).
        self._clicar_texto_visivel(cfg["texto_botao_remover_chip"])
        self._pagina.wait_for_timeout(500)

        if not self._clicar_texto_visivel(cfg["texto_filtro_voucher"]):
            raise ErroTemporario(f"Não encontrei o filtro '{cfg['texto_filtro_voucher']}' visível.")
        self._pagina.wait_for_timeout(500)
        self._pagina.get_by_placeholder("Pesquisar por...").fill(voucher)
        self._pagina.wait_for_timeout(300)
        if not self._clicar_texto_visivel(cfg["texto_confirmar_busca_voucher"]):
            self._pagina.keyboard.press("Enter")
        self._pagina.wait_for_timeout(1500)

        self._pagina.click(cfg["botao_editar_template"].format(voucher=voucher))
        self._pagina.wait_for_timeout(1000)

    def _fechar_aba(self) -> None:
        cfg = settings.SELETORES["busca_voucher"]
        self._pagina.click(cfg["botao_fechar_aba"])

    def _fechar_aba_se_existir(self) -> None:
        seletor = settings.SELETORES["busca_voucher"]["botao_fechar_aba"]
        if self._visivel(seletor, timeout=1000):
            self._pagina.click(seletor)
            self._pagina.wait_for_timeout(500)

    def _fechar_modal_pagamento_se_aparecer(self) -> None:
        # Tela "Pagamento" (abrir conta/check-in) que pode surgir depois de
        # criar a reserva ou de reabrir um voucher — nunca preencher, só
        # fechar (não autorizado a abrir conta/check-in nesta automação).
        botao = settings.SELETORES["pagamento"]["botao_cancelar"]
        if self._visivel(botao, timeout=3000):
            self._pagina.click(botao)

    def _remover_taxa_estacionamento_se_vinculada(self) -> None:
        """Remove somente um item HITS identificado como taxa de estacionamento.

        Texto livre da reserva (incluindo a observação ``ESTACIONAMENTO COM
        CUSTO``) nunca é tratado como taxa. Se a linha ou a confirmação não
        puderem ser associadas sem ambiguidade ao item, interrompe a correção
        para revisão humana.
        """
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        cfg = settings.SELETORES["taxa_estacionamento"]
        padrao_rotulo = re.compile(
            r"^(?:(?:taxa|tarifa)\s+(?:de\s+)?estacionamento|estacionamento)"
            r"(?:\s+(?:diaria|diario))?(?:\s*[-:]?\s*(?:r\$?\s*)?[\d.,]+)?$",
            re.IGNORECASE,
        )

        def _normalizar(texto: str) -> str:
            texto = _sem_acento(re.sub(r"\s+", " ", texto or "")).strip().casefold()
            return texto

        candidatos = []
        for elemento in self._pagina.get_by_text(padrao_rotulo).all():
            texto = elemento.inner_text().strip()
            if not padrao_rotulo.fullmatch(_normalizar(texto)):
                continue
            # Evita contar contêiner e texto filho como duas taxas distintas.
            tem_filho_igual = elemento.evaluate(
                "e => Array.from(e.children).some(c => (c.innerText || '').trim() === (e.innerText || '').trim())"
            )
            if not tem_filho_igual:
                candidatos.append(elemento)

        if not candidatos:
            return
        if len(candidatos) != 1:
            raise ErroSistema(
                "Há mais de um item de estacionamento na reserva; nenhum foi removido automaticamente."
            )

        item = candidatos[0]
        controle_remover = None
        for nivel in range(1, 7):
            contenedor = item.locator(f"xpath=ancestor::*[{nivel}]")
            if not contenedor.count():
                break
            for controle in contenedor.locator("button:visible, a:visible").all():
                atributos = controle.evaluate(
                    "e => [e.innerText, e.title, e.getAttribute('aria-label'), e.getAttribute('ng-click'), e.id].join(' ')"
                )
                if re.search(r"(?i)(delete|remove|exclude|excluir|remover|cancelar)", atributos):
                    controle_remover = controle
                    break
            if controle_remover:
                break
        if controle_remover is None:
            raise ErroSistema(
                "A taxa de estacionamento está vinculada, mas o HITS não apresentou um controle de remoção identificável."
            )

        controle_remover.click()
        self._pagina.wait_for_timeout(250)
        dialogo = self._pagina.locator(cfg["dialogo"]).last
        if dialogo.count() and dialogo.is_visible():
            texto_dialogo = _normalizar(dialogo.inner_text())
            if "estacionamento" not in texto_dialogo:
                self._pagina.keyboard.press("Escape")
                raise ErroSistema(
                    "O HITS pediu confirmação sem identificar a taxa de estacionamento; a remoção foi cancelada."
                )
            confirmar = dialogo.get_by_text(re.compile(r"^(sim|excluir|remover)$", re.IGNORECASE)).last
            if not confirmar.count():
                self._pagina.keyboard.press("Escape")
                raise ErroSistema("Não foi possível confirmar a remoção segura da taxa de estacionamento.")
            confirmar.click()
        try:
            item.wait_for(state="detached", timeout=4000)
        except TimeoutPlaywright as erro:
            if item.count() and item.is_visible():
                raise ErroSistema(
                    "O HITS não confirmou a retirada da taxa de estacionamento; confira a reserva antes de tentar novamente."
                ) from erro
        log.info("Taxa de estacionamento vinculada removida da reserva aberta no HITS.")

    def _anexar_pdf_b2b_se_disponivel(self, reserva: Reserva) -> None:
        """Anexa, pela função Anexos do HITS, o PDF original lido do Outlook B2B."""
        try:
            auditoria = reserva.dados.get("auditoria") or {}
            documento = auditoria.get("documento") or {}
            if documento.get("origem") != "ANEXO_PDF_OUTLOOK":
                return
            caminho_raw = documento.get("conteudo_registrado_em")
            if not caminho_raw:
                raise ValueError("arquivo arquivado ausente")
            caminho = Path(str(caminho_raw)).resolve(strict=True)
            raiz_dados = (Path(__file__).resolve().parents[2] / "data" / "vouchers").resolve()
            if not caminho.is_relative_to(raiz_dados) or caminho.suffix.casefold() != ".pdf":
                raise ValueError("caminho fora da pasta de vouchers")
            if not caminho.is_file() or caminho.stat().st_size > 15_000_000:
                raise ValueError("PDF ausente ou maior que 15 MB")
            nome_original = str(documento.get("nome_original") or caminho.name)
            nome_original = re.split(r"[/\\]", nome_original)[-1]
            nome_original = re.sub(r"[^A-Za-z0-9._-]+", "_", nome_original).strip("._") or "voucher.pdf"
            if not nome_original.lower().endswith(".pdf"):
                nome_original = "voucher.pdf"
            arquivo = (caminho, nome_original[:120])
        except (OSError, ValueError) as erro:
            raise ErroSistema(f"Não foi possível validar o PDF B2B para anexar ({type(erro).__name__}).") from erro
        caminho, _nome_original = arquivo
        localizador = reserva.localizador_canal()
        prefixo = re.sub(r"[^A-Za-z0-9_-]+", "_", localizador).strip("_") or "reserva"
        # Nome determinístico para a verificação de idempotência em retries.
        nome_upload = f"B2B_{prefixo}_voucher.pdf"[:120]
        cfg = settings.SELETORES["anexos_reserva"]
        botao = self._pagina.locator(cfg["botao_abrir"])
        if not botao.count() or not botao.is_visible():
            raise ErroSistema("A função Anexos do HITS não está disponível nesta reserva.")

        # Em uma nova tentativa, verifica a linha já anexada antes de enviar.
        botao.click()
        self._pagina.wait_for_timeout(300)
        corpo = self._pagina.locator("body").inner_text()
        if nome_upload in corpo and "Sem dados" not in corpo and "arquivos selecionados" not in corpo:
            return

        entrada = self._pagina.locator(cfg["input_arquivo"])
        if not entrada.count() or not entrada.is_visible():
            raise ErroSistema("A janela Anexos do HITS não apresentou o campo para selecionar o PDF.")
        entrada.set_input_files({
            "name": nome_upload,
            "mimeType": "application/pdf",
            "buffer": caminho.read_bytes(),
        })
        botao_enviar = self._pagina.locator(cfg["botao_enviar"])
        if not botao_enviar.is_visible() or not botao_enviar.is_enabled():
            raise ErroSistema("O HITS não habilitou o envio do PDF selecionado.")
        botao_enviar.click()
        self._pagina.wait_for_timeout(700)
        corpo = self._pagina.locator("body").inner_text()
        salvo = self._pagina.get_by_text("Salvo com sucesso", exact=True).count() > 0
        if not salvo or nome_upload not in corpo or "arquivos selecionados" in corpo:
            raise ErroSistema(
                "O HITS recebeu o PDF B2B, mas não confirmou sua presença na lista de anexos. Confira antes de repetir."
            )
        log.info("PDF do voucher B2B anexado à reserva (localizador=%s).", localizador)

    def _corrigir_valor_diaria(self, reserva: Reserva) -> None:
        # Reabre o valor da diária (nascido zerado — ver _selecionar_apartamento)
        # pelo botão "Atualizar valor de diária" do card do apartamento
        # (achado ao vivo em 2026-07-27, voucher 675763: id
        # "btn_editDailyRate_card_<id interno>", sufixo não é o voucher).
        # Diferente do modal que aparece na criação, este NÃO se autoconfirma
        # — precisa preencher cada diária e clicar no "done".
        cfg = settings.SELETORES["modal_atualizacao_diaria"]
        noites = _calcular_noites(reserva.dados["data_entrada"], reserva.dados["data_saida"])
        valor_total = _valor_texto_para_float(reserva.dados["valor"])
        valor_total_esperado = round(valor_total * 100) / 100
        centavos_por_noite = _distribuir_centavos_por_noite(valor_total, noites)
        self.valor_diaria = _formatar_valor_brl(valor_total / noites)

        self._pagina.locator(cfg["botao_reabrir"]).first.click()
        soma_lida = 0.0
        for indice, centavos in enumerate(centavos_por_noite):
            campo = cfg["input_template"].format(indice=indice)
            self._pagina.fill(campo, _formatar_valor_brl(centavos / 100))
            self._pagina.press(campo, "Tab")
            # Lê de volta o que realmente ficou no campo (pega
            # truncamento/reformatação do sistema) pra somar na conferência.
            try:
                soma_lida += _valor_texto_para_float(self._pagina.input_value(campo) or "0")
            except ValueError:
                pass
            # Editar a 1ª diária dispara um popup perguntando se quer
            # aplicar o mesmo valor aos dias seguintes — se não for
            # fechado logo, ele fica cobrindo a tela (sweet-overlay) e
            # trava até o clique de "Confirmar" (achado ao vivo em
            # 2026-07-27, voucher 675770). Como cada diária já foi
            # preenchida individualmente (o resto do arredondamento pode
            # variar por noite), respondemos "Não" pra não sobrescrever os
            # valores certos com um valor único. Se o popup não aparecer,
            # não faz nada.
            self._clicar_texto_visivel("Não", tentativas=6, intervalo_ms=200)
        if abs(soma_lida - valor_total_esperado) >= 0.01:
            raise ErroValidacao(
                f"A soma preenchida nas diárias ({_formatar_valor_brl(soma_lida)}) "
                f"não corresponde ao total esperado ({_formatar_valor_brl(valor_total_esperado)}). "
                "O valor não foi confirmado no HITS."
            )
        self._pagina.click(cfg["botao_confirmar"])
        self._clicar_texto_visivel("Não", tentativas=6, intervalo_ms=200)

        # Conferir no card da reserva depois do salvamento, não apenas nos
        # campos do modal antes do clique. Se não confirmar, deixar a reserva
        # como sucesso parcial para reconciliação pelo voucher.
        seletor_cards = settings.SELETORES["detalhe_apartamento"]["card"]
        valor_salvo = None
        for _ in range(20):
            cards = self._pagina.locator(seletor_cards)
            valores = []
            for indice in range(cards.count()):
                campos = _parsear_card_apartamento(cards.nth(indice).inner_text())
                if campos.get("valor"):
                    valores.append(_valor_texto_para_float(campos["valor"]))
            if valores:
                valor_salvo = sum(valores)
                if abs(valor_salvo - valor_total_esperado) < 0.01:
                    break
            self._pagina.wait_for_timeout(500)
        if valor_salvo is None or abs(valor_salvo - valor_total_esperado) >= 0.01:
            obtido = "não lido" if valor_salvo is None else _formatar_valor_brl(valor_salvo)
            raise ErroSistema(
                f"A reserva {reserva.localizador_canal()} foi criada, mas o total de diárias "
                f"salvo no HITS não foi confirmado (esperado {_formatar_valor_brl(valor_total_esperado)}, "
                f"lido {obtido}). Não recrie a reserva; confira pelo voucher."
            )
        self._registrar_verificacao("valor", reserva.dados["valor"], _formatar_valor_brl(valor_salvo))

    def anotar_observacao_reserva(self, voucher: str, hotel_hits: str, linha: str) -> str:
        """Abre a reserva `voucher` do hotel `hotel_hits` (grafia de
        hoteis_rede.yaml) e acrescenta `linha` no FIM da primeira
        "Observação Recepção" que já existe — mantém o texto que estava lá,
        pula uma linha em branco e escreve `linha` (pedido do usuário em
        2026-11-10, "Cartão inválido" do Crédito). Sem nenhuma Observação
        Recepção na reserva, cria uma nova só com `linha` (mesmos passos de
        _adicionar_observacao, já usados pela Inserção).

        Devolve "editada", "nova" ou "ja_existia" (a linha já estava na
        observação — numa nova tentativa depois de um erro, não escreve de
        novo). Só volta sem erro depois de ver na tela da reserva a
        observação com o texto antigo inteiro mais `linha`."""
        from playwright.sync_api import Error as ErroPlaywright
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        try:
            self._abrir_reserva_conferida(voucher, hotel_hits)
            cfg = settings.SELETORES["observacoes"]
            cartao = self._cartao_observacao(cfg["tipo_label_observacao_recepcao"])
            if cartao is None:
                self._pagina.click(cfg["botao_adicionar"])
                self._selecionar(cfg["tipo_select"], cfg["tipo_label_observacao_recepcao"])
                self._pagina.fill(cfg["texto"], linha)
                self._pagina.click(cfg["botao_confirmar"])
                self._esperar_observacao(cfg, "", linha)
                modo = "nova"
            else:
                cartao.locator(cfg["cartao_botao_editar"]).click()
                campo = self._pagina.locator(cfg["texto"])
                campo.wait_for(state="visible", timeout=10000)
                texto_atual = campo.input_value()
                texto_novo = acrescentar_linha(texto_atual, linha)
                if texto_novo is None:
                    self._pagina.keyboard.press("Escape")
                    modo = "ja_existia"
                else:
                    campo.fill(texto_novo)
                    self._pagina.click(cfg["botao_confirmar"])
                    self._esperar_observacao(cfg, texto_atual, linha)
                    modo = "editada"
            try:
                self._fechar_aba()
            except Exception:
                log.warning("Não consegui fechar a aba depois de gravar a observação.")
            return modo
        except (ErroTemporario, ErroSistema, ErroValidacao):
            self.capturar_tela()
            raise
        except TimeoutPlaywright as erro:
            self.capturar_tela()
            raise ErroTemporario(f"Tempo esgotado aguardando o HITS: {erro}") from erro
        except ErroPlaywright as erro:
            self.capturar_tela()
            raise ErroTemporario(f"Falha do navegador: {erro}") from erro

    def remover_linha_observacao_reserva(self, voucher: str, hotel_hits: str, linha: str) -> str:
        """Tira `linha` (o texto EXATO que anotar_observacao_reserva
        escreveu) da observação da reserva no HITS — pedido do usuário em
        2026-11-10: reserva com cartão inválido que foi cobrada. Mantém o
        resto do texto; se a observação só tinha essa linha (jeito antigo,
        observação separada), exclui a observação inteira.

        Devolve "removida", "excluida" ou "nao_tinha" (ninguém tem mais a
        linha — já tirada à mão; não mexe em nada). Só volta sem erro
        depois de ver que nenhuma observação mostra mais a linha."""
        from playwright.sync_api import Error as ErroPlaywright
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        try:
            self._abrir_reserva_conferida(voucher, hotel_hits)
            cfg = settings.SELETORES["observacoes"]
            cartoes = self._pagina.locator(cfg["cartao"])
            cartao = None
            for indice in range(cartoes.count()):
                texto = cartoes.nth(indice).locator(cfg["cartao_texto"]).first.inner_text()
                if remover_linha(texto, linha) is not None:
                    cartao = cartoes.nth(indice)
                    break
            if cartao is None:
                modo = "nao_tinha"
            else:
                cartao.locator(cfg["cartao_botao_editar"]).click()
                campo = self._pagina.locator(cfg["texto"])
                campo.wait_for(state="visible", timeout=10000)
                texto_novo = remover_linha(campo.input_value(), linha)
                if texto_novo is None:
                    raise ErroSistema("A observação mudou enquanto eu abria — confira no HITS e tente de novo.")
                if texto_novo:
                    campo.fill(texto_novo)
                    self._pagina.click(cfg["botao_confirmar"])
                    modo = "removida"
                else:
                    self._pagina.keyboard.press("Escape")
                    self._pagina.wait_for_timeout(800)
                    cartao.locator(cfg["cartao_botao_excluir"]).click()
                    pergunta = self._pagina.locator(cfg["dialogo_confirmacao"]).filter(
                        has_text=cfg["texto_pergunta_exclusao"]).first
                    pergunta.wait_for(state="visible", timeout=10000)
                    pergunta.get_by_text(cfg["texto_confirmar_exclusao"], exact=True).first.click()
                    modo = "excluida"
                self._esperar_sem_a_linha(cfg, linha, texto_novo)
            try:
                self._fechar_aba()
            except Exception:
                log.warning("Não consegui fechar a aba depois de tirar a linha da observação.")
            return modo
        except (ErroTemporario, ErroSistema, ErroValidacao):
            self.capturar_tela()
            raise
        except TimeoutPlaywright as erro:
            self.capturar_tela()
            raise ErroTemporario(f"Tempo esgotado aguardando o HITS: {erro}") from erro
        except ErroPlaywright as erro:
            self.capturar_tela()
            raise ErroTemporario(f"Falha do navegador: {erro}") from erro

    def editar_contato_reserva(self, voucher: str, hotel_hits: str, email: str | None = None,
                               celular: str | None = None, telefone: str | None = None) -> dict:
        """Troca o contato da reserva `voucher` no HITS (Cobranças da Central,
        pedido de 2026-11-30). None = campo fica como está; "" = apaga. O
        HITS exige pelo menos um contato. Só volta sem erro depois de ver os
        campos travados de novo com o que foi digitado. Devolve o contato
        que ficou gravado {email, celular, telefone}."""
        from playwright.sync_api import Error as ErroPlaywright
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        novos = {"email": email, "celular": celular, "telefone": telefone}
        try:
            self._abrir_reserva_conferida(voucher, hotel_hits)
            cfg = settings.SELETORES["contato_edicao"]
            self._pagina.click(cfg["botao_editar"])
            self._pagina.locator(f"{cfg['email']}:not([disabled])").wait_for(state="visible", timeout=10000)
            atuais = {campo: self._pagina.input_value(cfg[campo]) for campo in novos}
            finais = {campo: (atuais[campo] if valor is None else str(valor).strip()) for campo, valor in novos.items()}
            if not any(finais.values()):
                self._pagina.click(cfg["botao_descartar"])
                raise ErroValidacao("O HITS exige pelo menos um contato (e-mail, celular ou telefone).")
            for campo, valor in finais.items():
                if valor != atuais[campo]:
                    self._pagina.fill(cfg[campo], valor)
            self._pagina.click(cfg["botao_salvar"])
            # gravou = os campos voltam a ficar travados
            self._pagina.locator(f"{cfg['email']}[disabled]").wait_for(state="attached", timeout=15000)
            gravados = {campo: self._pagina.input_value(cfg[campo]).strip() for campo in novos}
            diferentes = [c for c in novos if _so_digitos_ou_texto(gravados[c]) != _so_digitos_ou_texto(finais[c])]
            if diferentes:
                raise ErroSistema(f"O HITS não gravou {', '.join(diferentes)} como pedido — confira na reserva.")
            try:
                self._fechar_aba()
            except Exception:
                log.warning("Não consegui fechar a aba depois de editar o contato.")
            return gravados
        except (ErroTemporario, ErroSistema, ErroValidacao):
            self.capturar_tela()
            raise
        except TimeoutPlaywright as erro:
            self.capturar_tela()
            raise ErroTemporario(f"Tempo esgotado aguardando o HITS: {erro}") from erro
        except ErroPlaywright as erro:
            self.capturar_tela()
            raise ErroTemporario(f"Falha do navegador: {erro}") from erro

    def _abrir_reserva_conferida(self, voucher: str, hotel_hits: str) -> None:
        """Abre a reserva e só segue com a reserva CERTA aberta. O endereço
        muda pra .../reservations/<voucher>/edit com atraso (achado no
        ensaio ao vivo de 2026-11-10: logo após o clique ainda estava em
        #/reservations) — espera até 15 s e confere também o número do
        voucher em destaque no cabeçalho da reserva."""
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        self._garantir_login()
        if self._multi_propriedade:
            self.trocar_unidade(hotel_hits)
        self._buscar_voucher(voucher)
        try:
            self._pagina.wait_for_url(re.compile(rf"reservations/{re.escape(voucher)}/edit"), timeout=15000)
            self._pagina.locator(".font-family-montserrat-bold", has_text=voucher).first.wait_for(
                state="visible", timeout=10000)
        except TimeoutPlaywright as erro:
            raise ErroSistema(f"Não consegui abrir a reserva {voucher} no HITS.") from erro
        self._fechar_modal_pagamento_se_aparecer()
        self._pagina.wait_for_timeout(1000)  # cartões de observação carregam depois do cabeçalho

    def _esperar_sem_a_linha(self, cfg: dict, linha: str, texto_restante: str) -> None:
        """Espera nenhum cartão mostrar mais `linha` e, se sobrou texto, algum
        cartão mostrar exatamente esse texto."""
        esperado = _normalizar_espacos(texto_restante)
        for _ in range(30):
            textos = self._pagina.locator(f"{cfg['cartao']} {cfg['cartao_texto']}").all_inner_texts()
            sem_linha = all(remover_linha(t, linha) is None for t in textos)
            resto_ok = not esperado or any(_normalizar_espacos(t) == esperado for t in textos)
            if sem_linha and resto_ok:
                return
            self._pagina.wait_for_timeout(500)
        raise ErroSistema("Confirmei, mas a linha do cartão inválido continua na observação — confira no HITS.")

    def _cartao_observacao(self, tipo: str):
        """Primeiro cartão de observação da reserva aberta com o tipo `tipo`
        (ex.: "Observação Recepção"), ou None."""
        cfg = settings.SELETORES["observacoes"]
        cartoes = self._pagina.locator(cfg["cartao"])
        for indice in range(cartoes.count()):
            cartao = cartoes.nth(indice)
            if _normalizar_espacos(cartao.locator(cfg["cartao_tipo"]).first.inner_text()) == _normalizar_espacos(tipo):
                return cartao
        return None

    def _esperar_observacao(self, cfg: dict, texto_antigo: str, linha: str) -> None:
        """Espera algum cartão de observação mostrar o texto antigo inteiro
        seguido de `linha` (compara sem diferença de espaços/quebras: o
        cartão mostra as quebras de linha um pouco diferente do campo)."""
        esperado_inicio = _normalizar_espacos(texto_antigo)
        esperado_linha = _normalizar_espacos(linha)
        for _ in range(30):
            for texto in self._pagina.locator(f"{cfg['cartao']} {cfg['cartao_texto']}").all_inner_texts():
                atual = _normalizar_espacos(texto)
                if atual.startswith(esperado_inicio) and atual.endswith(esperado_linha):
                    return
            self._pagina.wait_for_timeout(500)
        raise ErroSistema("Cliquei em confirmar, mas a observação não ficou gravada na reserva — confira no HITS.")

    def _adicionar_observacao(
        self,
        reserva: Reserva,
        usou_fallback_luxo: bool,
        motivo: str | None,
        usou_fallback_twin: bool = False,
        com_valor: bool = True,
    ) -> None:
        cfg = settings.SELETORES["observacoes"]
        self._pagina.click(cfg["botao_adicionar"])
        self._selecionar(cfg["tipo_select"], cfg["tipo_label_observacao_recepcao"])
        texto = _montar_texto_observacao(
            numero_reserva=reserva.localizador_canal(),
            categoria_usada=self.categoria_usada or "",
            valor_diaria=(self.valor_diaria or "") if com_valor else "",
            motivo_fallback=motivo if usou_fallback_luxo else None,
            montar_casal=usou_fallback_twin,
        )
        self._pagina.fill(cfg["texto"], texto)
        self._pagina.click(cfg["botao_confirmar"])

    def _editar_gestor_canal(self, reserva: Reserva) -> None:
        cfg = settings.SELETORES["gestor_canal"]
        localizador = reserva.localizador_canal()
        self._pagina.click(cfg["botao_editar"])
        self._pagina.fill(cfg["localizador_canal"], localizador)
        self._pagina.fill(cfg["canal_vendas"], reserva.canal_vendas())
        self._registrar_verificacao("numero_reserva", localizador, self._pagina.input_value(cfg["localizador_canal"]))
        self._pagina.click(cfg["botao_salvar"])
        # O sistema recusa salvar se esse Canal de Vendas + Localizador já
        # existir em OUTRA reserva (popup "Canal de vendas já existe na
        # reserva X") — sem isso, o clique em Salvar "funciona" mas os
        # campos ficam vazios e o código seguia como se tivesse dado certo
        # (achado ao vivo em 2026-07-27: os 4 vouchers de teste do bug da
        # diária reusavam o número de reserva do e-mail de exemplo e todos
        # ficaram com o Gestor de Canal vazio, sem nenhum erro reportado).
        erro = self._texto_erro_gestor_canal_duplicado()
        if erro:
            self._clicar_texto_visivel("OK", tentativas=6, intervalo_ms=200)
            raise ErroSistema(
                f"Gestor de Canal não salvo — localizador '{localizador}' duplicado: {erro}"
            )

    def _texto_erro_gestor_canal_duplicado(
        self, tentativas: int = 10, intervalo_ms: int = 300
    ) -> str | None:
        padrao = re.compile(r"Canal de vendas já existe", re.IGNORECASE)
        for _ in range(tentativas):
            for candidato in self._pagina.get_by_text(padrao).all():
                if candidato.is_visible():
                    return candidato.inner_text().strip()
            self._pagina.wait_for_timeout(intervalo_ms)
        return None

    # ---------------------------- utilidades ---------------------------
    def _registrar_verificacao(self, campo: str, esperado: str, obtido: str) -> None:
        """Compara o valor extraído do e-mail com o que foi lido de volta do
        campo correspondente e grava o resultado em self._verificacao.
        "valor" usa comparação numérica com tolerância de centavos; os
        demais campos comparam texto (sem diferenciar espaço/maiúscula)."""
        esperado = (esperado or "").strip()
        obtido = (obtido or "").strip()
        if campo == "valor":
            try:
                ok = abs(_valor_texto_para_float(esperado) - _valor_texto_para_float(obtido)) < 0.01
            except ValueError:
                ok = False
        else:
            ok = esperado.casefold() == obtido.casefold()
        self._verificacao[campo] = (esperado, obtido, "correto" if ok else "divergente")

    def _selecionar(self, seletor: str, valor: str) -> None:
        try:
            self._pagina.select_option(seletor, label=valor)
        except Exception:
            self._pagina.select_option(seletor, value=valor)

    def _visivel(self, seletor: str, timeout: int) -> bool:
        try:
            self._pagina.wait_for_selector(seletor, timeout=timeout, state="visible")
            return True
        except Exception:
            return False

    def _clicar_texto_visivel(
        self, texto: str | re.Pattern, tentativas: int = 20, intervalo_ms: int = 250
    ) -> bool:
        # O DOM do HITS PMS duplica textos de menu/filtro para layouts
        # mobile/desktop (cópias ocultas) — um "text=" comum ou get_by_text
        # sem filtrar visibilidade pode resolver na cópia oculta e travar
        # num "element is not visible". Testado ao vivo em 2026-07-24/25.
        # Faz polling porque animações de expandir menu/submenu variam de
        # duração (às vezes >1-2s) e um snapshot único perde a janela.
        # Aceita um regex (re.Pattern) além de string — usado pelo filtro de
        # Status, cujo texto muda depois da 1ª busca de localizador na mesma
        # aba ("Status (Confirmada)" -> "Status (Confirmada, Cancel...)",
        # achado ao vivo em 2026-08-03) — texto exato só bate na primeira vez.
        exato = isinstance(texto, str)
        for _ in range(tentativas):
            for candidato in self._pagina.get_by_text(texto, exact=exato).all():
                if candidato.is_visible():
                    candidato.click()
                    return True
            self._pagina.wait_for_timeout(intervalo_ms)
        return False

    def capturar_tela(self, reserva: Reserva | None = None, invalidar_sessao: bool = True) -> str | None:
        # Qualquer falha pode ter deixado a sessão num estado desconhecido
        # (ex.: navegação quebrou no meio) — a próxima tentativa reconfirma
        # o login do zero em vez de assumir que a sessão anterior ainda vale.
        # buscar_reserva_por_localizador passa invalidar_sessao=False: ali a
        # falha típica é só o clique no menu não pegar a tempo logo após a
        # navegação (timing, não sessão inválida de fato) — resetar forçava
        # um login completo (formulário + credenciais) a cada tentativa,
        # lento e desnecessário, quando o `com_retry` só precisava repetir o
        # clique na MESMA sessão já autenticada (pedido do usuário ao vivo
        # em 2026-08-03, rodando a conferência real contra o Smart Caxias).
        if invalidar_sessao:
            self._sessao_confirmada = False
        try:
            base = "erro"
            if reserva:
                base = (
                    reserva.dados.get("numero_reserva")
                    or reserva.dados.get("nome_hospede")
                    or "reserva"
                )
            base = "".join(c if c.isalnum() else "_" for c in base)[:40]
            caminho = settings.SCREENSHOTS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{base}.png"
            self._pagina.screenshot(path=str(caminho), full_page=True)
            self.ultimo_screenshot = str(caminho)
            log.info("Screenshot salvo em %s", caminho)
            return self.ultimo_screenshot
        except Exception as erro:
            log.warning("Não foi possível capturar o screenshot: %s", erro)
            return None
