"""Crédito na interface web (pedido de 2026-12-15, docs/credito.md).

- coleta (robô "credito"): lê a rede pela API do HITS e guarda a última
  lista de cada hotel em `credito_reservas`. Roda pelo botão "Coletar agora"
  (e sozinha só se AUTOMACAO_CREDITO_HORA estiver preenchida). Hotel que falhou fica de fora, entra no aviso
  por e-mail (CREDITO_EMAIL_AVISO) e pode ser refeito sozinho.
- marcas: "Já cobrei" e "Cartão inválido" ficam em `credito_marcas`, com quem
  marcou e quando. A marca vale na tela na hora; a linha na Observação
  Recepção do HITS é escrita depois pelo robô "credito_hits", uma por vez
  (~1 min cada), e o andamento aparece na linha ("Anotando no HITS…").
  Desde 2026-12-15 a anotação está desligada (CREDITO_ANOTAR_HITS): a marca
  fica só no sistema.
- desfazer tira a linha do HITS (ou só descarta, se ainda não tinha ido).
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import date, datetime, timedelta

from automacao_credito import regras
from automacao_credito.coletar import coletar
from integrations.hits import config as hits_config
from integrations.hits.retry import com_retry

from . import credito_relatorio, robo
from .banco import connect, now, registrar_log

log = logging.getLogger(__name__)

ROTULOS_SITUACAO = {"sem_credito": "sem crédito", "parcial": "parcial(is)", "paga": "paga(s)"}
ROTULOS_FORA = {"nao_confirmada": "não confirmada(s)", "grupo": "de grupo", "faturada": "faturada(s)",
                "canal_fora": "da Central de Reservas, recepção, balcão ou walk-in",
                "canal_nao_considerado": "de canais fora do Crédito",
                "credito_desconhecido": "com crédito ilegível", "sem_voucher": "sem voucher"}


class MarcaOcupada(RuntimeError):
    """A marca está sendo gravada no HITS neste momento."""


# ----------------------------------------------- acesso ao HITS e ao Outlook
# Funções separadas para os testes trocarem por versões falsas.
def abrir_api():
    from integrations.hits.api import ApiHits

    return ApiHits(reusar_sessao=True)


def hoteis_da_rede() -> list[str]:
    return [h["nome"] for h in hits_config.HOTEIS_REDE if h.get("nome")]


def enviar_aviso(assunto: str, corpo: str) -> bool:
    """E-mail pelo Outlook desta máquina para CREDITO_EMAIL_AVISO (vazio = não envia)."""
    para = os.environ.get("CREDITO_EMAIL_AVISO", "").strip()
    if not para:
        return False
    with robo.abrir_outlook() as (reader, _cfg):
        reader.enviar_email(para, assunto, corpo)
    return True


def anotar_no_hits() -> bool:
    """Pedido de 2026-12-15: por enquanto as marcas NÃO vão para a Observação
    Recepção do HITS (menos requisições). Ficam só no sistema (tela e relatórios)
    com hits='descartada'. CREDITO_ANOTAR_HITS=true no .env religa a anotação."""
    return os.environ.get("CREDITO_ANOTAR_HITS", "").strip().lower() in ("1", "true", "sim", "s", "yes")


SO_NO_SISTEMA = "Só no sistema: a anotação no HITS está desligada."


def _br(iso: str | None) -> str:
    return f"{iso[8:10]}/{iso[5:7]}" if iso else "—"


# ------------------------------------------------------------------ coleta
def iniciar_coleta(usuario: str, dias: int | None = None, hoteis: list[str] | None = None,
                   periodo: tuple[str, str] | None = None) -> int:
    """Dispara a coleta: a rede toda ou só `hoteis`. Devolve quantos hotéis."""
    inicio, fim = periodo or regras.periodo(dias)
    if hoteis is None:
        _respeitar_intervalo()
    rede = hoteis_da_rede()
    alvo = rede if hoteis is None else [h for h in rede if h in set(hoteis)]
    if not alvo:
        raise ValueError("Nenhum hotel da rede para coletar.")
    robo.ROBOS["credito"].disparar("credito", usuario, len(alvo), executar_coleta, usuario, alvo, inicio, fim)
    return len(alvo)


# Coleta da rede inteira no máximo a cada 15 min (pedido de 2026-12-15: o mínimo
# de requisições ao HITS). "Refazer só esses hotéis" não entra nessa conta, nem a
# coleta que não conseguiu entrar no HITS (não leu nada).
INTERVALO_COLETAS_MIN = 15
NAO_CONCLUIDA = "Crédito: coleta não concluída"


def _respeitar_intervalo(agora: datetime | None = None) -> None:
    with connect() as conn:
        linha = conn.execute("SELECT iniciada_em FROM credito_coletas WHERE hoteis_json = ? "
                             "AND (resumo IS NULL OR resumo NOT LIKE ?) ORDER BY id DESC LIMIT 1",
                             (json.dumps(hoteis_da_rede(), ensure_ascii=False), NAO_CONCLUIDA + "%")).fetchone()
    if not linha:
        return
    liberada = datetime.fromisoformat(linha["iniciada_em"]) + timedelta(minutes=INTERVALO_COLETAS_MIN)
    if (agora or datetime.now()) < liberada:
        raise ValueError(f"A rede foi coletada há menos de {INTERVALO_COLETAS_MIN} min. Para não sobrecarregar "
                         f"o HITS, a próxima coleta pode sair a partir das {liberada:%H:%M}.")


def refazer_falhas(usuario: str) -> int:
    """"Refazer só esses hotéis": os que ficaram de fora da última coleta, no mesmo período."""
    ultima = ultima_coleta()
    if not ultima or not ultima["falhas"]:
        raise ValueError("A última coleta não deixou nenhum hotel de fora.")
    hoje = date.today().isoformat()
    inicio, fim = max(ultima["inicio"], hoje), ultima["fim"]
    if fim < inicio:
        raise ValueError("O período da última coleta já passou: use \"Coletar agora\".")
    return iniciar_coleta(usuario, hoteis=list(ultima["falhas"]), periodo=(inicio, fim))


def executar_coleta(usuario: str, hoteis: list[str], inicio: str, fim: str) -> str:
    with robo._no_robo("credito"):
        return _coletar(usuario, hoteis, inicio, fim)


def _coletar(usuario: str, hoteis: list[str], inicio: str, fim: str) -> str:
    with connect() as conn:
        coleta_id = conn.execute(
            "INSERT INTO credito_coletas(iniciada_em, inicio, fim, usuario, hoteis_json) VALUES (?, ?, ?, ?, ?)",
            (now(), inicio, fim, usuario, json.dumps(hoteis, ensure_ascii=False))).lastrowid
    requisicoes = 0
    try:
        with robo._vez_no_hits():
            robo._mensagem(f"Entrando no HITS (conta da rede): check-in de {_br(inicio)} a {_br(fim)}…")
            api = _entrar_no_hits()
            try:
                resultado = coletar(api, hoteis, inicio, fim, conhecidos=_detalhes_guardados(hoteis),
                                    parar=robo._parada_pedida, aviso=robo._mensagem,
                                    progresso=lambda feitos: robo._atualizar(feitos=feitos))
            finally:
                requisicoes = getattr(api, "requisicoes", 0)
                api.__exit__(None, None, None)
    except Exception as erro:  # noqa: BLE001 — login caiu: a rede toda fica de fora
        falhas = {hotel: str(erro) or erro.__class__.__name__ for hotel in hoteis}
        resumo = f"{NAO_CONCLUIDA} — {erro}"
        _concluir_coleta(coleta_id, falhas, resumo)
        registrar_log("ocorrencia", resumo, usuario=usuario)
        _avisar_falhas(falhas, inicio, fim)
        raise
    agora = now()
    with connect() as conn:
        conn.executemany("""
            INSERT OR REPLACE INTO credito_detalhes(hotel, voucher, faturada, empresa, valor_pago, situacao, lido_em)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [(h, v, int(d["faturada"]), d["empresa"], d["valor_pago"], d["situacao"], d["lido_em"])
             for (h, v), d in resultado.detalhes_lidos.items()])
        for hotel in resultado.hoteis_ok:
            conn.execute("DELETE FROM credito_reservas WHERE hotel=?", (hotel,))
        conn.executemany("""
            INSERT OR REPLACE INTO credito_reservas(hotel, voucher, localizador, hospede, empresa, canal,
                check_in, check_out, valor, valor_pago, situacao, coletado_em)
            VALUES (:hotel, :voucher, :localizador, :hospede, :empresa, :canal,
                :check_in, :check_out, :valor, :valor_pago, :situacao, :coletado_em)
        """, [{**r, "coletado_em": agora} for r in resultado.reservas])
        # Relatório mensal: guarda o que foi identificado, pago e o que saiu da lista.
        credito_relatorio.acompanhar(conn, resultado.hoteis_ok, resultado.reservas, inicio, fim, agora)
    resumo = _resumo(resultado, inicio, fim) + (
        f" {requisicoes} requisição(ões) ao HITS; {resultado.detalhes_reaproveitados} reserva(s) "
        f"sem precisar ler de novo." if requisicoes else "")
    _concluir_coleta(coleta_id, resultado.hoteis_falha, resumo)
    registrar_log("credito", resumo, usuario=usuario)
    if resultado.hoteis_falha:
        robo._mensagem(f"{len(resultado.hoteis_falha)} hotel(is) ficaram de fora: "
                       f"{', '.join(resultado.hoteis_falha)}.", "aviso")
        _avisar_falhas(resultado.hoteis_falha, inicio, fim)
    return resumo


