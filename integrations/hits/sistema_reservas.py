"""Robô do HITS PMS (Playwright, API síncrona): cria, corrige e anota reservas.

Seletores em config/selectors.yaml; regras puras (categoria, valores,
observação, leitura de cards) em regras.py. A sessão do navegador é salva em
STORAGE_STATE_PATH e reaproveitada, evitando logins repetidos.

O fluxo é separado em duas etapas públicas, de propósito: criar_reserva()
pesquisa se o Localizador do Canal já existe (evita duplicidade), cadastra a
reserva e gera o voucher; corrigir_reserva() aplica o valor de diária (nasce
zerado na criação), a observação, o Gestor de Canal e o anexo. Se a correção
falhar, o voucher já existe e não precisa ser recriado.

Com config.MODO_ACOMPANHADO (padrão), uma etapa que falha pausa o robô e pede
intervenção manual pelo painel na própria página (ver intervencao.py).
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime

from . import config, popups
from .erros import ErroDuplicado, ErroSistema, ErroTemporario, ErroValidacao, ReservaCancelada, ReservaRealizada
from .intervencao import REPETIR, Acompanhamento, InterrupcaoManual
from .regras import (
    acrescentar_linha,
    observacao_corrigida,
    calcular_noites,
    conferir_antes_de_cancelar,
    escolher_motivo_cancelamento,
    distribuir_centavos_por_noite,
    escolher_categoria,
    escolher_linha_ativa,
    STATUS_REALIZADA,
    CANAL_ORIGEM_B2B,
    arrumacao_confere,
    conferir_linha_lista,
    escolher_opcao_rm,
    nome_empresa_hits,
    opcao_rm_confere,
    segmento_esperado,
    escolher_opcao_arrumacao,
    criancas_da_reserva,
    formatar_valor_brl,
    normalizar_espacos,
    normalizar_nome_hotel,
    ocupantes_de_cama,
    parsear_card_apartamento,
    pontuacao_empresa,
    remover_linha,
    resolver_hotel,
    so_digitos,
    so_digitos_ou_texto,
    texto_observacao,
    valor_texto_para_float,
)
from .reserva import Reserva

log = logging.getLogger(__name__)

# Acima disso a busca por localizador não filtrou (ver _pesquisar_localizador_canal).
MAX_VOUCHERS_POR_LOCALIZADOR = 5
# Categorias com janela de apartamentos vazia que o robô pula numa criação.
MAX_CATEGORIAS_SEM_QUARTO = 6
# Pedido de 2026-12-10: o anexo do voucher que falha é tentado de novo.
TENTATIVAS_ANEXO = 3
# Pedido de 2026-12-10: etapa que falha (menu que não abre, HITS travado)
# recarrega a página e é repetida até este número de vezes.
RECARGAS_POR_ETAPA = 2
# O formulário de nova reserva some ao recarregar: recomeça do zero.
RECOMECOS_FORMULARIO = 1


def _codigo_do_bloco(descricao: str) -> str:
    """Código da categoria (1ª linha do bloco da busca, ex.: CALX)."""
    return next((linha.strip() for linha in descricao.splitlines() if linha.strip()), "")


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
        multi_propriedade: bool | None = None,
        acompanhado: bool | None = None,
    ) -> None:
        """Sem argumentos, usa a conta do .env (HITS_USERNAME/HITS_PASSWORD).
        `multi_propriedade` (padrão: config.SISTEMA_MULTI_PROPRIEDADE) avisa
        que a conta cai na tela "Select brand" após o login e que é preciso
        trocar de unidade antes de cada reserva (ver trocar_unidade).
        `acompanhado` (padrão: config.MODO_ACOMPANHADO) liga a pausa para
        intervenção manual com o painel na página (ver intervencao.py)."""
        self._usuario = usuario if usuario is not None else config.SISTEMA_USUARIO
        self._senha = senha if senha is not None else config.SISTEMA_SENHA
        self._storage_state_path = storage_state_path if storage_state_path is not None else config.STORAGE_STATE_PATH
        self._multi_propriedade = (config.SISTEMA_MULTI_PROPRIEDADE if multi_propriedade is None
                                   else multi_propriedade)
        acompanhado = config.MODO_ACOMPANHADO if acompanhado is None else acompanhado
        self._acompanhamento = Acompanhamento(ativo=acompanhado and not config.HEADLESS,
                                              pasta=config.INTERVENCOES_DIR)
        self._confirmacao_criacao_disparada = False
        self._cancelamento_disparado = False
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
        # Hotel da reserva em andamento: no login de rede, já entra nele.
        self._hotel_alvo: str = ""
        # Hotel já escolhido nesta página (normalizado); "" = nenhum ainda.
        self._hotel_atual: str = ""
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
        self.categoria_hits: str | None = None
        self.categoria_codigo: str | None = None   # ex.: CALX (coluna da lista)
        self._observacao_gravada: str | None = None
        self.valor_diaria: str | None = None
        # campo -> (valor_email, valor_sistema, "correto"|"divergente"|"nao_aplicavel")
        self._verificacao: dict[str, tuple[str, str, str]] = {}

    # ------------------------- ciclo de vida -------------------------
    def __enter__(self) -> "SistemaReservas":
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        estado = self._storage_state_path
        if config.HEADLESS:
            self._browser = self._playwright.chromium.launch(headless=True, slow_mo=config.SLOW_MO_MS)
            self._contexto = self._browser.new_context(
                storage_state=str(estado) if estado.exists() else None,
                viewport={"width": 1500, "height": 950},
            )
        else:
            # Com o navegador visível, abre maximizado (sem viewport lógico
            # fixo) — o layout do HITS PMS é responsivo e alguns elementos
            # de menu só renderizam certo com a janela em tamanho real.
            self._browser = self._playwright.chromium.launch(
                headless=False, args=["--start-maximized"], slow_mo=config.SLOW_MO_MS
            )
            self._contexto = self._browser.new_context(
                storage_state=str(estado) if estado.exists() else None,
                no_viewport=True,
            )
        self._contexto.set_default_timeout(config.TIMEOUT_PADRAO_MS)
        # Widgets de fora do HITS (popups/hotspots) — ver popups.py.
        popups.preparar_contexto(self._contexto)
        self._acompanhamento.instalar(self._contexto)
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
        self.categoria_codigo = None
        self._codigos_sem_quarto = set()
        self._observacao_gravada = None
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
            hotel = self._hotel_hits(reserva.dados.get("hotel", "")) if self._multi_propriedade else ""
            self._entrar_na_lista(hotel)
            vouchers_existentes = self._verificar_duplicidade(localizador, hotel)
            if vouchers_existentes and self._so_canceladas_autorizadas(reserva, vouchers_existentes):
                log.info("Localizador %s só tem reserva(s) Cancelada(s) autorizada(s) (%s): recriando.",
                         localizador, ", ".join(vouchers_existentes))
                vouchers_existentes = []
            if vouchers_existentes:
                raise ErroDuplicado(
                    f"Localizador do canal '{localizador}' já existe no HITS "
                    f"(voucher(s): {', '.join(vouchers_existentes)}). "
                    "Esta reserva não foi criada, para evitar duplicidade."
                )
            self._preencher_formulario_nova_reserva(reserva)
            # Nunca repetir: o clique de confirmação pode já ter criado a reserva.
            self._etapa("apartamento", self._selecionar_apartamento, reserva, pode_repetir=False,
                        orientacao=("NÃO clique de novo sem conferir. Se a reserva foi criada, deixe a tela "
                                    "nela (/reservations/<voucher>/edit) e clique em Seguir. Se não foi, "
                                    "crie manualmente e deixe a tela nela; ou Cancele."))
            self._fechar_modal_pagamento_se_aparecer()
            return self._etapa("voucher", self._extrair_voucher, pode_pular=False,
                               orientacao="Deixe a tela na reserva criada (/reservations/<voucher>/edit) e clique em Repetir.")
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

    def _preencher_formulario_nova_reserva(self, reserva: Reserva) -> None:
        """Nova reserva → contato → segmento → busca → categoria (nada gravado
        ainda). O formulário não sobrevive a uma recarga, então estas etapas
        não recarregam sozinhas: se uma travar, recarrega, volta à lista e
        preenche tudo de novo (pedido de 2026-12-10). A confirmação do
        apartamento, que grava a reserva, fica de fora e nunca se repete."""
        from playwright.sync_api import Error as ErroPlaywright

        for recomeco in range(RECOMECOS_FORMULARIO + 1):
            try:
                self._etapa("nova_reserva", self._pagina.click,
                            config.SELETORES["navegacao"]["botao_nova_reserva"], recarregar=False,
                            orientacao="Abra o formulário de nova reserva.")
                self._etapa("contato", self._preencher_contato, reserva, recarregar=False,
                            orientacao="Preencha contato e Empresa e clique em Seguir.")
                # Pedido de 2026-12-08: Segmento e Canal de origem antes de escolher o quarto.
                self._etapa("segmento_canal", self._preencher_segmento_canal, recarregar=False,
                            orientacao=("Ponha Canal de origem B2B e Segmento Agência de Viagens (Operadoras se a "
                                        "empresa for operadora) e clique em Seguir."))
                self._etapa("busca_apartamento", self._preencher_busca_apartamento, reserva, recarregar=False,
                            orientacao="Preencha datas/hóspedes, clique em buscar e depois em Seguir.")
                self._etapa("categoria", self._selecionar_categoria, reserva, pode_pular=False, recarregar=False,
                            orientacao="Deixe a lista de categorias visível e clique em Repetir.")
                return
            except (ErroTemporario, ErroSistema, ErroPlaywright) as erro:
                if (recomeco == RECOMECOS_FORMULARIO or self._confirmacao_criacao_disparada
                        or not self._recarregar_pagina("formulário de nova reserva", erro)):
                    raise
                self.categoria_usada = None
                self.categoria_codigo = None
                self._codigos_sem_quarto = set()
                self._etapa("lista_reservas", self._ir_para_lista_reservas,
                            orientacao="Abra menu → Reserva → Reservas e clique em Seguir.")

    # ------------------------ fluxo de correção -------------------------
    def corrigir_reserva(
        self,
        voucher: str,
        reserva: Reserva,
        usou_fallback_luxo: bool = False,
        motivo: str | None = None,
        usou_fallback_twin: bool = False,
        com_valor: bool = True,
        fechar_aba: bool = True,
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
            ja_aberta = bool(re.search(rf"reservations/{re.escape(voucher)}/edit", self._pagina.url))
            if not ja_aberta:
                self._etapa("login", self._garantir_login, orientacao="Faça o login e clique em Seguir.")
                self._confirmar_login_manual()
                if self._multi_propriedade:
                    hotel = self._hotel_hits(reserva.dados.get("hotel", ""))
                    self._etapa("trocar_unidade", self.trocar_unidade, hotel,
                                orientacao=f"Selecione o hotel '{hotel}' e clique em Seguir.")
                self._etapa("abrir_voucher", self._buscar_voucher, voucher,
                            orientacao=f"Abra a reserva {voucher} e clique em Seguir.")
            # Logo depois da criação o modal "Pagamento" já foi fechado em
            # criar_reserva: esperar 3 s por ele de novo era tempo morto.
            self._fechar_modal_pagamento_se_aparecer(timeout=500 if ja_aberta else 3000)
            # com_valor=False (Coobrastur pelo e-mail, 2026-11-23): a reserva
            # fica com o valor zerado que nasce da criação; a equipe preenche
            # depois pelo voucher. A observação marca "VALOR A DEFINIR".
            if com_valor:
                self._etapa("diaria", self._corrigir_valor_diaria, reserva,
                            orientacao=(f"Grave o total {reserva.dados.get('valor')} nas diárias, retire as "
                                        "Taxas de hospedagem (estacionamento) e clique em Seguir."))
            else:
                self.valor_diaria = None
            if not com_valor:
                # Com valor, a taxa já sai dentro da etapa "diaria", antes de conferir o total.
                self._etapa("taxa_estacionamento", self._remover_taxa_estacionamento_se_vinculada,
                            orientacao="Retire a taxa de estacionamento (se houver) e clique em Seguir.")
            self._etapa("observacao", self._adicionar_observacao, reserva, usou_fallback_luxo, motivo,
                        usou_fallback_twin, com_valor,
                        orientacao="Grave a observação (texto no log do terminal) e clique em Seguir.")
            self._etapa("gestor_canal", self._editar_gestor_canal, reserva,
                        orientacao=(f"Grave Localizador '{reserva.localizador_canal()}' e Canal "
                                    f"'{reserva.canal_vendas()}' no Gestor de Canal e clique em Seguir."))
            self._etapa("anexo_pdf", self._anexar_pdf_b2b_se_disponivel, reserva,
                        orientacao="Anexe o PDF do voucher (pasta data/vouchers) e clique em Seguir.")
            if config.PROMOTOR:
                self._etapa("promotor", self._adicionar_promotor,
                            orientacao=(f"Em Promotores (fim da reserva), procure '{config.PROMOTOR}', "
                                        "selecione a sugestão e clique em Seguir."))
            # Pedido de 2026-12-08: já na inserção, Canal de origem B2B e Segmento
            # Agência de Viagens/Operadoras pela empresa (a conferência relê depois).
            self._etapa("segmento_canal", self._conferir_segmento_canal,
                        orientacao=("No quadro da Empresa (lápis), ponha Canal de origem B2B e Segmento "
                                    "Agência de Viagens (Operadoras se a empresa for operadora), salve e "
                                    "clique em Seguir."))
            if fechar_aba:  # False: a conferência segue na mesma reserva aberta
                try:
                    self._fechar_aba()
                except Exception:
                    # Fechar a aba é só arrumação — a correção já foi salva.
                    log.warning("Não consegui fechar a aba ao final da correção.")
        except ReservaCancelada:
            raise
        except (ErroTemporario, ErroSistema, ErroValidacao):
            self.capturar_tela(reserva)
            raise
        except TimeoutPlaywright as erro:
            self.capturar_tela(reserva)
            raise ErroTemporario(f"Tempo esgotado aguardando o sistema: {erro}") from erro
        except ErroPlaywright as erro:
            self.capturar_tela(reserva)
            raise ErroTemporario(f"Falha do navegador: {erro}") from erro

    # --------------------------------------------- etapas acompanhadas
    def _etapa(self, nome: str, funcao, *args, pode_repetir: bool = True, pode_pular: bool = True,
               orientacao: str = "", recarregar: bool | None = None):
        """Executa uma etapa do fluxo.

        Pedido de 2026-12-10: se a etapa falha (menu que não abre, HITS
        travado, tempo esgotado), recarrega a página e repete só a etapa, até
        RECARGAS_POR_ETAPA vezes — as etapas são idempotentes (conferem o que
        já está gravado antes de gravar). `recarregar` segue `pode_repetir`:
        etapas que nunca se repetem (confirmar a criação, o cancelamento)
        também não recarregam.

        Esgotadas as recargas, no modo acompanhado a falha pausa o robô com o
        painel na página: a pessoa resolve na tela e escolhe "seguir" (a etapa
        conta como feita e devolve None) ou "repetir" (roda de novo). Tudo o
        que ela fizer fica gravado. Fora dele, o erro sobe como antes.
        """
        from playwright.sync_api import Error as ErroPlaywright

        if recarregar is None:
            recarregar = pode_repetir
        recargas = 0
        while True:
            try:
                return funcao(*args)
            except (ErroDuplicado, ErroValidacao, InterrupcaoManual):
                raise
            except (ErroTemporario, ErroSistema, ErroPlaywright) as erro:
                if recarregar and recargas < RECARGAS_POR_ETAPA and self._recarregar_pagina(nome, erro):
                    recargas += 1
                    continue
                if not self._acompanhamento.ativo:
                    raise
                self.capturar_tela(invalidar_sessao=False)
                motivo = popups.resumir_erro(erro)
                if orientacao:
                    motivo = f"{motivo}\n\nO que fazer: {orientacao}"
                decisao = self._acompanhamento.pedir(self._pagina, nome, motivo,
                                                     pode_repetir=pode_repetir, pode_pular=pode_pular)
                if decisao != REPETIR:
                    log.info("Etapa %s concluída manualmente.", nome)
                    return None

    def _recarregar_pagina(self, etapa: str, erro: BaseException) -> bool:
        """Recarrega o HITS depois de uma falha na `etapa` e volta para a
        mesma tela (pedido de 2026-12-10: "quando algum menu não abrir ou
        travar o HITS, recarregar a página e continuar de onde parou").

        Mantém a URL (a reserva aberta, a lista); a janela Anexos volta para a
        edição da reserva. Se a sessão caiu, entra de novo, escolhe o hotel e
        volta à URL. False se não deu para recarregar (navegador fechado,
        HITS fora): aí quem chamou segue com o erro original."""
        if re.search(r"(?i)has been closed|target closed", str(erro)):
            return False
        log.warning("O HITS travou na etapa %s (%s): recarrego a página e continuo de onde parou.",
                    etapa, popups.resumir_erro(erro))
        try:
            self.capturar_tela(invalidar_sessao=False)
        except Exception:  # noqa: BLE001 — a captura é só registro
            pass
        try:
            atual = self._pagina.url or ""
            destino = re.sub(r"/attachment/?(?=$|[?#])", "/edit", atual, count=1)
            if "login.hitspms.net" in destino:
                destino = ""
            if destino and destino != atual:
                self._pagina.goto(destino, wait_until="domcontentloaded", timeout=60000)
            self._pagina.reload(wait_until="domcontentloaded", timeout=60000)
            pos_login = config.SELETORES["login"]["seletor_pos_login"]
            if not self._visivel(pos_login, timeout=30000):
                # Sessão caiu ou o HITS voltou sem hotel: entra de novo e volta à tela.
                self._sessao_confirmada = False
                self._garantir_login()
                hotel = getattr(self, "_hotel_alvo", "") or ""
                if hotel and self._multi_propriedade:
                    self._hotel_atual = ""
                    self.trocar_unidade(hotel)
                if destino:
                    self._pagina.goto(destino, wait_until="domcontentloaded", timeout=60000)
                if not self._visivel(pos_login, timeout=30000):
                    return False
            self._pagina.wait_for_timeout(1500)
            log.info("Página recarregada: repetindo a etapa %s.", etapa)
            return True
        except Exception as falha:  # noqa: BLE001 — sem recarga, vale o erro original
            log.warning("Não consegui recarregar o HITS (%s).", popups.resumir_erro(falha))
            return False

    def _confirmar_login_manual(self) -> None:
        """Depois de um login feito à mão no modo acompanhado, confirma a
        sessão e a salva (não pede login de novo nas próximas reservas)."""
        if self._sessao_confirmada:
            return
        if not self._visivel(config.SELETORES["login"]["seletor_pos_login"], timeout=5000):
            raise ErroTemporario("Login não confirmado: o menu do HITS não apareceu.")
        self._contexto.storage_state(path=str(self._storage_state_path))
        self._sessao_confirmada = True

    def _entrar_na_lista(self, hotel: str) -> None:
        """Login → (conta de rede) troca de unidade → lista de reservas."""
        self._hotel_alvo = hotel
        self._etapa("login", self._garantir_login, orientacao="Faça o login e clique em Seguir.")
        self._confirmar_login_manual()
        if hotel:
            self._etapa("trocar_unidade", self.trocar_unidade, hotel,
                        orientacao=f"Selecione o hotel '{hotel}' e clique em Seguir.")
        self._etapa("lista_reservas", self._ir_para_lista_reservas,
                    orientacao="Abra menu → Reserva → Reservas e clique em Seguir.")

    def _verificar_duplicidade(self, localizador: str, hotel: str) -> list[str]:
        log.info("Pré-checagem de duplicidade no HITS (hotel=%s, localizador_canal=%s).", hotel, localizador)
        # Não pode ser pulada: sem ela não há como saber se a reserva já existe.
        vouchers = self._etapa("duplicidade", self._pesquisar_localizador_canal, localizador, pode_pular=False,
                               orientacao="Volte a tela para a lista de reservas sem filtros e clique em Repetir.")
        if not vouchers:
            log.info("Pré-checagem concluída: nenhum registro encontrado para o localizador do canal.")
        return vouchers or []

    def _so_canceladas_autorizadas(self, reserva: Reserva, vouchers: list[str]) -> bool:
        """True só se TODOS os vouchers achados foram autorizados pelo usuário
        (--refazer-sobre-cancelada) E o card de cada um mostra "Cancelada".
        Lê a reserva pela grade já filtrada e volta a ela (só leitura)."""
        autorizados = set(reserva.dados.get("refazer_sobre_canceladas") or [])
        if not autorizados or set(vouchers) - autorizados:
            return False
        seletor_cards = config.SELETORES["detalhe_apartamento"]["card"]
        for voucher in vouchers:
            self._pagina.click(config.SELETORES["busca_voucher"]["botao_editar_template"].format(voucher=voucher))
            status = ""
            for _ in range(20):
                cards = self._pagina.locator(seletor_cards)
                if cards.count():
                    status = parsear_card_apartamento(cards.first.inner_text()).get("status", "")
                    if status:
                        break
                self._pagina.wait_for_timeout(500)
            log.info("Voucher %s do mesmo localizador está '%s'.", voucher, status or "sem status lido")
            self._fechar_visualizacao_reserva()
            self._pagina.wait_for_timeout(800)
            if status.casefold() != "cancelada":
                return False
        return True

    def verificar_duplicidade(self, reserva: Reserva) -> list[str]:
        """Só leitura: abre o HITS, vai ao hotel da reserva e devolve os
        vouchers que já usam o Localizador do Canal dela (lista vazia = livre)."""
        localizador = reserva.localizador_canal()
        if not localizador:
            raise ErroValidacao("Reserva sem Localizador do Canal para pesquisar.")
        hotel = self._hotel_hits(reserva.dados.get("hotel", "")) if self._multi_propriedade else ""
        try:
            self._entrar_na_lista(hotel)
            return self._verificar_duplicidade(localizador, hotel)
        except (ErroTemporario, ErroSistema, ErroValidacao):
            self.capturar_tela(reserva)
            raise

    def obter_verificacao(self) -> dict[str, tuple[str, str, str]]:
        """Resultado da conferência acumulada durante criar_reserva/
        corrigir_reserva: campo -> (valor_email, valor_sistema, status)."""
        return dict(self._verificacao)

    # ---------------------------- cancelamento ---------------------------
    def cancelar_reserva(self, localizador: str, hotel_bruto: str, check_in: str,
                         motivo: str | None = None) -> dict:
        """Cancela no HITS a reserva do Localizador do Canal (e-mail de
        cancelamento do portal, 2026-12-08). Antes de cancelar confere que há
        UMA reserva ativa com esse localizador, no hotel do e-mail, com o
        mesmo check-in; qualquer dúvida vira ErroValidacao e nada é tocado.

        Devolve {"resultado": "cancelada" | "ja_cancelada" | "nao_encontrada",
        "voucher": str | None, "status": texto lido na lista}."""
        from playwright.sync_api import Error as ErroPlaywright

        motivo = motivo or config.MOTIVO_CANCELAMENTO
        self._cancelamento_disparado = False
        hotel = self._hotel_hits(hotel_bruto) if self._multi_propriedade else ""
        try:
            self._entrar_na_lista(hotel)
            vouchers = self._etapa(
                "localizar", self._pesquisar_localizador_canal, localizador, pode_pular=False,
                orientacao="Volte a tela para a lista de reservas sem filtros e clique em Repetir.") or []
            vouchers = sorted(set(vouchers))
            if not vouchers:
                # A pesquisa por localizador não mostra reservas Canceladas
                # (pendência 13): já cancelada ou nunca lançada no HITS.
                log.info("Localizador %s sem reserva ativa no HITS (%s): nada a cancelar.", localizador, hotel)
                return {"resultado": "nao_encontrada", "voucher": None, "status": ""}
            if len(vouchers) > 1:
                raise ErroValidacao(
                    f"O localizador {localizador} tem {len(vouchers)} reservas ativas no HITS "
                    f"({', '.join(vouchers)}): cancelamento não feito, escolha a reserva manualmente.")
            voucher = vouchers[0]
            self._etapa("filtrar_voucher", self._filtrar_lista_por_voucher, voucher, pode_pular=False,
                        orientacao=f"Filtre a lista pelo voucher {voucher} (todos os status) e clique em Repetir.")
            linhas = self._linhas_da_lista(voucher)
            ativas = [i for i, l in enumerate(linhas) if (l.get("Status") or "").strip().casefold() != "cancelada"]
            if not ativas:
                return {"resultado": "ja_cancelada", "voucher": voucher, "status": "Cancelada"}
            problemas = []
            for i in ativas:
                problemas += conferir_antes_de_cancelar(linhas[i], check_in)
            if problemas:
                raise ErroValidacao(f"Voucher {voucher} não cancelado: {'; '.join(problemas)}")
            log.info("Cancelando o voucher %s (localizador %s, %s, check-in %s, motivo %s).",
                     voucher, localizador, hotel, check_in, motivo)
            # Sem repetir: depois do clique de confirmação o cancelamento pode
            # já ter sido gravado. A leitura seguinte decide.
            self._etapa("cancelar", self._executar_cancelamento, voucher, motivo, ativas[0], pode_repetir=False,
                        orientacao=(f"Cancele o voucher {voucher} (⋮ → Cancelar → Toda a reserva → motivo "
                                    f"'{motivo}' → confirmar) e clique em Seguir; ou Cancele o teste."))
            status = self._etapa("conferir_cancelamento", self._esperar_cancelada, voucher, pode_pular=False,
                                 orientacao=f"Deixe a lista filtrada pelo voucher {voucher} e clique em Repetir.")
            return {"resultado": "cancelada", "voucher": voucher, "status": status or "Cancelada"}
        except (ErroTemporario, ErroSistema, ErroValidacao):
            self.capturar_tela(invalidar_sessao=False)
            raise
        except ErroPlaywright as erro:
            self.capturar_tela(invalidar_sessao=False)
            if self._cancelamento_disparado:
                raise ErroSistema(f"O cancelamento foi enviado, mas o resultado não se confirmou: {erro}") from erro
            raise ErroTemporario(f"Falha do navegador no cancelamento: {erro}") from erro

    def _linhas_da_lista(self, voucher: str, timeout: int = 15000) -> list[dict[str, str]]:
        """Linhas do voucher na lista de reservas já aberta: cabeçalho -> célula."""
        linhas = self._pagina.locator(config.SELETORES["conferencia"]["linha_lista"].format(voucher=voucher)).locator(
            "xpath=ancestor::div[contains(@class,'ui-grid-row')]")
        linhas.first.wait_for(state="visible", timeout=timeout)
        cabecalhos = [c.strip() for c in self._pagina.locator(".ui-grid-header-cell").all_inner_texts()]
        lidas = []
        for i in range(linhas.count()):
            celulas = [c.strip() for c in linhas.nth(i).locator(".ui-grid-cell").all_inner_texts()]
            if len(cabecalhos) != len(celulas):
                raise ErroSistema(f"A lista do HITS mudou: {len(cabecalhos)} colunas e {len(celulas)} células.")
            lidas.append(dict(zip(cabecalhos, celulas)))
        return lidas

    def _executar_cancelamento(self, voucher: str, motivo: str, indice_linha: int = 0) -> None:
        """⋮ da linha ativa → Cancelar → Toda a reserva → motivo → confirmar.
        Se o motivo não estiver na lista, fecha a janela sem cancelar."""
        cfg = config.SELETORES["cancelamento"]
        self._pagina.locator(cfg["mais_opcoes"].format(voucher=voucher)).nth(indice_linha).click()
        self._pagina.wait_for_timeout(500)
        self._pagina.locator(cfg["botao_cancelar"].format(voucher=voucher)).first.click()
        self._pagina.locator(cfg["modal"]).first.wait_for(state="visible", timeout=10000)
        self._pagina.click(cfg["toda_reserva"])
        self._pagina.wait_for_timeout(500)
        self._pagina.click(cfg["abrir_motivo"])
        opcoes = self._pagina.locator(cfg["opcoes_motivo"])
        opcoes.first.wait_for(state="visible", timeout=5000)
        textos = opcoes.all_inner_texts()
        indice = escolher_motivo_cancelamento(textos, motivo)
        if indice is None:
            self._pagina.click(cfg["fechar"])
            raise ErroSistema(f"Motivo '{motivo}' não está na lista do HITS "
                              f"({', '.join(t.strip() for t in textos if t.strip())}); nada foi cancelado.")
        opcoes.nth(indice).click()
        self._pagina.wait_for_timeout(300)
        escolhido = self._pagina.locator(cfg["motivo_escolhido"]).first.inner_text()
        if escolher_motivo_cancelamento([escolhido], motivo) is None:
            self._pagina.click(cfg["fechar"])
            raise ErroSistema(f"O motivo escolhido ficou '{escolhido.strip()}', não '{motivo}'; nada foi cancelado.")
        self._cancelamento_disparado = True
        self._pagina.click(cfg["confirmar"])
        self._pagina.wait_for_timeout(1500)

    def _esperar_cancelada(self, voucher: str, tentativas: int = 10) -> str:
        """Relê a linha até TODAS as linhas do voucher estarem Canceladas."""
        status = ""
        for tentativa in range(tentativas):
            if tentativa == 4:   # a grade pode não se atualizar sozinha
                self._filtrar_lista_por_voucher(voucher)
            try:
                linhas = self._linhas_da_lista(voucher, timeout=5000)
            except Exception:  # noqa: BLE001 — a grade está recarregando
                linhas = []
            status = ", ".join((l.get("Status") or "").strip() for l in linhas)
            if linhas and all((l.get("Status") or "").strip().casefold() == "cancelada" for l in linhas):
                log.info("Voucher %s Cancelado no HITS.", voucher)
                return "Cancelada"
            self._pagina.wait_for_timeout(1000)
        raise ErroSistema(f"Depois de confirmar o cancelamento, a lista ainda mostra o voucher {voucher} como "
                          f"'{status or 'sem linha'}'. Confira no HITS.")

    # ------------------------- conferência final ------------------------
    def conferir_reserva(self, voucher: str, reserva: Reserva,
                         observacao_esperada: str | None = None) -> dict[str, tuple[str, str, str]]:
        """Última etapa da sessão única (duplicidade → inserção → conferência):
        lê de volta o que ficou gravado e compara com o voucher. Corrige
        sozinho o que tem caminho de edição conhecido — arrumação (lápis da
        governança), anexo do PDF e observação B2B (lápis do cartão). O anexo do voucher é sempre conferido;
        sem PDF guardado para reanexar, ausência é divergência. Devolve campo -> (esperado, gravado,
        "correto"|"corrigido"|"divergente"|"nao_aplicavel").

        Com a reserva ainda aberta (logo depois de corrigir_reserva com
        fechar_aba=False) não faz login, troca de hotel nem pesquisa.

        `observacao_esperada`: para conferir numa sessão que não criou a
        reserva (conferência avulsa), o texto que deve estar na observação;
        sem ele, vale o que esta sessão gravou."""
        from playwright.sync_api import Error as ErroPlaywright

        resultado: dict[str, tuple[str, str, str]] = {}
        try:
            # O anexo do PDF (último passo da correção) deixa a janela Anexos
            # aberta, e com ela a URL vira .../<voucher>/attachment (achado ao
            # vivo em 2026-12-03): fecha antes de conferir se a reserva está aberta.
            self._fechar_janela_anexos()
            if not re.search(rf"reservations/{re.escape(voucher)}/edit", self._pagina.url or ""):
                hotel = self._hotel_hits(reserva.dados.get("hotel", "")) if self._multi_propriedade else ""
                self._status_ativo = ""
                self._abrir_reserva_conferida(voucher, hotel)
                # Pedido de 2026-12-09: reserva Realizada (check-in já
                # processado) não é conferida nem corrigida.
                if self._status_ativo.casefold() == STATUS_REALIZADA.casefold():
                    log.info("Voucher %s Realizada no HITS: não confiro.", voucher)
                    self._fechar_aba_se_existir()
                    raise ReservaRealizada(f"A reserva {voucher} já está Realizada no HITS (check-in "
                                           "efetuado): não foi conferida.")
            resultado["observacao"] = self._conferir_observacao(observacao_esperada, reserva)
            resultado["anexo_pdf"] = self._conferir_anexo(reserva)
            if config.PROMOTOR:
                resultado["promotor"] = self._conferir_promotor()
            resultado.update(self._conferir_segmento_canal())
            if reserva.dados.get("arrumacao"):
                resultado["arrumacao"] = self._conferir_arrumacao(list(reserva.dados["arrumacao"]))
            resultado.update(conferir_linha_lista(
                self._ler_linha_lista(voucher), reserva.dados, self.categoria_codigo or ""))
            self._fechar_aba_se_existir()
        except (ReservaCancelada, ReservaRealizada):
            raise
        except ErroTemporario as erro:
            self.capturar_tela(reserva, invalidar_sessao=False)
            # Pedido de 2026-12-10: a nova tentativa (com_retry) começa numa
            # página recarregada, não na tela travada.
            self._recarregar_pagina("conferência", erro)
            raise
        except (ErroSistema, ErroValidacao):
            self.capturar_tela(reserva, invalidar_sessao=False)
            raise
        except ErroPlaywright as erro:  # inclui TimeoutError
            self.capturar_tela(reserva, invalidar_sessao=False)
            self._recarregar_pagina("conferência", erro)
            raise ErroTemporario(f"Falha do navegador na conferência: {erro}") from erro
        for campo, (esperado, gravado, status) in resultado.items():
            nivel = logging.WARNING if status == "divergente" else logging.INFO
            log.log(nivel, "Conferência %-11s %-10s voucher=%r HITS=%r", campo, status,
                    esperado.replace("\n", " / "), gravado.replace("\n", " / "))
        return resultado

    @staticmethod
    def _pdf_b2b_disponivel(reserva: Reserva) -> bool:
        try:
            return reserva.arquivo_pdf_b2b() is not None
        except (OSError, ValueError):
            return False

    def _conferir_observacao(self, esperado_externo: str | None = None,
                             reserva: Reserva | None = None) -> tuple[str, str, str]:
        esperado = self._observacao_gravada or esperado_externo
        if not esperado:
            # Retomada em outra execução: o texto não foi montado nesta sessão.
            return ("", "", "nao_aplicavel")
        cfg = config.SELETORES["observacoes"]
        alvo = normalizar_espacos(esperado)
        textos: list[str] = []
        for _ in range(10):  # os cartões carregam depois do cabeçalho
            textos = self._pagina.locator(f"{cfg['cartao']} {cfg['cartao_texto']}").all_inner_texts()
            if any(alvo in normalizar_espacos(t) for t in textos):
                return (esperado, esperado, "correto")
            self._pagina.wait_for_timeout(500)
        gravado = " | ".join(textos)[:300] or "(sem observação)"
        # Pedido de 2026-12-09: a conferência corrige a observação errada.
        # Só no modelo B2B, que tem o bloco do robô reconhecível.
        if reserva is not None and reserva.dados.get("observacao_hits"):
            if self._corrigir_observacao(esperado, reserva):
                return (esperado, gravado, "corrigido")
        return (esperado, gravado, "divergente")

    def _corrigir_observacao(self, esperado: str, reserva: Reserva) -> bool:
        """Troca o bloco do robô no cartão com a marca "B2B (localizador)"
        pelo texto `esperado`, mantendo o que a equipe escreveu depois.

        Pedido de 2026-12-10: a conferência altera a observação existente,
        nunca grava outra ao lado. Sem cartão com a marca mas com outras
        observações, não mexe e devolve False (fica divergente para a equipe
        ver); só grava uma nova se a reserva não tem observação nenhuma."""
        cfg = config.SELETORES["observacoes"]
        marca = next((linha for linha in esperado.split("\n")
                      if reserva.localizador_canal() and reserva.localizador_canal() in linha), "")
        cartoes = self._pagina.locator(cfg["cartao"])
        cartao = None
        if marca:
            for indice in range(cartoes.count()):
                texto = cartoes.nth(indice).locator(cfg["cartao_texto"]).first.inner_text()
                if observacao_corrigida(texto, esperado, marca) is not None:
                    cartao = cartoes.nth(indice)
                    break
        if cartao is None and cartoes.count():
            log.warning("Conferência: a reserva já tem observação, mas nenhuma com %r; não gravo outra "
                        "(fica divergente para conferir à mão).", marca or reserva.localizador_canal())
            return False
        if cartao is None:
            log.info("Conferência: reserva sem observação nenhuma; gravo a do robô.")
            self._pagina.click(cfg["botao_adicionar"])
            self._selecionar(cfg["tipo_select"], cfg["tipo_label_observacao_recepcao"])
            self._pagina.fill(cfg["texto"], esperado)
            novo = esperado
        else:
            cartao.locator(cfg["cartao_botao_editar"]).click()
            campo = self._pagina.locator(cfg["texto"])
            campo.wait_for(state="visible", timeout=10000)
            novo = observacao_corrigida(campo.input_value(), esperado, marca)
            if novo is None:
                self._pagina.keyboard.press("Escape")
                raise ErroSistema("A observação mudou enquanto eu abria — confira no HITS e tente de novo.")
            log.info("Conferência: corrigindo a observação para:\n%s", novo)
            campo.fill(novo)
        self._pagina.click(cfg["botao_confirmar"])
        ultima = next(linha for linha in reversed(novo.split("\n")) if linha.strip())
        self._esperar_observacao(cfg, esperado, ultima)
        return True

    # ------------------------------------------------------------ promotor
    def _promotores_gravados(self) -> list[str]:
        cfg = config.SELETORES["promotores"]
        return [normalizar_espacos(t).upper() for t in self._pagina.locator(cfg["nome_gravado"]).all_inner_texts()
                if t.strip()]

    def _promotores_carregados(self, tentativas: int = 6) -> list[str]:
        """Promotores gravados, esperando a seção carregar: os cartões chegam
        depois do resto da reserva, e ler cedo demais dava "sem promotor"."""
        gravados: list[str] = []
        for tentativa in range(tentativas):
            gravados = self._promotores_gravados()
            if gravados:
                break
            if tentativa < tentativas - 1:
                self._pagina.wait_for_timeout(500)
        return gravados

    def _adicionar_promotor(self) -> None:
        """Põe o Promotor de Vendas config.PROMOTOR na reserva aberta (pedido
        de 2026-12-07: toda reserva inserida pelo robô leva "PILOTO TESTE").
        Idempotente: com o promotor já gravado, não faz nada. Escolher a
        sugestão grava na hora; confirma relendo os cartões."""
        nome = config.PROMOTOR
        if not nome:
            return
        # A tela de Anexos pode ter ficado aberta (anexo que pediu intervenção e
        # a pessoa clicou em Seguir, ou um Repetir): cobre o campo Promotores.
        self._fechar_janela_anexos()
        # Pedido de 2026-12-09: com qualquer promotor já gravado, não põe outro.
        if self._promotores_carregados():
            return
        cfg = config.SELETORES["promotores"]
        campo = self._pagina.locator(cfg["campo"])
        campo.scroll_into_view_if_needed()
        campo.click()
        campo.fill("")
        campo.type(nome, delay=40)
        # Só a sugestão com esse nome exato (cada item traz o nome e a comissão, "0%").
        sugestao = self._pagina.locator(cfg["sugestao"]).filter(
            has_text=re.compile(rf"^\s*{re.escape(nome)}(?![A-Za-zÀ-ÿ])", re.IGNORECASE)).first
        try:
            sugestao.wait_for(state="visible", timeout=10000)
        except Exception as erro:
            raise ErroSistema(f"O promotor '{nome}' não apareceu na busca de Promotores.") from erro
        sugestao.click()
        for _ in range(16):
            if nome.upper() in self._promotores_gravados():
                log.info("Promotor '%s' gravado na reserva.", nome)
                return
            self._pagina.wait_for_timeout(500)
        raise ErroSistema(f"Selecionei o promotor '{nome}', mas ele não apareceu gravado na reserva.")

    def _conferir_promotor(self) -> tuple[str, str, str]:
        """Promotor na reserva aberta; se não houver nenhum, põe e relê.
        Qualquer promotor já gravado vale (pedido de 2026-12-09)."""
        nome = config.PROMOTOR
        self._fechar_janela_anexos()
        gravados = self._promotores_carregados()
        if gravados:
            return (nome, " | ".join(gravados), "correto")
        try:
            self._adicionar_promotor()
        except ErroSistema as erro:
            log.warning("Promotor ausente e não consegui pôr: %s", erro)
        depois = self._promotores_carregados()
        if nome.upper() in depois:
            return (nome, nome, "corrigido")
        return (nome, " | ".join(depois) or "(sem promotor)", "divergente")

    # ---------------------------------------- segmento e canal de origem
    def _valor_rm(self, campo: str) -> str:
        cfg = config.SELETORES["segmento_canal"]
        return normalizar_espacos(
            self._pagina.locator(cfg[campo]).locator(cfg["valor"]).first.inner_text())

    def _conferir_segmento_canal(self) -> dict[str, tuple[str, str, str]]:
        """Segmento e Canal de origem no quadro da Empresa (pedido de
        2026-12-08): Canal de origem sempre B2B; Segmento Operadoras quando o
        nome da empresa traz OPERADORA, senão Agência de Viagens (ver
        regras.segmento_esperado). O que estiver errado é corrigido pelo
        lápis do quadro e relido."""
        empresa, esperados = self._segmento_canal_esperados()
        lidos = {campo: self._valor_rm(campo) for campo in esperados}
        errados = {campo: alvo for campo, alvo in esperados.items()
                   if alvo and not opcao_rm_confere(lidos[campo], alvo)}
        if errados:
            log.warning("No quadro da Empresa (%s): %s. Corrigindo.", empresa or "sem empresa", "; ".join(
                f"{campo} gravado {lidos[campo]!r}, esperado {alvo!r}" for campo, alvo in errados.items()))
            try:
                self._corrigir_segmento_canal(errados)
            except (ErroSistema, ErroTemporario) as erro:
                log.warning("Não consegui corrigir Segmento/Canal de origem: %s", erro)
            depois = {campo: self._valor_rm(campo) for campo in esperados}
        else:
            depois = lidos
        resultado = {}
        for campo, alvo in esperados.items():
            if not alvo:  # sem empresa não há como decidir entre agência e operadora
                resultado[campo] = ("Agência de Viagens ou Operadoras",
                                    f"{depois[campo] or '(vazio)'} (reserva sem empresa)", "divergente")
            elif not opcao_rm_confere(depois[campo], alvo):
                resultado[campo] = (alvo, depois[campo] or "(vazio)", "divergente")
            else:
                resultado[campo] = (alvo, depois[campo], "corrigido" if campo in errados else "correto")
        return resultado

    def _segmento_canal_esperados(self) -> tuple[str, dict[str, str]]:
        """(empresa, campo -> valor esperado) pelo campo Empresa da tela.
        Sem empresa (ou "Particular"), o segmento fica sem valor esperado."""
        cfg = config.SELETORES["segmento_canal"]
        empresa = nome_empresa_hits(self._pagina.locator(cfg["empresa"]).first.input_value())
        if normalizar_nome_hotel(empresa).startswith("particular"):
            empresa = ""
        return empresa, {"segmento": segmento_esperado(empresa) if empresa else "",
                         "canal_origem": CANAL_ORIGEM_B2B}

    def _escolher_rm(self, campo: str, alvo: str) -> None:
        """Abre a lista `campo` (segmento/canal_origem) e escolhe `alvo`;
        confere o que ficou escolhido."""
        cfg = config.SELETORES["segmento_canal"]
        caixa = self._pagina.locator(cfg[campo])
        caixa.locator(cfg["abrir"]).first.click()
        self._pagina.wait_for_timeout(300)
        opcoes = caixa.locator(cfg["opcoes"])
        textos = opcoes.all_inner_texts()
        indice = escolher_opcao_rm(textos, alvo)
        if indice is None:
            raise ErroSistema(f"'{alvo}' não está entre as opções de {campo} "
                              f"({', '.join(t.strip() for t in textos if t.strip())}).")
        opcoes.nth(indice).click()
        self._pagina.wait_for_timeout(300)
        if not opcao_rm_confere(self._valor_rm(campo), alvo):
            raise ErroSistema(f"Escolhi '{alvo}' em {campo}, mas ficou '{self._valor_rm(campo)}'.")

    def _preencher_segmento_canal(self) -> None:
        """No formulário de nova reserva, depois da Empresa (que faz o HITS
        trocar o segmento pelo cadastro dela) e antes de buscar o quarto: as
        listas já estão liberadas, sem lápis (mapeado ao vivo em 2026-12-08)."""
        empresa, esperados = self._segmento_canal_esperados()
        for campo, alvo in esperados.items():
            if not alvo:
                log.warning("Sem empresa associada: Segmento fica para a conferência.")
                continue
            atual = self._valor_rm(campo)
            if opcao_rm_confere(atual, alvo):
                continue
            self._escolher_rm(campo, alvo)
            log.info("%s: %r -> %s (empresa %s).", campo, atual, alvo, empresa or "-")

    def _corrigir_segmento_canal(self, alvos: dict[str, str]) -> None:
        """Lápis do quadro da Empresa → escolhe cada valor → Salvar. Se uma
        opção não existir ou não ficar escolhida, sai pelo Cancelar sem gravar."""
        cfg = config.SELETORES["segmento_canal"]
        lapis = self._pagina.locator(cfg["editar"])
        lapis.scroll_into_view_if_needed()
        lapis.click()
        self._pagina.locator(cfg["salvar"]).wait_for(state="visible", timeout=10000)
        try:
            for campo, alvo in alvos.items():
                self._escolher_rm(campo, alvo)
        except Exception:
            self._pagina.click(cfg["cancelar"])
            self._pagina.wait_for_timeout(500)
            raise
        self._pagina.click(cfg["salvar"])
        self._pagina.locator(cfg["salvar"]).wait_for(state="hidden", timeout=15000)
        self._pagina.wait_for_timeout(1500)
        log.info("Segmento/Canal de origem salvos: %s.", ", ".join(f"{c}={a}" for c, a in alvos.items()))

    def _conferir_anexo(self, reserva: Reserva) -> tuple[str, str, str]:
        """O voucher está nos Anexos da reserva? Procura o nome que o robô usa
        (B2B_<localizador>_voucher.pdf); se faltar e houver PDF guardado,
        anexa de novo. Um PDF com outro nome (anexado à mão) é citado, mas
        conta como divergência: a conferência não sabe se é o voucher."""
        nome = self._nome_upload_pdf(reserva.localizador_canal())
        presente, outros = self._ler_anexos(nome)
        if presente:
            return (nome, nome, "correto")
        if self._pdf_b2b_disponivel(reserva):
            log.warning("O PDF do voucher não está nos anexos da reserva: anexando de novo.")
            self._anexar_pdf_b2b_se_disponivel(reserva)
            self._fechar_janela_anexos()
            presente, outros = self._ler_anexos(nome)
            return (nome, nome if presente else self._anexo_ausente(outros), "corrigido" if presente else "divergente")
        log.warning("O voucher não está anexado à reserva e não há PDF guardado para anexar.")
        return (nome, self._anexo_ausente(outros, sem_pdf=True), "divergente")

    @staticmethod
    def _anexo_ausente(outros: list[str], sem_pdf: bool = False) -> str:
        texto = "(ausente" + ("; sem PDF guardado para anexar" if sem_pdf else "")
        return texto + (f"; outro anexo: {', '.join(outros)})" if outros else ")")

    def _ler_anexos(self, nome: str) -> tuple[bool, list[str]]:
        """Abre a janela Anexos: (o voucher está lá?, outros PDFs listados)."""
        self._pagina.click(config.SELETORES["anexos_reserva"]["botao_abrir"])
        texto = ""
        for _ in range(10):
            texto = self._pagina.locator("body").inner_text()
            if nome in texto:
                self._fechar_janela_anexos()
                return True, []
            self._pagina.wait_for_timeout(300)
        self._fechar_janela_anexos()
        outros = sorted({n for n in re.findall(r"[\w.-]+\.pdf", texto, flags=re.IGNORECASE) if n != nome})
        return False, outros[:3]

    def _fechar_janela_anexos(self) -> None:
        """Fecha a janela Anexos e volta a tela para a reserva. Aberta, ela
        cobre a reserva e a URL fica .../<voucher>/attachment: o passo seguinte
        (promotor, segmento) não acha os campos (achado em 2026-12-08)."""
        botao = config.SELETORES["anexos_reserva"]["botao_fechar"]
        if self._visivel(botao, timeout=1000):
            try:
                self._pagina.click(botao, timeout=3000)
            except Exception:
                self._pagina.keyboard.press("Escape")
            self._pagina.wait_for_timeout(500)
        if self._visivel(botao, timeout=300):
            self._pagina.keyboard.press("Escape")
            self._pagina.wait_for_timeout(500)
        url = self._pagina.url or ""
        if re.search(r"/attachment/?(?:[?#].*)?$", url):
            # A janela sumiu mas a rota ficou: volta para a edição da reserva.
            self._pagina.goto(re.sub(r"/attachment/?(?=$|[?#])", "/edit", url, count=1))
            self._pagina.wait_for_load_state("domcontentloaded")
            self._pagina.wait_for_timeout(800)
        if self._visivel(botao, timeout=300):
            raise ErroSistema("A janela Anexos do HITS não fechou depois do anexo do voucher.")

    def _conferir_arrumacao(self, desejadas: list[str]) -> tuple[str, str, str]:
        """Caminho indicado pelo usuário em 2026-12-03: "Observação de
        governança e do apartamento" → Ações → lápis."""
        cfg = config.SELETORES["conferencia"]
        select = self._abrir_modal_arrumacao()
        atual = self._opcao_selecionada(select)
        if arrumacao_confere(atual, desejadas):
            self._pagina.click(cfg["cancelar_arrumacao"])
            self._pagina.wait_for_timeout(500)
            return (desejadas[0], atual, "correto")
        opcoes = select.locator("option").all_inner_texts()
        try:
            indice = escolher_opcao_arrumacao(opcoes, desejadas)
        except ErroTemporario:
            self._pagina.click(cfg["cancelar_arrumacao"])
            return (desejadas[0], f"{atual} (sem {'/'.join(desejadas)} nesta categoria)", "divergente")
        log.warning("Arrumação gravada %r, o voucher pede %s: corrigindo para %s.",
                    atual, "/".join(desejadas), opcoes[indice].strip())
        select.select_option(index=indice)
        self._pagina.wait_for_timeout(300)
        self._pagina.click(cfg["salvar_arrumacao"])
        self._pagina.locator(cfg["salvar_arrumacao"]).wait_for(state="hidden", timeout=15000)
        self._pagina.wait_for_timeout(1500)
        depois = self._opcao_selecionada(self._abrir_modal_arrumacao())  # relê o que ficou gravado
        self._pagina.click(cfg["cancelar_arrumacao"])
        self._pagina.wait_for_timeout(500)
        return (desejadas[0], depois, "corrigido" if arrumacao_confere(depois, desejadas) else "divergente")

    def _abrir_modal_arrumacao(self):
        cfg = config.SELETORES["conferencia"]
        lapis = self._pagina.locator(cfg["lapis_arrumacao"]).first
        if not lapis.is_visible():  # o botão de quartos alterna: só clica se recolhido
            self._pagina.click(cfg["botao_quartos"])
            lapis.wait_for(state="visible", timeout=10000)
        lapis.click()
        select = self._pagina.locator(cfg["select_arrumacao"]).first
        select.wait_for(state="visible", timeout=10000)
        self._pagina.wait_for_timeout(500)  # o modal preenche o select logo depois de abrir
        return select

    @staticmethod
    def _opcao_selecionada(select) -> str:
        return (select.evaluate("e => (e.options[e.selectedIndex] || {}).text || ''") or "").strip()

    def _ler_linha_lista(self, voucher: str) -> dict[str, str]:
        """Fecha a edição (sem gravar nada) e lê a linha da reserva na lista:
        cabeçalho da coluna -> texto da célula."""
        cfg = config.SELETORES["conferencia"]
        self._pagina.click(cfg["fechar_edicao"])
        linhas = self._pagina.locator(cfg["linha_lista"].format(voucher=voucher)).locator(
            "xpath=ancestor::div[contains(@class,'ui-grid-row')]")
        try:
            linhas.first.wait_for(state="visible", timeout=5000)
        except Exception:  # noqa: BLE001 — a lista por trás pode estar com outro filtro
            self._abrir_voucher_na_sessao(voucher)
            self._pagina.click(cfg["fechar_edicao"])
            linhas.first.wait_for(state="visible", timeout=15000)
        cabecalhos = [c.strip() for c in self._pagina.locator(".ui-grid-header-cell").all_inner_texts()]
        lidas = []
        for i in range(linhas.count()):
            celulas = [c.strip() for c in linhas.nth(i).locator(".ui-grid-cell").all_inner_texts()]
            if len(cabecalhos) != len(celulas):
                raise ErroSistema(f"A lista do HITS mudou: {len(cabecalhos)} colunas e {len(celulas)} células.")
            lidas.append(dict(zip(cabecalhos, celulas)))
        return escolher_linha_ativa(lidas)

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
        cfg = config.SELETORES["login"]
        self._hotel_atual = ""  # a página recarrega sem hotel escolhido
        self._pagina.goto(config.SISTEMA_URL)
        if self._sessao_salva_valida(cfg):
            self._sessao_confirmada = True
            self._dispensar_popup_userguiding()
            return  # a sessão salva ainda é válida
        # Achado ao vivo em 2026-12-08: com a sessão salva ainda válida, o HITS
        # pode abrir direto na escolha de hotel (#/login, cartões
        # .card-property), sem passar pelo SSO. Não há usuário/senha a digitar
        # ali: o login ficava esperando o campo de e-mail até estourar o tempo.
        if "#/login" in (self._pagina.url or "") and self._visivel(".card-property", timeout=5000):
            log.info("Sessão salva válida, parada na escolha de hotel: escolhendo o hotel.")
            if self._pos_login_confirmado(cfg):
                self._sessao_confirmada = True
                self._dispensar_popup_userguiding()
                return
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

    def _na_tela_de_login(self) -> bool:
        """Página de credenciais (login.hitspms.net) ou rota #/login do HITS
        (onde também fica a escolha de hotel "Select brand")."""
        url = self._pagina.url or ""
        return "login.hitspms.net" in url or "#/login" in url

    def _na_escolha_de_hotel(self) -> bool:
        """Tela "Select brand" logo após o login: cartões .card-property
        sem o menu do HITS (achado ao vivo em 2026-12-03, url #/login)."""
        return "#/login" in (self._pagina.url or "") and self._visivel(".card-property", timeout=500)

    def _sessao_salva_valida(self, cfg: dict) -> bool:
        """Achado ao vivo em 2026-12-03: com storage_state vencido, o menu do
        HITS aparece por um instante e só então o SPA redireciona para
        login.hitspms.net — um único "menu visível" dava falso positivo e o
        robô seguia deslogado. Exige o menu visível, a URL fora do login, e
        que os dois continuem assim depois da página assentar."""
        if not self._visivel(cfg["seletor_pos_login"], timeout=3000):
            return False
        try:
            self._pagina.wait_for_load_state("networkidle", timeout=5000)
        except Exception:  # noqa: BLE001 — o HITS mantém conexões abertas; basta a espera
            pass
        self._pagina.wait_for_timeout(1500)
        return not self._na_tela_de_login() and self._visivel(cfg["seletor_pos_login"], timeout=1000)

    def _submeter_login(self, cfg: dict) -> None:
        # Os seletores são listas ("a, b, c"): usa o primeiro visível.
        # Confirmado ao vivo em 2026-12-03: #Email, #Password e o botão
        # submit "Login" em login.hitspms.net.
        if "login.hitspms.net" not in (self._pagina.url or ""):
            try:  # o SPA leva um instante para redirecionar ao SSO
                self._pagina.wait_for_url("**login.hitspms.net/**", timeout=10000)
            except Exception:  # noqa: BLE001 — o fill abaixo espera o campo de qualquer forma
                pass
        usuario = self._pagina.locator(cfg["seletor_usuario"]).locator("visible=true").first
        senha = self._pagina.locator(cfg["seletor_senha"]).locator("visible=true").first
        usuario.fill(self._usuario)
        senha.fill(self._senha)
        botao = self._pagina.locator(cfg["seletor_botao"]).locator("visible=true")
        if botao.count():
            botao.first.click()
        else:
            senha.press("Enter")

    def _pos_login_confirmado(self, cfg: dict) -> bool:
        # Contas com acesso a mais de um hotel (ex.: REDE_SISTEMA_USUARIO)
        # caem numa tela "Select brand" (escolher propriedade) logo após o
        # login — mesmo achado ao vivo em 2026-08-05 já tratado em
        # SistemaOcupacao.garantir_login. A conta de 1 hotel só não passa
        # por isso, por isso esse bloco só roda com multi_propriedade=True
        # (não adiciona nenhuma espera ao caminho padrão da inserção).
        timeout_pos_login = config.TIMEOUT_PADRAO_MS
        if self._multi_propriedade:
            if self._visivel(".card-property", timeout=20000):
                self._pagina.wait_for_timeout(800)
                # Já entra no hotel da reserva (se conhecido) em vez do
                # primeiro cartão — poupa uma troca de unidade logo depois.
                alvo = self._hotel_alvo and normalizar_nome_hotel(self._hotel_alvo)
                if not (alvo and self._clicar_cartao_hotel(alvo, tentativas=8)):
                    self._pagina.locator(".card-property").first.click()
            timeout_pos_login = max(config.TIMEOUT_PADRAO_MS, 30000)
        return self._visivel(cfg["seletor_pos_login"], timeout=timeout_pos_login)

    def _hotel_hits(self, hotel_bruto: str) -> str:
        """Grafia exata de hoteis_rede.yaml para o hotel lido do voucher (ver
        regras.resolver_hotel: sem correspondência, ErroValidacao)."""
        return resolver_hotel(hotel_bruto, config.HOTEIS_REDE)

    def trocar_unidade(self, nome_hotel_hits: str) -> None:
        """Troca a propriedade/unidade selecionada no HITS pra
        `nome_hotel_hits` (grafia exata de hoteis_rede.yaml)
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
        nome_busca = re.sub(r"(?i)^tri hotel\s*&?\s*", "", nome_hotel_hits).strip() or nome_hotel_hits
        # _normalizar_nome_hotel (usada também por _hotel_hits) ignora acento
        # além de espaço/maiúscula — achado ao vivo em 2026-09-12: o cadastro
        # do hotel no HITS pode ganhar ou perder acento sem aviso, quebrando
        # uma comparação exata.
        alvo = normalizar_nome_hotel(nome_hotel_hits)
        self._hotel_alvo = nome_hotel_hits
        try:
            # Achados ao vivo em 2026-12-03 (intervenções gravadas): a sessão
            # pode cair para login.hitspms.net, e logo após o login o HITS
            # para na escolha de hotel (#/login), onde não existe .my-hotels.
            if "login.hitspms.net" in (self._pagina.url or ""):
                log.info("Sessão caiu para a tela de login: entrando de novo.")
                self._sessao_confirmada = False
                self._garantir_login()
            if self._hotel_atual == alvo and self._visivel(
                    config.SELETORES["login"]["seletor_pos_login"], timeout=1000):
                log.info("Já estou no hotel %s: sem troca.", nome_hotel_hits)
                return
            if self._na_escolha_de_hotel():
                if not self._clicar_cartao_hotel(alvo):
                    raise ErroTemporario(f"Não achei o cartão do hotel {nome_hotel_hits!r} na escolha de hotel.")
            elif not self._hotel_atual:
                # Medido ao vivo em 2026-12-03: com a sessão salva o HITS abre
                # #/home em branco, sem hotel; ali o modal "Meus hotéis" não
                # abre e as tentativas gastavam ~28 s antes do plano B
                # (escolha de hotel em #/login), que leva ~1 s. Vai direto.
                if not self._escolher_hotel_pela_tela_inicial(alvo):
                    raise ErroTemporario(f"Não achei o cartão do hotel {nome_hotel_hits!r} na escolha de hotel.")
            else:
                try:
                    if self._abrir_modal_hoteis():
                        self._pagina.fill("#modalMyBrandSearchFor", nome_busca)
                        self._pagina.wait_for_timeout(1200)
                    trocou = self._clicar_cartao_hotel(alvo)
                except ErroTemporario as erro:
                    log.info("Modal de hotéis indisponível (%s): voltando à escolha de hotel.", erro)
                    trocou = self._escolher_hotel_pela_tela_inicial(alvo)
                if not trocou:
                    raise ErroTemporario(f"Não achei o cartão do hotel {nome_hotel_hits!r} pra trocar de unidade.")
            if not self._visivel(config.SELETORES["login"]["seletor_pos_login"], timeout=30000):
                raise ErroTemporario(f"Cliquei em {nome_hotel_hits!r}, mas o menu do HITS não apareceu.")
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

    def _escolher_hotel_pela_tela_inicial(self, alvo_normalizado: str) -> bool:
        """Plano B da troca de hotel. Achado ao vivo em 2026-12-03: com a
        sessão salva o HITS abre #/home sem hotel escolhido (o storage_state
        guarda cookies, não o hotel da aba) e .my-hotels não abre o modal.
        A tela de escolha (#/login, cartões .card-property) funcionou no
        mesmo dia; se a sessão tiver caído, refaz o login, que já entra no
        hotel de self._hotel_alvo."""
        base = config.SISTEMA_URL.split("#", 1)[0].rstrip("/")
        self._pagina.goto(f"{base}/#/login")
        try:
            self._pagina.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        if self._na_tela_de_login() and not self._visivel(".card-property", timeout=8000):
            if "login.hitspms.net" in (self._pagina.url or ""):
                self._sessao_confirmada = False
                self._garantir_login()
                return True
        if self._visivel(".card-property", timeout=8000):
            return self._clicar_cartao_hotel(alvo_normalizado)
        return False

    def _abrir_modal_hoteis(self, tentativas: int = 2) -> bool:
        """Abre o modal "Meus hotéis". Achado ao vivo em 2026-12-03 (voucher
        de teste): com sessão salva válida, o clique em .my-hotels logo após
        abrir #/home não abria nada (cabeçalho ainda carregando) e o fill
        esperava 15 s em vão. Agora espera a página assentar e clica de novo
        até o campo de busca aparecer. Devolve False se o modal abriu sem o
        campo de busca mas com cartões (o clique no cartão não depende dele)."""
        try:
            self._pagina.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        for _ in range(tentativas):
            try:
                botao = self._pagina.locator(".my-hotels:visible").first
                botao.wait_for(state="visible", timeout=15000)
                botao.click()
            except Exception as erro:
                raise ErroTemporario(f"Controle .my-hotels indisponível: {erro}") from erro
            if self._visivel("#modalMyBrandSearchFor", timeout=5000):
                return True
            if self._pagina.locator(".card-property:visible").count():
                return False
            self._pagina.wait_for_timeout(2000)
        raise ErroTemporario("O modal de hotéis não abriu depois de clicar em .my-hotels.")

    def _clicar_cartao_hotel(self, alvo_normalizado: str, tentativas: int = 40) -> bool:
        """Clica no cartão .card-property cujo id (ex.: "TRI HOTEL SMART
        CHAPECÓ") corresponde ao hotel, ignorando acento/espaço/maiúscula.
        Serve à escolha de hotel pós-login e ao modal "Meus hotéis"."""
        for _ in range(tentativas):
            for cartao in self._pagina.locator(".card-property").all():
                if cartao.is_visible() and normalizar_nome_hotel(cartao.get_attribute("id") or "") == alvo_normalizado:
                    cartao.click()
                    self._hotel_atual = alvo_normalizado
                    return True
            self._pagina.wait_for_timeout(250)
        return False

    def _ir_para_lista_reservas(self) -> None:
        # Reabrir menu > Reserva > Reservas com uma aba "reservas" já aberta
        # (de uma tentativa anterior, com formulário em andamento) apenas
        # refoca essa aba em vez de abrir a listagem — fecha primeiro pra
        # garantir estado limpo (confirmado pelo usuário em 2026-07-25).
        self._fechar_menu_se_aberto()
        self._fechar_aba_se_existir()
        cfg = config.SELETORES["navegacao"]
        # _clicar_texto_visivel já repete até o item aparecer; as esperas
        # fixas de 2 s antes dele eram tempo morto (medido em 2026-12-03).
        self._pagina.click(cfg["seletor_menu"])
        self._pagina.wait_for_timeout(500)
        # Achado ao vivo em 2026-12-03: o clique em "Reserva" às vezes não
        # expande o submenu (menu ainda animando). Clica de novo em vez de
        # esperar mais: a 2ª tentativa recolhe, a 3ª expande outra vez.
        for _ in range(3):
            if not self._clicar_texto_visivel(cfg["texto_submenu_reserva"]):
                raise ErroTemporario(f"Não encontrei '{cfg['texto_submenu_reserva']}' visível no menu.")
            self._pagina.wait_for_timeout(500)
            if self._clicar_texto_visivel(cfg["texto_item_reservas"], tentativas=8):
                break
        else:
            raise ErroTemporario(f"Não encontrei '{cfg['texto_item_reservas']}' visível no submenu.")
        self._pagina.wait_for_timeout(800)

    def _fechar_menu_se_aberto(self) -> None:
        """Menu lateral aberto (de uma tentativa que falhou no meio) cobre a
        página com .overlay-nav, que intercepta qualquer clique — inclusive o
        de fechar abas (achado ao vivo em 2026-12-03)."""
        overlay = self._pagina.locator(".overlay-nav:visible")
        if overlay.count():
            try:
                overlay.first.click(timeout=2000)
            except Exception:  # noqa: BLE001
                self._pagina.keyboard.press("Escape")
            self._pagina.wait_for_timeout(500)

    def _abrir_filtro_status(self, cfg: dict) -> None:
        """Abre o chip "Status (...)" da lista de reservas. Achado ao vivo em
        2026-12-03: o HITS guarda os filtros da última busca, e depois de
        uma conferência a lista abria só com o filtro de voucher, sem o chip
        de Status — "Restaurar" volta aos filtros padrão."""
        padrao = re.compile(r"^" + re.escape(cfg["texto_filtro_status"].split(" (")[0]) + r" \(")
        for restaurado in (False, True):
            if (self._clicar_texto_visivel(cfg["texto_filtro_status"], tentativas=12)
                    or self._clicar_texto_visivel(padrao, tentativas=4)):
                return
            if restaurado:
                break
            log.info("Lista de reservas sem o filtro de Status (filtros de outra busca): restaurando os padrões.")
            if not self._clicar_texto_visivel(cfg["texto_restaurar_filtros"], tentativas=4):
                break
            self._pagina.wait_for_timeout(1500)
        raise ErroTemporario(f"Não encontrei o filtro '{cfg['texto_filtro_status']}' visível.")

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
        cfg = config.SELETORES["busca_voucher"]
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
        self._abrir_filtro_status(cfg)
        self._pagina.wait_for_timeout(500)
        self._pagina.click(cfg["filtro_selecionar_todos"])
        self._pagina.wait_for_timeout(300)
        self._pagina.click(cfg["filtro_aplicar"])
        self._pagina.wait_for_timeout(1000)
        self._clicar_texto_visivel(cfg["texto_botao_remover_chip"])
        self._pagina.wait_for_timeout(500)

        cfg_loc = config.SELETORES["busca_localizador_canal"]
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
        if len(set(vouchers)) > MAX_VOUCHERS_POR_LOCALIZADOR:
            # Um localizador de canal tem 1 reserva (2-3 com recriações). Dezenas
            # = o filtro não aplicou (lista anterior na tela): repetir a busca,
            # nunca declarar duplicidade nem criar.
            raise ErroTemporario(
                f"A busca pelo localizador devolveu {len(set(vouchers))} reservas — o filtro não aplicou. "
                "Criação bloqueada; a pesquisa será repetida."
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
            config.SELETORES["busca_voucher"]["botao_editar_template"].format(voucher=voucher)
        )
        self._pagina.wait_for_timeout(1500)

        cfg_contato = config.SELETORES["contato"]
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
        seletor_cards = config.SELETORES["detalhe_apartamento"]["card"]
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
            if cards_agora.count() and "status" in parsear_card_apartamento(cards_agora.first.inner_text()):
                break
            self._pagina.wait_for_timeout(500)

        cards = self._pagina.locator(seletor_cards)
        quartos: list[dict[str, str]] = []
        for indice in range(cards.count()):
            campos_quarto = parsear_card_apartamento(cards.nth(indice).inner_text())
            if campos_quarto:
                quartos.append(campos_quarto)

        if quartos:
            resultado.update(quartos[0])
            resultado["quartos"] = quartos
            valores = [valor_texto_para_float(q["valor"]) for q in quartos if q.get("valor")]
            if valores:
                resultado["valor"] = formatar_valor_brl(sum(valores))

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

    def _contador_estavel(self, tentativas: int = 6, intervalo_ms: int = 400,
                          espera_carregando_ms: int = 30000) -> str:
        """Duas leituras iguais seguidas do contador "N registro(s)", nunca com
        o aviso "Por favor aguarde..." na tela. Achado ao vivo em 2026-12-03:
        com o HITS lento, o contador ficou parado no total ANTERIOR ao filtro
        (150 reservas de todos os status) enquanto o filtro do localizador
        carregava — duas leituras iguais deram falso positivo de duplicidade."""
        anterior = None
        leituras = 0
        esperado_ms = 0
        while leituras < tentativas:
            if self._carregando():
                anterior = None  # leitura durante o carregamento não vale
                if esperado_ms >= espera_carregando_ms:
                    break
                self._pagina.wait_for_timeout(300)
                esperado_ms += 300
                continue
            atual = self._pagina.get_by_text(re.compile(r"registro\(s\)")).first.inner_text()
            leituras += 1
            if anterior is not None and atual == anterior:
                return atual
            anterior = atual
            self._pagina.wait_for_timeout(intervalo_ms)
        raise ErroTemporario(
            "O contador da busca de duplicidade não estabilizou; não é possível confirmar ausência de reserva."
        )

    _JS_CARREGANDO = """() => [...document.querySelectorAll('.block-ui-container')].some(e => {
        const cs = getComputedStyle(e), r = e.getBoundingClientRect();
        return cs.display !== 'none' && cs.visibility !== 'hidden' && parseFloat(cs.opacity) > 0.05
            && r.width > 0 && r.height > 0; })"""

    def _carregando(self) -> bool:
        """Aviso "Por favor aguarde..." (block-ui) realmente na tela. Parado, ele
        continua no DOM com opacidade 0 — o Playwright o considera visível,
        por isso a checagem é pela opacidade (medido ao vivo em 2026-12-03)."""
        try:
            return bool(self._pagina.evaluate(self._JS_CARREGANDO))
        except Exception:  # noqa: BLE001 — página navegando: trata como carregando
            return True

    # -------------------------- etapas de criação ------------------------
    def _preencher_contato(self, reserva: Reserva) -> None:
        cfg = config.SELETORES["contato"]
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
        self._preencher_empresa(reserva)

    def _preencher_empresa(self, reserva: Reserva) -> None:
        """Associa a Empresa pela sugestão do autocomplete (só digitar não
        preenche CNPJ e segmento). Tenta primeiro pelo CNPJ, que é
        inequívoco, e depois pelo nome. Sem empresa informada, mantém a
        opção padrão do HITS."""
        cfg = config.SELETORES["contato"]
        empresa_lida = next(
            (
                str(reserva.dados.get(chave) or "").strip()
                for chave in ("empresa", "nome_empresa", "empresa_nome", "empresa_agencia",
                              "agencia_empresa", "agencia", "nome_agencia")
                if str(reserva.dados.get(chave) or "").strip()
            ),
            "",
        )
        cnpj = so_digitos(reserva.dados.get("empresa_cnpj"))
        if len(cnpj) != 14:
            cnpj = ""
        if not empresa_lida and not cnpj:
            return
        # Medido ao vivo em 2026-12-03: ~1 s depois de abrir o formulário o
        # HITS associa "Particular - Sem documento" e bloqueia o campo; o que
        # for digitado antes disso é sobrescrito. Espera esse padrão chegar.
        campo = self._pagina.locator(cfg["empresa_input"])
        if campo.is_enabled() and not campo.input_value():
            self._visivel(cfg["empresa_botao_limpar"], timeout=3000)

        if cnpj:
            escolhido = self._buscar_sugestao_empresa(
                cnpj, lambda texto: 1.0 if cnpj in so_digitos(texto) else 0.0, unica_basta=True)
            if escolhido:
                log.info("Empresa associada pelo CNPJ: %s", escolhido)
                return
            log.info("Nenhuma sugestão de Empresa com o CNPJ informado; tentando pelo nome.")
        if not empresa_lida:
            raise ErroTemporario("O HITS não sugeriu nenhuma Empresa com o CNPJ informado.")
        escolhido = self._buscar_sugestao_empresa(
            empresa_lida, lambda texto: pontuacao_empresa(empresa_lida, texto), usar_rotulo=True)
        if not escolhido:
            raise ErroTemporario(
                f"Não encontrei sugestão compatível de empresa abaixo do campo Empresa para '{empresa_lida}'."
            )
        if pontuacao_empresa(empresa_lida, self._pagina.input_value(cfg["empresa_input"])) < 0.45:
            raise ErroTemporario(f"O HITS não confirmou a empresa '{escolhido}' no campo Empresa.")
        log.info("Empresa associada pela sugestão do campo: %s", escolhido)

    def _buscar_sugestao_empresa(self, consulta: str, pontuar, usar_rotulo: bool = False,
                                 minimo: float = 0.45, unica_basta: bool = False) -> str | None:
        """Digita `consulta` no campo Empresa e clica na melhor sugestão
        (pontuação >= `minimo`). Devolve o rótulo escolhido ou None.

        Só considera li.auto-complete-item logo ABAIXO do campo, para não
        confundir com o seletor de hotel do cabeçalho (texto homônimo)."""
        cfg = config.SELETORES["contato"]
        campo = self._pagina.locator(cfg["empresa_input"])
        self._pagina.keyboard.press("Escape")  # fecha sugestões de uma busca anterior
        itens: list = []
        # Medido ao vivo em 2026-12-03: logo depois de digitar aparecem itens
        # li.auto-complete-item visíveis que NÃO estão sob o campo (lista velha
        # em outro ponto da página). Esperar "qualquer item" desistia antes da
        # resposta do HITS — o CNPJ falhava e caía na busca pelo nome. Só conta
        # o que está sob o campo. Se o HITS sobrescrever o texto (associação
        # padrão "Particular" chegando atrasada), libera e digita de novo.
        for _ in range(3):
            # O campo fica bloqueado enquanto há empresa associada; só então
            # existe o botão de limpar (clicar nele sem precisar custava 3 s).
            if not campo.is_enabled():
                try:
                    self._pagina.click(cfg["empresa_botao_limpar"], timeout=3000)
                except Exception:  # noqa: BLE001
                    log.info("Botão de limpar Empresa indisponível; substituindo o texto do campo.")
            campo.fill(consulta, timeout=5000)
            sobrescrito = False
            for _ in range(20):  # até ~4 s, o prazo de antes
                itens = self._sugestoes_sob_o_campo(cfg)
                if itens:
                    break
                if campo.input_value() != consulta:
                    sobrescrito = True
                    break
                self._pagina.wait_for_timeout(200)
            if not sobrescrito:
                break
            log.info("O campo Empresa trocou o texto digitado (formulário carregando): digitando de novo.")
        if not itens:
            return None
        melhor, melhor_pontuacao, melhor_rotulo = None, -1.0, ""
        validos = len(itens)
        for item in itens:
            try:
                rotulo = item.locator(cfg["empresa_sugestao_rotulo"])
                texto_rotulo = (rotulo.first.inner_text() if rotulo.count() else item.inner_text()).strip()
                pontuacao = pontuar(texto_rotulo if usar_rotulo else item.inner_text())
                if pontuacao > melhor_pontuacao:
                    melhor, melhor_pontuacao, melhor_rotulo = item, pontuacao, texto_rotulo
            except Exception:  # noqa: BLE001
                continue
        if melhor is not None and melhor_pontuacao < minimo and unica_basta and validos == 1:
            # Achado ao vivo em 2026-12-03 (busca pelo CNPJ): a sugestão mostra
            # nome, e-mail e cidade, mas não o CNPJ. Pesquisa pelos 14 dígitos
            # com UMA sugestão só é inequívoca.
            melhor_pontuacao = minimo
        if melhor is None or melhor_pontuacao < minimo:
            return None
        melhor.click()
        return melhor_rotulo

    def _sugestoes_sob_o_campo(self, cfg: dict) -> list:
        """Itens de sugestão visíveis logo ABAIXO do campo Empresa (não os do
        seletor de hotel do cabeçalho nem listas velhas em outro ponto)."""
        caixa = self._pagina.locator(cfg["empresa_input"]).bounding_box()
        if not caixa:
            return []
        itens = []
        for item in self._pagina.locator(cfg["empresa_sugestao_item"]).all():
            try:
                if not item.is_visible():
                    continue
                box = item.bounding_box()
                if not box or (box["y"] < caixa["y"] + caixa["height"] - 1
                               or box["x"] + box["width"] < caixa["x"] - 10
                               or box["x"] > caixa["x"] + caixa["width"] + 200):
                    continue
                itens.append(item)
            except Exception:  # noqa: BLE001 — item sumiu enquanto lia
                continue
        return itens

    def _preencher_busca_apartamento(self, reserva: Reserva) -> None:
        cfg = config.SELETORES["busca_apartamento"]
        entrada = reserva.dados["data_entrada"]
        saida = reserva.dados["data_saida"]
        noites = calcular_noites(entrada, saida, config.FORMATO_DATA_SISTEMA)
        self._pagina.fill(cfg["checkin"], entrada)
        self._pagina.fill(cfg["noites"], str(noites))
        self._pagina.fill(cfg["qtd_quartos"], "1")
        # Crianças com a idade no HITS (pedido de 2026-11-26): qtd_hospedes é o
        # total de pessoas; as crianças saem dele e cada uma ganha o campo de
        # idade que o HITS abre ao mudar "Criança".
        total = int(reserva.dados["qtd_hospedes"])
        criancas, idades = criancas_da_reserva(reserva.dados, total)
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
        cfg = config.SELETORES["resultado_categoria"]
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
        # Categorias cuja janela de apartamentos já veio vazia nesta criação
        # (ver _selecionar_apartamento): a busca ainda as lista, mas não servem.
        sem_quarto = {i for i, d in enumerate(descricoes) if _codigo_do_bloco(d) in self._codigos_sem_quarto}
        # Pela composição de camas: criança de até 5 anos completos não conta.
        qtd_hospedes = ocupantes_de_cama(reserva.dados, int(reserva.dados["qtd_hospedes"]))
        # Regra de 2026-11-23: sempre Standard (ou a Luxo básica de hotel sem
        # Standard) — ver _escolher_categoria. O nível é decidido pelos blocos
        # da própria busca; `categoria_nivel` é só um palpite (não manda mais).
        # motivo_conferir vem preenchido quando nada do padrão servia e foi
        # preciso usar qualquer categoria disponível (fica avisado).
        # B2B: a categoria vendida no voucher manda (2026-12-03, LUXO virou CAST).
        indice, rotulo, montar_casal, motivo_conferir = escolher_categoria(
            descricoes, qtd_hospedes, reserva.dados.get("tipo_quarto", ""), reserva.dados.get("categoria_nivel"),
            nivel_obrigatorio=reserva.dados.get("categoria_obrigatoria") or None,
            indisponiveis=sem_quarto, hotel=reserva.dados.get("hotel", ""), canal=reserva.dados.get("canal", ""),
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
        self.categoria_codigo = linhas[0]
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
        desejadas = reserva.dados.get("arrumacao")
        if desejadas:
            # B2B: a arrumação segue a composição do voucher (2026-12-03).
            opcoes = select.locator("option").all_inner_texts()
            indice_opcao = escolher_opcao_arrumacao(opcoes, list(desejadas))
            select.select_option(index=indice_opcao, force=True)
            self._registrar_verificacao("arrumacao", desejadas[0], opcoes[indice_opcao].strip())
            log.info("Arrumação: %s.", opcoes[indice_opcao].strip())
        else:
            select.select_option(index=1, force=True)
        botao_confirmar = self._pagina.locator(cfg["botao_confirmar_tarifa"]).first
        botao_confirmar.wait_for(state="visible", timeout=10000)
        botao_confirmar.click()

    def _selecionar_apartamento(self, reserva: Reserva | None = None) -> None:
        cfg = config.SELETORES["modal_apartamento"]
        # A busca pode listar uma categoria (com "N Disponível") cuja janela de
        # apartamentos vem vazia (achado ao vivo em 2026-12-07, Executive
        # Caxias, STANDARD: o clique esperou 15 s e travou). Nada foi gravado
        # até aqui: fecha a janela, refaz a busca e escolhe a próxima
        # categoria pela regra (mesmo nível, senão o upgrade Standard → Luxo
        # → Superior). Para quando a regra não tiver mais o que oferecer.
        for _ in range(MAX_CATEGORIAS_SEM_QUARTO):
            if self._visivel(cfg["botao_selecionar_apto_qualquer"], timeout=cfg.get("espera_aptos_ms", 10000)):
                break
            if reserva is None:
                raise ErroTemporario("A janela de apartamentos abriu sem nenhum apartamento disponível.")
            codigo = self.categoria_codigo or ""
            log.warning("Categoria %s sem apartamento livre na janela; fechando e tentando a próxima.", codigo)
            self._codigos_sem_quarto.add(codigo)
            self._pagina.locator(cfg["botao_cancelar"]).first.click()
            self._pagina.wait_for_timeout(800)
            self._pagina.click(config.SELETORES["busca_apartamento"]["botao_buscar"])
            self._pagina.wait_for_timeout(1500)
            self._selecionar_categoria(reserva)   # ErroTemporario quando não sobra categoria
        else:
            raise ErroTemporario("Nenhuma categoria da busca tinha apartamento livre na janela de seleção.")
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
        # Em 2026-11-30 a tela ficou em /reservations/create além de 15 s e a
        # reserva (761694) tinha sido criada: espera mais antes de tratar
        # como resultado incerto.
        self._esperar_reserva_criada(timeout_ms=45000)

    def _esperar_reserva_criada(self, timeout_ms: int) -> None:
        """Espera a tela ir para reservations/<voucher>/edit.

        Achado ao vivo em 2026-12-10 (25634309, Smart Santa Maria): com
        check-in para hoje, o HITS pergunta "A data de entrada da reserva é
        hoje, deseja realizar o check-in agora?" antes de abrir a reserva, e
        a tela fica parada nela. Vale para todos os hotéis: o robô responde
        "Não" (o check-in é da recepção, na chegada do hóspede)."""
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        cfg = config.SELETORES["pergunta_check_in"]
        padrao = re.compile(r"reservations/\d+/edit")
        fim = time.monotonic() + timeout_ms / 1000
        while True:
            restante = fim - time.monotonic()
            if restante <= 0:
                break
            try:
                self._pagina.wait_for_url(padrao, timeout=max(1, min(1000, restante * 1000)))
                return
            except TimeoutPlaywright:
                pass
            pergunta = self._pagina.locator(cfg["dialogo"]).filter(has_text=cfg["texto"]).first
            try:
                if pergunta.is_visible():
                    log.info("O HITS perguntou se faz o check-in agora (entrada hoje): respondo Não.")
                    pergunta.locator(cfg["botao_nao"]).first.click()
            except Exception as erro:  # noqa: BLE001 — a pergunta pode sumir entre a leitura e o clique
                log.debug("Pergunta do check-in sumiu antes do clique: %s", erro)
        raise TimeoutPlaywright(f"A reserva não abriu em {timeout_ms // 1000} s depois de confirmar o apartamento.")

    def _extrair_voucher(self) -> str:
        casamento = re.search(r"reservations/(\d+)", self._pagina.url)
        if not casamento:
            raise ErroSistema("Não foi possível identificar o número do voucher após a confirmação.")
        return casamento.group(1)

    # -------------------------- etapas de correção -----------------------
    def _buscar_voucher(self, voucher: str) -> None:
        self._filtrar_lista_por_voucher(voucher)
        self._parar_se_cancelada(voucher)
        cfg = config.SELETORES["busca_voucher"]
        self._pagina.click(cfg["botao_editar_template"].format(voucher=voucher))
        self._pagina.wait_for_timeout(1000)

    def _parar_se_cancelada(self, voucher: str) -> None:
        """Com a lista filtrada pelo voucher (todos os status): se todas as
        linhas estiverem Canceladas, para antes de abrir a reserva (pedido de
        2026-12-08: nada de corrigir reserva cancelada). Se a lista não puder
        ser lida, segue: abrir a reserva já falharia do mesmo jeito."""
        try:
            linhas = self._linhas_da_lista(voucher, timeout=10000)
        except Exception as erro:  # noqa: BLE001
            log.info("Não li a linha do voucher %s antes de abrir (%s); seguindo.", voucher, erro)
            return
        status = [(l.get("Status") or "").strip() for l in linhas]
        if linhas:
            self._status_ativo = (escolher_linha_ativa(linhas).get("Status") or "").strip()
        if status and all(s.casefold() == "cancelada" for s in status):
            log.warning("Voucher %s está Cancelado no HITS: parando sem corrigir nada.", voucher)
            raise ReservaCancelada(f"A reserva {voucher} está Cancelada no HITS: o robô parou e não corrigiu nada.")

    def _filtrar_lista_por_voucher(self, voucher: str) -> None:
        """Lista de reservas com todos os status (inclusive Cancelada) e só
        as linhas deste voucher; não abre a reserva."""
        self._ir_para_lista_reservas()
        cfg = config.SELETORES["busca_voucher"]

        self._abrir_filtro_status(cfg)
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

    def _fechar_aba(self) -> None:
        cfg = config.SELETORES["busca_voucher"]
        self._pagina.click(cfg["botao_fechar_aba"])

    def _fechar_aba_se_existir(self) -> None:
        seletor = config.SELETORES["busca_voucher"]["botao_fechar_aba"]
        if self._visivel(seletor, timeout=1000):
            self._pagina.click(seletor)
            self._pagina.wait_for_timeout(500)

    def _fechar_modal_pagamento_se_aparecer(self, timeout: int = 3000) -> None:
        # Tela "Pagamento" (abrir conta/check-in) que pode surgir depois de
        # criar a reserva ou de reabrir um voucher — nunca preencher, só
        # fechar (não autorizado a abrir conta/check-in nesta automação).
        botao = config.SELETORES["pagamento"]["botao_cancelar"]
        if self._visivel(botao, timeout=timeout):
            self._pagina.click(botao)

    def _remover_taxa_estacionamento_se_vinculada(self) -> None:
        """Sem total esperado (reserva sem valor) não há como conferir a
        retirada da taxa; fica para a equipe. Com valor, a taxa sai dentro
        de _corrigir_valor_diaria (_retirar_taxa_estacionamento)."""
        log.warning("Reserva sem valor: confira manualmente a taxa de estacionamento, se houver.")

    def _taxa_estacionamento_do_hotel(self, reserva: Reserva) -> float:
        nome = self._hotel_hits(reserva.dados.get("hotel", "")) if reserva.dados.get("hotel") else ""
        for hotel in config.HOTEIS_REDE:
            if hotel.get("nome") == nome:
                return float(hotel.get("taxa_estacionamento_diaria") or 0)
        return 0.0

    def _total_dos_cards(self) -> float | None:
        cards = self._pagina.locator(config.SELETORES["detalhe_apartamento"]["card"])
        valores = []
        for indice in range(cards.count()):
            campos = parsear_card_apartamento(cards.nth(indice).inner_text())
            if campos.get("valor"):
                valores.append(valor_texto_para_float(campos["valor"]))
        return sum(valores) if valores else None

    def _esperar_total(self, esperado: float | tuple[float, ...], tentativas: int = 20,
                       intervalo_ms: int = 500) -> float | None:
        """Lê o total dos cards até bater com `esperado` (um valor ou vários
        aceitos) ou esgotar as tentativas; devolve a última leitura."""
        alvos = esperado if isinstance(esperado, tuple) else (esperado,)
        total = None
        for _ in range(tentativas):
            total = self._total_dos_cards()
            if total is not None and any(abs(total - alvo) < 0.01 for alvo in alvos):
                break
            self._pagina.wait_for_timeout(intervalo_ms)
        return total

    def _alternar_taxas_hospedagem(self) -> None:
        """Link "Taxas" do resumo → clique em "Taxas de hospedagem"
        (#chkSelectAll) → done (saveFee). Caminho gravado ao vivo em
        2026-12-03 numa intervenção do usuário. O estado da caixa NÃO é
        confiável para decidir (na 2ª reserva de teste, a caixa lia
        desmarcada com a taxa aplicada); quem decide é o total."""
        cfg = config.SELETORES["taxa_estacionamento"]
        self._pagina.locator(cfg["link_taxas"]).first.click()
        marcar = self._pagina.locator(cfg["marcar_todas"]).first
        try:
            marcar.wait_for(state="attached", timeout=8000)
        except Exception as erro:
            raise ErroTemporario("O modal de Taxas não abriu (sem 'Taxas de hospedagem').") from erro
        self._pagina.wait_for_timeout(300)
        try:
            marcar.click(timeout=3000)
        except Exception:
            self._pagina.locator(cfg["rotulo_marcar_todas"]).first.click()
        self._pagina.wait_for_timeout(200)
        salvar = self._pagina.locator(cfg["botao_salvar"]).first
        salvar.click()
        # Espera o modal fechar em vez de 1 s fixo; o total é conferido depois.
        try:
            salvar.wait_for(state="hidden", timeout=5000)
        except Exception:  # noqa: BLE001
            pass
        self._clicar_texto_visivel("Não", tentativas=3, intervalo_ms=200)

    def _retirar_taxa_estacionamento(self, reserva: Reserva, esperado: float, noites: int) -> None:
        """O HITS lança sozinho a taxa de estacionamento do hotel (R$ 10,00 por
        diária no Xanxerê), que o voucher B2B não inclui. Só mexe quando o
        total lido excede o esperado EXATAMENTE pela taxa do hotel
        (hoteis_rede.yaml × noites); depois confere de novo e, se não bater,
        desfaz a alternância e para."""
        taxa = self._taxa_estacionamento_do_hotel(reserva) * noites
        # Medido ao vivo em 2026-12-03: esperar só pelo valor do voucher
        # gastava 3 s toda vez que a taxa estava lançada (o total nunca batia).
        # Agora para assim que o total assenta em um dos dois valores possíveis.
        alvos = (esperado, esperado + taxa) if taxa > 0 else (esperado,)
        total = self._esperar_total(alvos, tentativas=12, intervalo_ms=250)
        if total is None or abs(total - esperado) < 0.01:
            return
        if taxa <= 0 or abs(total - esperado - taxa) >= 0.01:
            return   # diferença que não é a taxa: a conferência final acusa
        log.info("Total %s inclui a taxa de estacionamento (%s): retirando.",
                 formatar_valor_brl(total), formatar_valor_brl(taxa))
        self._alternar_taxas_hospedagem()
        depois = self._esperar_total(esperado, tentativas=40, intervalo_ms=250)
        if depois is not None and abs(depois - esperado) < 0.01:
            log.info("Taxa de estacionamento retirada; total %s.", formatar_valor_brl(depois))
            return
        log.warning("Retirar as Taxas de hospedagem não levou o total a %s (lido %s); desfazendo.",
                    formatar_valor_brl(esperado), "?" if depois is None else formatar_valor_brl(depois))
        self._alternar_taxas_hospedagem()
        raise ErroSistema("A taxa de estacionamento não saiu como esperado; confira as Taxas da reserva.")

    @staticmethod
    def _nome_upload_pdf(localizador: str) -> str:
        """Nome determinístico do PDF anexado (idempotência e conferência)."""
        prefixo = re.sub(r"[^A-Za-z0-9_-]+", "_", localizador).strip("_") or "reserva"
        return f"B2B_{prefixo}_voucher.pdf"[:120]

    def _anexar_pdf_b2b_se_disponivel(self, reserva: Reserva) -> None:
        """Anexa, pela função Anexos do HITS, o PDF original lido do Outlook B2B.

        Pedido de 2026-12-10: se o anexo falhar, fecha a janela e tenta de
        novo (até TENTATIVAS_ANEXO vezes) antes de desistir. Cada tentativa
        confere antes se o PDF já está na lista, para não anexar duas vezes."""
        from playwright.sync_api import Error as ErroPlaywright

        try:
            arquivo = reserva.arquivo_pdf_b2b()
        except (OSError, ValueError) as erro:
            raise ErroSistema(f"Não foi possível validar o PDF B2B para anexar ({type(erro).__name__}).") from erro
        if arquivo is None:
            return
        for tentativa in range(1, TENTATIVAS_ANEXO + 1):
            try:
                self._anexar_pdf_uma_vez(reserva, arquivo[0], nova_tentativa=tentativa > 1)
                return
            except (ErroSistema, ErroPlaywright) as erro:
                if tentativa == TENTATIVAS_ANEXO:
                    raise
                log.warning("Anexo do voucher falhou (tentativa %d de %d): %s. Tentando de novo.",
                            tentativa, TENTATIVAS_ANEXO, popups.resumir_erro(erro))
                try:
                    self._fechar_janela_anexos()
                except Exception:  # noqa: BLE001 — a próxima tentativa reabre a janela
                    self._pagina.keyboard.press("Escape")
                self._pagina.wait_for_timeout(2000)

    def _anexar_pdf_uma_vez(self, reserva: Reserva, caminho, nova_tentativa: bool = False) -> None:
        localizador = reserva.localizador_canal()
        nome_upload = self._nome_upload_pdf(localizador)
        cfg = config.SELETORES["anexos_reserva"]
        botao = self._pagina.locator(cfg["botao_abrir"])
        if not botao.count() or not botao.is_visible():
            raise ErroSistema("A função Anexos do HITS não está disponível nesta reserva.")

        # Antes de enviar, verifica se o PDF já está na lista. Numa nova
        # tentativa o envio anterior pode ter dado certo atrasado: espera a
        # lista carregar por mais tempo.
        botao.click()
        for _ in range(8 if nova_tentativa else 1):
            self._pagina.wait_for_timeout(500 if nova_tentativa else 300)
            corpo = self._pagina.locator("body").inner_text()
            if nome_upload in corpo and "Sem dados" not in corpo and "arquivos selecionados" not in corpo:
                if nova_tentativa:
                    log.info("O PDF do voucher já estava anexado (envio anterior confirmou depois).")
                self._fechar_janela_anexos()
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
        # O envio leva alguns segundos: enquanto isso a tela segue com "arquivos
        # selecionados" e "Sem dados" (2026-12-10, reserva 767341: conferido após
        # 0,7 s deu falso erro; o arquivo apareceu salvo logo depois).
        enviado = False
        for _ in range(40):
            self._pagina.wait_for_timeout(500)
            corpo = self._pagina.locator("body").inner_text()
            if nome_upload in corpo and "arquivos selecionados" not in corpo and "Sem dados" not in corpo:
                enviado = True
                break
        if not enviado:
            raise ErroSistema(
                "O HITS recebeu o PDF B2B, mas não confirmou sua presença na lista de anexos. Confira antes de repetir."
            )
        log.info("PDF do voucher B2B anexado à reserva (localizador=%s).", localizador)
        # Sai da janela Anexos antes do promotor (pedido de 2026-12-08).
        self._fechar_janela_anexos()

    def _corrigir_valor_diaria(self, reserva: Reserva) -> None:
        # Reabre o valor da diária (nascido zerado — ver _selecionar_apartamento)
        # pelo botão "Atualizar valor de diária" do card do apartamento
        # (achado ao vivo em 2026-07-27, voucher 675763: id
        # "btn_editDailyRate_card_<id interno>", sufixo não é o voucher).
        # Diferente do modal que aparece na criação, este NÃO se autoconfirma
        # — precisa preencher cada diária e clicar no "done".
        cfg = config.SELETORES["modal_atualizacao_diaria"]
        noites = calcular_noites(reserva.dados["data_entrada"], reserva.dados["data_saida"], config.FORMATO_DATA_SISTEMA)
        valor_total = valor_texto_para_float(reserva.dados["valor"])
        valor_total_esperado = round(valor_total * 100) / 100
        centavos_por_noite = distribuir_centavos_por_noite(valor_total, noites)
        self.valor_diaria = formatar_valor_brl(valor_total / noites)

        self._pagina.locator(cfg["botao_reabrir"]).first.click()
        soma_lida = 0.0
        for indice, centavos in enumerate(centavos_por_noite):
            campo = cfg["input_template"].format(indice=indice)
            self._pagina.fill(campo, formatar_valor_brl(centavos / 100))
            self._pagina.press(campo, "Tab")
            # Lê de volta o que realmente ficou no campo (pega
            # truncamento/reformatação do sistema) pra somar na conferência.
            try:
                soma_lida += valor_texto_para_float(self._pagina.input_value(campo) or "0")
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
                f"A soma preenchida nas diárias ({formatar_valor_brl(soma_lida)}) "
                f"não corresponde ao total esperado ({formatar_valor_brl(valor_total_esperado)}). "
                "O valor não foi confirmado no HITS."
            )
        self._pagina.click(cfg["botao_confirmar"])
        self._clicar_texto_visivel("Não", tentativas=6, intervalo_ms=200)
        # O card soma a taxa de estacionamento que o HITS lança sozinho; sem
        # retirá-la o total nunca bate com o voucher (achado ao vivo em 2026-12-03).
        self._retirar_taxa_estacionamento(reserva, valor_total_esperado, noites)

        # Conferir no card da reserva depois do salvamento, não apenas nos
        # campos do modal antes do clique. Se não confirmar, deixar a reserva
        # como sucesso parcial para reconciliação pelo voucher.
        seletor_cards = config.SELETORES["detalhe_apartamento"]["card"]
        valor_salvo = None
        for _ in range(20):
            cards = self._pagina.locator(seletor_cards)
            valores = []
            for indice in range(cards.count()):
                campos = parsear_card_apartamento(cards.nth(indice).inner_text())
                if campos.get("valor"):
                    valores.append(valor_texto_para_float(campos["valor"]))
            if valores:
                valor_salvo = sum(valores)
                if abs(valor_salvo - valor_total_esperado) < 0.01:
                    break
            self._pagina.wait_for_timeout(500)
        if valor_salvo is None or abs(valor_salvo - valor_total_esperado) >= 0.01:
            obtido = "não lido" if valor_salvo is None else formatar_valor_brl(valor_salvo)
            raise ErroSistema(
                f"A reserva {reserva.localizador_canal()} foi criada, mas o total de diárias "
                f"salvo no HITS não foi confirmado (esperado {formatar_valor_brl(valor_total_esperado)}, "
                f"lido {obtido}). Não recrie a reserva; confira pelo voucher."
            )
        self._registrar_verificacao("valor", reserva.dados["valor"], formatar_valor_brl(valor_salvo))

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
            cfg = config.SELETORES["observacoes"]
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
            cfg = config.SELETORES["observacoes"]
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
            cfg = config.SELETORES["contato_edicao"]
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
            diferentes = [c for c in novos if so_digitos_ou_texto(gravados[c]) != so_digitos_ou_texto(finais[c])]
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
        self._garantir_login()
        if self._multi_propriedade:
            self.trocar_unidade(hotel_hits)
        self._abrir_voucher_na_sessao(voucher)

    def _abrir_voucher_na_sessao(self, voucher: str) -> None:
        """Na sessão já logada e no hotel certo: abre a reserva (se ainda não
        estiver aberta) e confere que é ela."""
        from playwright.sync_api import TimeoutError as TimeoutPlaywright

        if re.search(rf"reservations/{re.escape(voucher)}/edit", self._pagina.url or ""):
            return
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
        esperado = normalizar_espacos(texto_restante)
        for _ in range(30):
            textos = self._pagina.locator(f"{cfg['cartao']} {cfg['cartao_texto']}").all_inner_texts()
            sem_linha = all(remover_linha(t, linha) is None for t in textos)
            resto_ok = not esperado or any(normalizar_espacos(t) == esperado for t in textos)
            if sem_linha and resto_ok:
                return
            self._pagina.wait_for_timeout(500)
        raise ErroSistema("Confirmei, mas a linha do cartão inválido continua na observação — confira no HITS.")

    def _cartao_observacao(self, tipo: str):
        """Primeiro cartão de observação da reserva aberta com o tipo `tipo`
        (ex.: "Observação Recepção"), ou None."""
        cfg = config.SELETORES["observacoes"]
        cartoes = self._pagina.locator(cfg["cartao"])
        for indice in range(cartoes.count()):
            cartao = cartoes.nth(indice)
            if normalizar_espacos(cartao.locator(cfg["cartao_tipo"]).first.inner_text()) == normalizar_espacos(tipo):
                return cartao
        return None

    def _esperar_observacao(self, cfg: dict, texto_antigo: str, linha: str) -> None:
        """Espera algum cartão de observação mostrar o texto antigo inteiro
        seguido de `linha` (compara sem diferença de espaços/quebras: o
        cartão mostra as quebras de linha um pouco diferente do campo)."""
        esperado_inicio = normalizar_espacos(texto_antigo)
        esperado_linha = normalizar_espacos(linha)
        for _ in range(30):
            for texto in self._pagina.locator(f"{cfg['cartao']} {cfg['cartao_texto']}").all_inner_texts():
                atual = normalizar_espacos(texto)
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
        cfg = config.SELETORES["observacoes"]
        texto = texto_observacao(
            reserva,
            categoria_usada=self.categoria_usada or "",
            valor_diaria=(self.valor_diaria or "") if com_valor else "",
            avisos=motivo if usou_fallback_luxo else None,
            montar_casal=usou_fallback_twin,
        )
        log.info("Observação a gravar:\n%s", texto)
        self._observacao_gravada = texto
        # Idempotente: corrigir_reserva roda com retry, e uma falha DEPOIS
        # daqui (Gestor de Canal, anexo) repetia a observação inteira. A linha
        # com o localizador identifica a observação já gravada por nós.
        linhas = texto.split("\n")
        marca = next((linha for linha in linhas if reserva.localizador_canal() in linha), "")
        if marca and self._observacao_contem(cfg, marca, espera_ms=3000):
            log.info("Observação com '%s' já existe na reserva; não gravo de novo.", marca)
            return
        self._pagina.click(cfg["botao_adicionar"])
        self._selecionar(cfg["tipo_select"], cfg["tipo_label_observacao_recepcao"])
        self._pagina.fill(cfg["texto"], texto)
        self._pagina.click(cfg["botao_confirmar"])
        ultima = next(linha for linha in reversed(linhas) if linha.strip())
        self._esperar_observacao(cfg, "", ultima)

    def _observacao_contem(self, cfg: dict, trecho: str, espera_ms: int = 0) -> bool:
        """Com `espera_ms`, espera os cartões carregarem (depois de recarregar
        a página eles chegam depois do resto) antes de dizer que não tem."""
        alvo = normalizar_espacos(trecho)
        for tentativa in range(max(1, espera_ms // 500 + 1)):
            textos = self._pagina.locator(f"{cfg['cartao']} {cfg['cartao_texto']}").all_inner_texts()
            if any(alvo in normalizar_espacos(t) for t in textos):
                return True
            if textos or tentativa * 500 >= espera_ms:
                return False
            self._pagina.wait_for_timeout(500)
        return False

    def _editar_gestor_canal(self, reserva: Reserva) -> None:
        cfg = config.SELETORES["gestor_canal"]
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
                ok = abs(valor_texto_para_float(esperado) - valor_texto_para_float(obtido)) < 0.01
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
                    reserva.localizador_canal()
                    or "reserva"
                )
            base = "".join(c if c.isalnum() else "_" for c in base)[:40]
            config.SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
            caminho = config.SCREENSHOTS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{base}.png"
            self._pagina.screenshot(path=str(caminho), full_page=True)
            self.ultimo_screenshot = str(caminho)
            log.info("Screenshot salvo em %s", caminho)
            return self.ultimo_screenshot
        except Exception as erro:
            log.warning("Não foi possível capturar o screenshot: %s", erro)
            return None