def _entrar_no_hits():
    """Abre a API do HITS. Se a entrada falhar por algo passageiro (ErroTemporario:
    HITS lento, lista de hotéis que não veio), tenta mais uma vez, 1 min depois."""
    from automacao_credito import coletar as modulo_coleta
    from integrations.hits.erros import ErroTemporario

    for tentativa in (1, 2):
        api = abrir_api()
        try:
            return api.__enter__()
        except ErroTemporario as erro:
            if tentativa == 2 or robo._parada_pedida():
                raise
            espera = modulo_coleta.ESPERA_S
            robo._mensagem(f"{erro} Tento entrar de novo em {espera} s.", "aviso")
            fim_espera = time.monotonic() + espera
            while time.monotonic() < fim_espera and not robo._parada_pedida():
                time.sleep(min(1.0, max(0.0, fim_espera - time.monotonic())))
            if robo._parada_pedida():
                raise
    raise AssertionError("inalcançável")


def _resumo(resultado, inicio: str, fim: str) -> str:
    por_situacao = {s: sum(1 for r in resultado.reservas if r["situacao"] == s) for s in regras.SITUACOES}
    partes = ", ".join(f"{n} {ROTULOS_SITUACAO[s]}" for s, n in por_situacao.items() if n)
    texto = (f"Crédito: {len(resultado.reservas)} reserva(s) em {len(resultado.hoteis_ok)} hotel(is), "
             f"check-in de {_br(inicio)} a {_br(fim)}" + (f" — {partes}" if partes else "") + ".")
    fora = ", ".join(f"{n} {ROTULOS_FORA.get(m, m)}" for m, n in resultado.fora.items() if n)
    if fora:
        texto += f" Fora da lista: {fora}."
    if resultado.hoteis_falha:
        texto += f" Ficaram de fora {len(resultado.hoteis_falha)} hotel(is): {', '.join(resultado.hoteis_falha)}."
    if resultado.interrompida:
        texto += " Parada a pedido antes do fim."
    return texto


def _detalhes_guardados(hoteis: list[str]) -> dict[tuple, dict]:
    with connect() as conn:
        linhas = conn.execute(
            f"SELECT * FROM credito_detalhes WHERE hotel IN ({','.join('?' * len(hoteis))})", hoteis).fetchall()
    return {(l["hotel"], l["voucher"]): {**dict(l), "faturada": bool(l["faturada"])} for l in linhas}


def _concluir_coleta(coleta_id: int, falhas: dict, resumo: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE credito_coletas SET concluida_em=?, falhas_json=?, resumo=? WHERE id=?",
                     (now(), json.dumps(falhas, ensure_ascii=False), resumo, coleta_id))


def _avisar_falhas(falhas: dict, inicio: str, fim: str) -> None:
    linhas = "\n".join(f"- {hotel}: {erro}" for hotel, erro in falhas.items())
    corpo = (f"A coleta do Crédito (check-in de {_br(inicio)} a {_br(fim)}) terminou sem estes hotéis, "
             f"mesmo depois de tentar de novo:\n\n{linhas}\n\n"
             "Na tela do Crédito, use \"Refazer só esses hotéis\".")
    try:
        if enviar_aviso(f"Crédito: {len(falhas)} hotel(is) ficaram de fora da coleta", corpo):
            robo._mensagem("Aviso dos hotéis de fora enviado por e-mail.")
    except Exception as erro:  # noqa: BLE001 — o aviso nunca derruba a coleta
        log.warning("Crédito: não enviei o e-mail dos hotéis de fora: %s", erro)
        robo._mensagem(f"Não consegui enviar o e-mail dos hotéis de fora: {erro}", "aviso")


def ultima_coleta() -> dict | None:
    with connect() as conn:
        linha = conn.execute("SELECT * FROM credito_coletas WHERE concluida_em IS NOT NULL "
                             "ORDER BY id DESC LIMIT 1").fetchone()
    if not linha:
        return None
    dados = dict(linha)
    dados["falhas"] = json.loads(dados.pop("falhas_json") or "{}")
    dados["hoteis"] = json.loads(dados.pop("hoteis_json") or "[]")
    return dados


# ------------------------------------------------------------------ lista
def listar(hoje: date | None = None) -> list[dict]:
    """Reservas da última coleta de cada hotel, com as marcas ativas e a
    conferência aberta (divergente) da mesma reserva, se houver."""
    with connect() as conn:
        # Canal fora do Crédito sai da tela já, sem esperar a próxima coleta.
        reservas = [dict(l) for l in conn.execute(
            "SELECT * FROM credito_reservas ORDER BY check_in, hotel, hospede")
            if regras.considerada(l["canal"], l["empresa"])]
        marcas: dict[tuple, dict] = {}
        for l in conn.execute("SELECT * FROM credito_marcas WHERE ativa=1 ORDER BY id"):
            marcas[(l["hotel"], l["voucher"], l["tipo"])] = _marca_publica(l)
        # Anotação sendo tirada do HITS depois de desfeita: a linha mostra o andamento.
        removendo: dict[tuple, dict] = {}
        for l in conn.execute("SELECT * FROM credito_marcas WHERE ativa=0 AND hits IN "
                              "('remover', 'removendo', 'erro') ORDER BY id"):
            removendo[(l["hotel"], l["voucher"])] = _marca_publica(l)
        divergentes = {l["voucher"]: dict(l) for l in conn.execute("""
            SELECT c.localizador, c.voucher, c.detalhe, c.conferido_em FROM conferencias c
            JOIN (SELECT localizador, MAX(id) AS id FROM conferencias GROUP BY localizador) u ON u.id = c.id
            WHERE c.resultado = 'divergente' AND c.voucher IS NOT NULL""")}
    for r in reservas:
        r["cobrada"] = marcas.get((r["hotel"], r["voucher"], "cobrado"))
        r["cartao_invalido"] = marcas.get((r["hotel"], r["voucher"], "cartao_invalido"))
        r["desfeita"] = removendo.get((r["hotel"], r["voucher"]))
        r["cobrar_agora"] = regras.cobrar_agora(r, bool(r["cobrada"]), hoje)
        r["conferencia"] = divergentes.get(r["voucher"])
    return reservas


def _marca_publica(linha) -> dict:
    return {k: linha[k] for k in ("id", "tipo", "linha", "usuario", "marcada_em", "hits", "hits_detalhe",
                                  "hits_em", "ativa", "recepcao")}


# ------------------------------------------------------------------ marcas
def marcar(usuario: str, hotel: str, voucher: str, tipo: str, hoje: date | None = None,
           recepcao: bool = False) -> dict:
    """"Já cobrei" (tipo cobrado; `recepcao`: foi a recepção que cobrou) ou
    "Cartão inválido". "Já cobrei" numa reserva com cartão inválido desfaz o
    cartão inválido (a linha sai do HITS)."""
    if tipo not in regras.TIPOS_MARCA:
        raise ValueError("Marca desconhecida.")
    if recepcao and tipo != "cobrado":
        raise ValueError("Só a cobrança pode ser marcada como feita pela recepção.")
    linha = regras.linha_observacao(tipo, hoje or date.today(), usuario, recepcao)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        reserva = conn.execute("SELECT * FROM credito_reservas WHERE hotel=? AND voucher=?",
                               (hotel, voucher)).fetchone()
        if reserva is None:
            raise LookupError("Essa reserva não está na lista do Crédito.")
        if _ativa(conn, hotel, voucher, tipo):
            raise ValueError("Essa reserva já tem essa marca.")
        if tipo == "cobrado":
            invalido = _ativa(conn, hotel, voucher, "cartao_invalido")
            if invalido:
                if invalido["hits"] in ("anotando", "removendo"):
                    raise MarcaOcupada("O robô está anotando o cartão inválido desta reserva no HITS. "
                                       "Espere terminar (cerca de 1 min).")
                _desfazer(conn, invalido, usuario)
        if tipo == "cobrado" and reserva["situacao"] not in regras.A_COBRAR:
            _acompanhar_paga(conn, reserva)
        hits, detalhe = ("anotar", None) if anotar_no_hits() else ("descartada", SO_NO_SISTEMA)
        marca_id = conn.execute("""
            INSERT INTO credito_marcas(hotel, voucher, tipo, linha, usuario, marcada_em, hits, hits_detalhe,
                hospede, empresa, check_in, valor, situacao, recepcao)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (hotel, voucher, tipo, linha, usuario, now(), hits, detalhe, reserva["hospede"], reserva["empresa"],
             reserva["check_in"], reserva["valor"], reserva["situacao"], int(recepcao))).lastrowid
    disparar_escrita(usuario)
    return {"id": marca_id, "linha": linha}


def desfazer(usuario: str, hotel: str, voucher: str, tipo: str) -> None:
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        marca = _ativa(conn, hotel, voucher, tipo)
        if marca is None:
            raise LookupError("Essa reserva não tem essa marca.")
        if marca["hits"] in ("anotando", "removendo"):
            raise MarcaOcupada("O robô está anotando esta reserva no HITS agora. Espere terminar (cerca de 1 min).")
        _desfazer(conn, marca, usuario)
        if tipo == "cobrado":
            _tirar_paga_do_acompanhamento(conn, hotel, voucher)
    disparar_escrita(usuario)


# "Já cobrei" numa reserva que a coleta já trouxe com crédito (pedido de 2026-12-21):
# a equipe cobrou antes de a coleta passar. Ela entra no acompanhamento, com
# situacao_inicial "paga", para contar nos relatórios como cobrada; desfazer tira.
def _acompanhar_paga(conn, reserva) -> None:
    agora = now()
    conn.execute("""
        INSERT OR IGNORE INTO credito_acompanhamento(hotel, voucher, localizador, hospede, empresa, canal,
            check_in, valor, identificada_em, situacao_inicial, situacao, paga_em, atualizado_em)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'paga', 'paga', ?, ?)""",
        (reserva["hotel"], reserva["voucher"], reserva["localizador"], reserva["hospede"], reserva["empresa"],
         reserva["canal"], reserva["check_in"], reserva["valor"], agora, reserva["coletado_em"], agora))


def _tirar_paga_do_acompanhamento(conn, hotel: str, voucher: str) -> None:
    if not _ativa(conn, hotel, voucher, "cobrado") and not _ativa(conn, hotel, voucher, "cartao_invalido"):
        conn.execute("DELETE FROM credito_acompanhamento WHERE hotel=? AND voucher=? AND situacao_inicial='paga'",
                     (hotel, voucher))


def repetir(usuario: str, marca_id: int) -> None:
    """Marca que deu erro no HITS: tenta de novo (anotar, se ainda vale; tirar, se foi desfeita)."""
    with connect() as conn:
        marca = conn.execute("SELECT * FROM credito_marcas WHERE id=?", (marca_id,)).fetchone()
        if marca is None or marca["hits"] != "erro":
            raise LookupError("Nada a repetir nessa marca.")
        if not anotar_no_hits():
            raise ValueError("A anotação no HITS está desligada (CREDITO_ANOTAR_HITS).")
        conn.execute("UPDATE credito_marcas SET hits=?, hits_detalhe=NULL WHERE id=?",
                     ("anotar" if marca["ativa"] else "remover", marca_id))
    disparar_escrita(usuario)


def _ativa(conn, hotel: str, voucher: str, tipo: str):
    return conn.execute("SELECT * FROM credito_marcas WHERE hotel=? AND voucher=? AND tipo=? AND ativa=1 "
                        "ORDER BY id DESC LIMIT 1", (hotel, voucher, tipo)).fetchone()


def _desfazer(conn, marca, usuario: str) -> None:
    # Ainda não foi ao HITS (ou nunca iria): só descarta. Já foi (ou deu erro no meio): tira a linha.
    novo = "descartada" if marca["hits"] in ("anotar", "descartada") else "remover"
    conn.execute("UPDATE credito_marcas SET ativa=0, desfeita_por=?, desfeita_em=?, hits=?, hits_detalhe=NULL "
                 "WHERE id=?", (usuario, now(), novo, marca["id"]))


# ------------------------------------------------------ anotações no HITS
def pendentes_hits() -> list[int]:
    with connect() as conn:
        return [l["id"] for l in conn.execute(
            "SELECT id FROM credito_marcas WHERE hits IN ('anotar', 'remover') ORDER BY id")]


def disparar_escrita(usuario: str) -> bool:
    """Põe o robô das anotações para trabalhar, se houver o que gravar. Se
    ele já está rodando, ele mesmo pega o que entrou na fila. Com a anotação
    desligada (anotar_no_hits), não abre o HITS."""
    if not anotar_no_hits():
        return False
    pendentes = pendentes_hits()
    if not pendentes:
        return False
    try:
        robo.ROBOS["credito_hits"].disparar("credito_hits", usuario, len(pendentes), executar_escrita, usuario)
    except robo.RoboOcupado:
        return False
    return True


def _ao_terminar_escrita() -> None:
    # Só depois de um trabalho que terminou bem: se o HITS nem abriu, repetir
    # na hora viraria um laço. Aí a fila espera o botão "Anotar pendentes".
    estado = robo.ROBOS["credito_hits"].estado
    if estado.get("erro") is None and not estado.get("parar"):
        disparar_escrita("Automático")


robo.ROBOS["credito_hits"].ao_terminar = _ao_terminar_escrita


def executar_escrita(usuario: str) -> str:
    with robo._no_robo("credito_hits"):
        return _escrever(usuario)


def _proxima() -> dict | None:
    """Pega a próxima marca da fila e já a põe como "anotando"/"removendo"."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        marca = conn.execute("SELECT * FROM credito_marcas WHERE hits IN ('anotar', 'remover') "
                             "ORDER BY id LIMIT 1").fetchone()
        if marca is None:
            return None
        andamento = "anotando" if marca["hits"] == "anotar" else "removendo"
        conn.execute("UPDATE credito_marcas SET hits=?, hits_em=? WHERE id=?", (andamento, now(), marca["id"]))
        return {**dict(marca), "acao": marca["hits"]}


def _gravar_estado(marca_id: int, hits: str, detalhe: str | None) -> None:
    with connect() as conn:
        conn.execute("UPDATE credito_marcas SET hits=?, hits_detalhe=?, hits_em=? WHERE id=?",
                     (hits, detalhe, now(), marca_id))


def _escrever(usuario: str) -> str:
    problemas = robo.validar_configuracao()
    if problemas:
        raise RuntimeError("Configuração do HITS: " + "; ".join(problemas))
    finais = {"anotado": 0, "removido": 0, "erro": 0}
    feitos = 0
    with robo._vez_no_hits():
        robo._mensagem("Abrindo o HITS…")
        with robo.abrir_hits() as sistema:
            while not robo._parada_pedida():
                marca = _proxima()
                if marca is None:
                    break
                estado = _escrever_uma(sistema, marca)
                finais[estado] = finais.get(estado, 0) + 1
                feitos += 1
                robo._atualizar(feitos=feitos, total=feitos + len(pendentes_hits()))
    partes = ", ".join(f"{n} {rotulo}" for rotulo, n in (("anotada(s)", finais["anotado"]),
                                                          ("retirada(s)", finais["removido"]),
                                                          ("com erro", finais["erro"])) if n)
    return f"Anotações do Crédito no HITS: {feitos}" + (f" — {partes}." if partes else ".")


def _escrever_uma(sistema, marca: dict) -> str:
    hotel, voucher, linha = marca["hotel"], marca["voucher"], marca["linha"]
    anotar = marca["acao"] == "anotar"
    robo._atualizar(atual={"localizador": voucher, "hotel": hotel})
    robo._mensagem(f"{'Anotando' if anotar else 'Tirando'} no HITS {voucher} — {hotel}: {linha}")
    funcao = sistema.anotar_observacao_reserva if anotar else sistema.remover_linha_observacao_reserva
    try:
        modo = com_retry(hits_config.TENTATIVAS, hits_config.ESPERA_INICIAL_SEGUNDOS)(funcao)(voucher, hotel, linha)
    except Exception as erro:  # noqa: BLE001 — registra e segue para a próxima
        if robo.navegador_fechado(erro):
            # Sem navegador as próximas falhariam igual: esta volta para a fila.
            _gravar_estado(marca["id"], marca["acao"], None)
            raise robo.NavegadorFechado(str(erro)) from erro
        detalhe = str(erro) or erro.__class__.__name__
        _gravar_estado(marca["id"], "erro", detalhe)
        registrar_log("ocorrencia", f"Crédito: não {'anotei' if anotar else 'tirei'} \"{linha}\" no HITS — {detalhe}",
                      voucher=voucher, hotel=hotel, usuario=marca["usuario"])
        robo._mensagem(f"{voucher}: {detalhe}", "erro")
        return "erro"
    textos = {"editada": "anotado na Observação Recepção", "nova": "anotado numa Observação Recepção nova",
              "ja_existia": "já estava anotado", "removida": "tirado da observação",
              "excluida": "observação só com essa linha excluída", "nao_tinha": "já não estava na observação"}
    detalhe = textos.get(modo, str(modo))
    estado = "anotado" if anotar else "removido"
    _gravar_estado(marca["id"], estado, detalhe)
    quem = marca["usuario"] if anotar else (marca.get("desfeita_por") or marca["usuario"])
    registrar_log("credito", f"\"{linha}\": {detalhe}.", voucher=voucher, hotel=hotel, usuario=quem)
    robo._mensagem(f"{voucher}: {detalhe}.")
    return estado


# --------------------------------------------------------------- cobranças
RECEPCAO = "Recepção"


def cobrancas(dia: str) -> dict:
    """Relatório "quem cobrou o quê" no dia `dia` (AAAA-MM-DD): marcas "Já cobrei"
    feitas no dia que continuam valendo, e o total por pessoa."""
    try:
        datetime.strptime(dia, "%Y-%m-%d")
    except ValueError as erro:
        raise ValueError("Data inválida.") from erro
    with connect() as conn:
        linhas = [dict(l) for l in conn.execute("""
            SELECT m.id, m.hotel, m.voucher, m.usuario, m.marcada_em, m.hospede, m.empresa, m.check_in, m.valor,
                COALESCE(a.situacao, m.situacao) AS situacao, m.hits, m.recepcao
            FROM credito_marcas m
            LEFT JOIN credito_acompanhamento a ON a.hotel=m.hotel AND a.voucher=m.voucher
            WHERE m.tipo='cobrado' AND m.ativa=1 AND substr(m.marcada_em, 1, 10)=?
            ORDER BY m.usuario COLLATE NOCASE, m.marcada_em""", (dia,))]
    pessoas: dict[str, dict] = {}
    for l in linhas:
        quem = RECEPCAO if l["recepcao"] else l["usuario"]   # as da recepção somam juntas
        p = pessoas.setdefault(quem, {"usuario": quem, "quantidade": 0, "valor": 0.0})
        p["quantidade"] += 1
        p["valor"] = round(p["valor"] + float(l["valor"] or 0), 2)
    return {"dia": dia, "cobrancas": linhas, "por_pessoa": list(pessoas.values()),
            "total": {"quantidade": len(linhas), "valor": round(sum(float(l["valor"] or 0) for l in linhas), 2)}}
