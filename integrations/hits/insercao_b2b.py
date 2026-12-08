"""Voucher B2B → reserva no HITS.

Modos (exatamente um):
  --simular                 não abre o HITS: mostra o que seria gravado e o que bloqueia
  --verificar-duplicidade   abre o HITS (janela visível) e só pesquisa o localizador
  --criar --confirmo-escrita  numa só sessão do navegador: duplicidade →
                            inserção → correção → conferência final (relê a
                            reserva, compara com o voucher e edita o que sabe)
  --cancelar --confirmo-escrita  e-mail de cancelamento do portal: acha a
                            reserva pelo localizador, confere hotel e check-in
                            e cancela no HITS

Origem do voucher: --arquivo voucher.pdf [--assunto "..."] ou o Outlook
(--pasta, --id-email, --nao-lido), com as mesmas regras do relatório.
Reserva concluída vinda do Outlook: o e-mail é marcado como lido (a menos de
--manter-nao-lido). Duplicada, bloqueada ou com erro continua não lida.

Exemplos:
  python -m integrations.hits.insercao_b2b --simular --arquivo data/vouchers/x.pdf
  python -m integrations.hits.insercao_b2b --verificar-duplicidade --pasta B2B --id-email <EntryID>
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from integrations.outlook.privacy import mascarar_email, mascarar_nome

from . import config
from .adaptador_b2b import PedidoCancelamento, ResultadoAdaptacao, adaptar, adaptar_cancelamento, e_cancelamento
from .erros import ErroDuplicado, ErroSistema, ErroTemporario, ErroValidacao, ReservaCancelada
from .limpeza import limpar_capturas_antigas
from .registro import NAO_TOCAR, RETOMAR_CONFERENCIA, RETOMAR_CORRECAO, Registro
from .regras import texto_observacao
from .reserva import Reserva
from .retry import com_retry

log = logging.getLogger("integrations.hits.insercao_b2b")

SAIDA_OK, SAIDA_BLOQUEADA, SAIDA_ERRO = 0, 3, 4


# ------------------------------------------------------------ orquestração
def inserir(reserva: Reserva, sistema, registro: Registro, tentativas: int | None = None,
            espera_s: float | None = None, refazer_sobre: tuple[str, ...] = (),
            repetir_incerta: bool = False) -> str:
    """Cria (se preciso) e corrige a reserva. Devolve o status final do registro.

    Nunca recria: se o registro já tem voucher, só retoma a correção; depois
    do clique de confirmação, erro vira "incerta" e exige conferência.

    `repetir_incerta` (pedido de 2026-12-08, só pelo botão da linha, depois de
    a equipe conferir no HITS): "incerta" com voucher retoma a correção; sem
    voucher, cria de novo (a checagem de duplicidade pelo localizador segue).
    """
    tempos: dict[str, float] = {}
    tentativas = config.TENTATIVAS if tentativas is None else tentativas
    espera_s = config.ESPERA_INICIAL_SEGUNDOS if espera_s is None else espera_s
    localizador = reserva.localizador_canal()
    hotel = reserva.dados.get("hotel", "")
    anterior = registro.obter(localizador)

    if refazer_sobre:
        # Recriação pedida pelo usuário sobre reserva(s) já CANCELADA(s) no
        # HITS (ex.: reserva de teste criada em categoria errada). O registro
        # local só pode apontar para um voucher da lista; o robô confere no
        # HITS que todos os vouchers do localizador estão Cancelados.
        if anterior and anterior.get("voucher") and anterior["voucher"] not in refazer_sobre:
            raise ErroDuplicado(
                f"O registro local aponta o voucher {anterior['voucher']}, fora de --refazer-sobre-cancelada."
            )
        reserva.dados["refazer_sobre_canceladas"] = list(refazer_sobre)
        anterior = None

    if repetir_incerta and anterior and anterior["status"] == "incerta":
        if anterior.get("voucher"):
            log.warning("Reserva incerta com voucher %s: retomando a correção, sem recriar.", anterior["voucher"])
            anterior = {**anterior, "status": "correcao_pendente"}
        else:
            log.warning("Repetindo a inserção do localizador %s (incerta, sem voucher), a pedido.", localizador)
            anterior = None

    if anterior and anterior["status"] in NAO_TOCAR:
        log.info("Localizador %s já está '%s' (voucher %s); nada a fazer.",
                 localizador, anterior["status"], anterior.get("voucher"))
        return anterior["status"]

    retomar_so_conferencia = bool(anterior and anterior["status"] in RETOMAR_CONFERENCIA
                                  and anterior.get("voucher"))
    if retomar_so_conferencia:
        voucher = anterior["voucher"]
        log.info("Retomando só a conferência do voucher %s (criada e corrigida antes).", voucher)
    elif anterior and anterior["status"] in RETOMAR_CORRECAO and anterior.get("voucher"):
        voucher = anterior["voucher"]
        log.info("Retomando a correção do voucher %s (sem recriar).", voucher)
    else:
        inicio = time.perf_counter()
        try:
            voucher = com_retry(tentativas, espera_s)(sistema.criar_reserva)(reserva)
        except ErroDuplicado as erro:
            registro.registrar(localizador, "duplicada", str(erro), hotel=hotel)
            raise
        except ErroValidacao as erro:
            registro.registrar(localizador, "bloqueada", str(erro), hotel=hotel)
            raise
        except ErroSistema as erro:
            status = "incerta" if getattr(sistema, "_confirmacao_criacao_disparada", False) else "erro"
            registro.registrar(localizador, status, str(erro), hotel=hotel)
            raise
        except ErroTemporario as erro:
            registro.registrar(localizador, "erro", str(erro), hotel=hotel)
            raise
        # Categoria em que o HITS ficou (pode ser upgrade da vendida): a
        # interface mostra quando difere do voucher.
        reserva.dados["categoria_alocada"] = getattr(sistema, "categoria_hits", None) or ""
        reserva.dados["categoria_alocada_codigo"] = getattr(sistema, "categoria_codigo", None) or ""
        registro.registrar(localizador, "criada", "Reserva criada; correção em seguida.",
                           hotel=hotel, voucher=voucher, dados=_dados_sem_auditoria(reserva))
        log.info("Reserva criada: voucher %s.", voucher)
        tempos["duplicidade+inserção"] = time.perf_counter() - inicio

    if not retomar_so_conferencia:
        inicio = time.perf_counter()
        try:
            # A aba fica aberta: a conferência segue na mesma reserva, sem pesquisar de novo.
            com_retry(tentativas, espera_s)(sistema.corrigir_reserva)(
                voucher, reserva, sistema.usou_fallback_luxo, sistema.motivo_fallback, sistema.usou_fallback_twin,
                fechar_aba=False,
            )
        except ReservaCancelada as erro:
            registro.registrar(localizador, "cancelada", str(erro), voucher=voucher)
            raise
        except (ErroTemporario, ErroSistema, ErroValidacao) as erro:
            registro.registrar(localizador, "correcao_pendente", f"Correção falhou: {erro}", voucher=voucher)
            raise
        tempos["correção"] = time.perf_counter() - inicio

    inicio = time.perf_counter()
    try:
        conferencia = com_retry(tentativas, espera_s)(sistema.conferir_reserva)(voucher, reserva)
    except ReservaCancelada as erro:
        registro.registrar(localizador, "cancelada", str(erro), voucher=voucher)
        raise
    except (ErroTemporario, ErroSistema, ErroValidacao) as erro:
        registro.registrar(localizador, "conferir", f"Criada e corrigida, mas a conferência falhou: {erro}",
                           voucher=voucher)
        raise
    tempos["conferência"] = time.perf_counter() - inicio
    log.info("Tempos: %s.", ", ".join(f"{etapa} {s:.0f} s" for etapa, s in tempos.items()))

    # A conferência relê o que ficou gravado: vale mais que a verificação feita durante o preenchimento.
    verificacao = {**sistema.obter_verificacao(), **conferencia}
    divergentes = sorted(c for c, (_, _, st) in verificacao.items() if st == "divergente")
    corrigidos = sorted(c for c, (_, _, st) in conferencia.items() if st == "corrigido")
    extra = f" Corrigido na conferência: {corrigidos}." if corrigidos else ""
    if divergentes:
        registro.registrar(localizador, "conferir",
                           f"Conferência: divergente em {divergentes} — editar no HITS.{extra}", voucher=voucher)
        return "conferir"
    registro.registrar(localizador, "concluida", f"Concluída e conferida.{extra}", voucher=voucher)
    return "concluida"


def _dados_sem_auditoria(reserva: Reserva) -> dict:
    """Dados para o registro, sem a auditoria (links, avisos de extração).
    Só o documento de origem fica: é o caminho do PDF que a conferência
    avulsa precisa para conferir (e reanexar) o anexo."""
    dados = {k: v for k, v in reserva.dados.items() if k != "auditoria"}
    documento = (reserva.dados.get("auditoria") or {}).get("documento")
    if documento:
        dados["auditoria"] = {"documento": documento}
    return dados


# ------------------------------------------------------------- apresentação
def resumo_simulacao(resultado: ResultadoAdaptacao, revelar: bool = False) -> dict:
    reserva = resultado.reserva
    if reserva is None:
        return {"pode_gravar": False, "bloqueios": resultado.bloqueios}
    dados = reserva.dados
    nome = dados.get("nome_hospede", "")
    email = dados.get("email_hospede", "")
    return {
        "pode_gravar": resultado.pode_gravar,
        "bloqueios": resultado.bloqueios,
        "avisos": resultado.avisos,
        "hits": {
            "hotel": dados.get("hotel") or f"(não resolvido: {dados.get('hotel_voucher')!r})",
            "localizador_canal": reserva.localizador_canal(),
            "canal_vendas": reserva.canal_vendas(),
            "contato_nome": nome if revelar else mascarar_nome(nome),
            "contato_email": email if revelar else mascarar_email(email),
            "empresa": dados.get("empresa") if revelar else mascarar_nome(dados.get("empresa", "")),
            "empresa_cnpj_final": (dados.get("empresa_cnpj") or "")[-4:],
            "check_in": dados.get("data_entrada"),
            "check_out": dados.get("data_saida"),
            "hospedes": dados.get("qtd_hospedes"),
            "composicao": dados.get("tipo_quarto"),
            "categoria": dados.get("categoria_voucher"),
            "valor_total": dados.get("valor"),
            "anexa_pdf": bool(_pdf_disponivel(reserva)),
            # A categoria do HITS só se sabe na busca de disponibilidade; aqui
            # a observação sai com o texto do voucher.
            "observacao": texto_observacao(reserva, categoria_usada="(definida na busca)", valor_diaria=""),
        },
    }


def _pdf_disponivel(reserva: Reserva):
    try:
        return reserva.arquivo_pdf_b2b()
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------- CLI
def marcar_email_se_concluida(status: str, entry_id: str | None, marcar=None) -> bool:
    """Marca o e-mail de origem como lido só quando a reserva ficou
    "concluida". Falha no Outlook vira aviso: a reserva já está no HITS."""
    if status != "concluida" or not entry_id:
        return False
    marcar = marcar or _marcar_no_outlook
    try:
        marcar(entry_id)
    except Exception as erro:  # noqa: BLE001 — não desfaz a reserva gravada
        log.warning("Reserva concluída, mas não consegui marcar o e-mail como lido: %s", erro)
        return False
    log.info("E-mail de origem marcado como lido.")
    return True


def _marcar_no_outlook(entry_id: str) -> None:
    from integrations.outlook.config import OutlookConfig
    from integrations.outlook.outlook_classic import OutlookClassicReader

    reader = OutlookClassicReader(OutlookConfig.from_env().mailbox_name)
    try:
        reader.marcar_como_lido(entry_id)
    finally:
        reader.fechar()


def _ler_voucher(args) -> tuple[dict, str | None]:
    """Devolve (dados do voucher, EntryID do e-mail de origem ou None)."""
    if args.arquivo:
        from integrations.vouchers.b2b_reservas.processor import processar_pdf_local

        _mensagem, dados = processar_pdf_local(args.arquivo, assunto=args.assunto or "")
        return dados, None
    from integrations.outlook.config import OutlookConfig
    from integrations.outlook.outlook_classic import OutlookClassicReader
    from integrations.outlook.selecao import selecionar_voucher

    cfg = OutlookConfig.from_env()
    reader = OutlookClassicReader(cfg.mailbox_name)
    try:
        mensagem, dados, _links = selecionar_voucher(
            reader, cfg, pasta=args.pasta, id_email=args.id_email, somente_nao_lidos=args.nao_lido)
        return dados, mensagem.id or None
    finally:
        reader.fechar()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Voucher B2B → reserva no HITS.")
    modo = parser.add_mutually_exclusive_group(required=True)
    modo.add_argument("--simular", action="store_true", help="Não abre o HITS.")
    modo.add_argument("--verificar-duplicidade", action="store_true", help="Abre o HITS e só pesquisa o localizador.")
    modo.add_argument("--criar", action="store_true", help="Cria e corrige a reserva no HITS.")
    modo.add_argument("--cancelar", action="store_true", help="Cancela no HITS (e-mail de cancelamento do portal).")
    parser.add_argument("--confirmo-escrita", action="store_true", help="Obrigatório com --criar e --cancelar.")
    parser.add_argument("--motivo", help="Com --cancelar: motivo do cancelamento no HITS "
                                         "(padrão HITS_MOTIVO_CANCELAMENTO).")
    parser.add_argument("--arquivo", help="Voucher PDF local em vez do Outlook.")
    parser.add_argument("--assunto", help="Assunto do e-mail (completa o check-in, se faltar no PDF).")
    parser.add_argument("--pasta", help="Pasta do Outlook dentro da Caixa de Entrada.")
    parser.add_argument("--id-email", help="EntryID da mensagem do Outlook.")
    parser.add_argument("--nao-lido", action="store_true", help="Usa o único e-mail não lido da pasta.")
    parser.add_argument("--mostrar-dados-pessoais", action="store_true")
    parser.add_argument("--manter-nao-lido", action="store_true",
                        help="Com --criar: não marca o e-mail como lido depois de concluir.")
    parser.add_argument("--refazer-sobre-cancelada", metavar="VOUCHER", action="append", default=[],
                        help="Com --criar: recria mesmo que o localizador já tenha este voucher, "
                             "desde que ele esteja Cancelado no HITS (o robô confere).")
    args = parser.parse_args(argv)
    if (args.criar or args.cancelar) and not args.confirmo_escrita:
        parser.error("--criar e --cancelar gravam no HITS: repita com --confirmo-escrita.")
    if args.refazer_sobre_cancelada and not args.criar:
        parser.error("--refazer-sobre-cancelada só vale com --criar.")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S", stream=sys.stdout)
    limpar_capturas_antigas()
    try:
        voucher, id_email_origem = _ler_voucher(args)
    except Exception as erro:  # noqa: BLE001 — mensagem curta, sem stack com dados
        print(f"Não consegui ler o voucher: {erro}", file=sys.stderr)
        return SAIDA_ERRO
    if e_cancelamento(voucher) or args.cancelar:
        return _cancelar_pela_cli(args, voucher, id_email_origem)
    resultado = adaptar(voucher)
    print(json.dumps(resumo_simulacao(resultado, args.mostrar_dados_pessoais), ensure_ascii=False, indent=2))
    if args.simular:
        return SAIDA_OK if resultado.pode_gravar else SAIDA_BLOQUEADA
    if not resultado.pode_gravar:
        print("Bloqueada: nada foi aberto no HITS. Resolva os bloqueios acima.", file=sys.stderr)
        if resultado.reserva and resultado.reserva.localizador_canal():
            registro = Registro()
            registro.registrar(resultado.reserva.localizador_canal(), "bloqueada", "; ".join(resultado.bloqueios),
                               hotel=resultado.reserva.dados.get("hotel", ""))
            registro.fechar()
        return SAIDA_BLOQUEADA

    problemas = config.validar_configuracao()
    if problemas:
        print("Configuração: " + "; ".join(problemas), file=sys.stderr)
        return SAIDA_ERRO

    from .sistema_reservas import SistemaReservas

    reserva = resultado.reserva
    inicio_sessao = time.perf_counter()
    with SistemaReservas() as sistema:
        if args.verificar_duplicidade:
            try:
                vouchers = sistema.verificar_duplicidade(reserva)
            except (ErroTemporario, ErroSistema, ErroValidacao) as erro:
                print(f"Verificação não concluída: {erro}", file=sys.stderr)
                return SAIDA_ERRO
            if vouchers:
                print(f"JÁ EXISTE no HITS: localizador {reserva.localizador_canal()} → voucher(s) {', '.join(vouchers)}")
            else:
                print(f"LIVRE: nenhum registro no HITS com o localizador {reserva.localizador_canal()}.")
            return SAIDA_OK

        registro = Registro()
        try:
            status = inserir(reserva, sistema, registro,
                             refazer_sobre=tuple(v.strip() for v in args.refazer_sobre_cancelada if v.strip()))
        except (ErroDuplicado, ErroTemporario, ErroSistema, ErroValidacao) as erro:
            situacao = registro.obter(reserva.localizador_canal()) or {}
            print(f"Não concluída ({situacao.get('status')}, voucher {situacao.get('voucher')}): {erro}",
                  file=sys.stderr)
            if sistema.ultimo_screenshot:
                print(f"Screenshot: {sistema.ultimo_screenshot}", file=sys.stderr)
            return SAIDA_ERRO
        finally:
            registro.fechar()
        situacao = Registro()
        final = situacao.obter(reserva.localizador_canal())
        situacao.fechar()
        print(f"Resultado: {status} — voucher {final.get('voucher')} — {final.get('detalhe')}")
        print(f"Tempo total da sessão: {time.perf_counter() - inicio_sessao:.0f} s")
        if not args.manter_nao_lido:
            marcar_email_se_concluida(status, id_email_origem)
        return SAIDA_OK


# ------------------------------------------------------------ cancelamento
ROTULOS_CANCELAMENTO = {
    "cancelada": "Reserva cancelada no HITS.",
    "ja_cancelada": "A reserva já estava Cancelada no HITS; nada feito.",
    "nao_encontrada": "Nenhuma reserva ativa com este localizador no HITS (já cancelada ou nunca lançada); nada feito.",
}


def cancelar(pedido: PedidoCancelamento, sistema, registro: Registro, motivo: str | None = None) -> dict:
    """Cancela no HITS e anota no registro do robô. Devolve o resultado de
    SistemaReservas.cancelar_reserva com "detalhe" (texto para log)."""
    anterior = registro.obter(pedido.localizador) or {}
    if anterior.get("status") == "cancelada":
        log.info("Localizador %s já está cancelado no registro do robô; nada a fazer.", pedido.localizador)
        return {"resultado": "ja_cancelada", "voucher": anterior.get("voucher"), "status": "Cancelada",
                "detalhe": "Já cancelada pelo robô antes; nada feito.", "trabalhou": False}
    try:
        resultado = sistema.cancelar_reserva(pedido.localizador, pedido.hotel, pedido.check_in, motivo)
    except (ErroTemporario, ErroSistema, ErroValidacao) as erro:
        # Antes do clique de confirmação nada mudou no HITS: o registro fica
        # como estava (a fila e o log guardam o erro). Depois dele, incerta.
        if getattr(sistema, "_cancelamento_disparado", False):
            registro.registrar(pedido.localizador, "incerta", f"Cancelamento enviado, resultado não confirmado: {erro}",
                               hotel=pedido.hotel)
        raise
    detalhe = ROTULOS_CANCELAMENTO[resultado["resultado"]]
    if resultado["resultado"] == "cancelada":
        detalhe = f"{detalhe} Motivo: {motivo or config.MOTIVO_CANCELAMENTO}."
    registro.registrar(pedido.localizador, "cancelada", f"E-mail de cancelamento do portal. {detalhe}",
                       hotel=pedido.hotel, voucher=resultado.get("voucher"))
    return {**resultado, "detalhe": detalhe, "trabalhou": True}


def _cancelar_pela_cli(args, voucher: dict, id_email_origem: str | None) -> int:
    pedido = adaptar_cancelamento(voucher)
    print(json.dumps({"cancelamento": {"localizador": pedido.localizador, "hotel": pedido.hotel or
                                       f"(não resolvido: {pedido.hotel_voucher!r})",
                                       "check_in": pedido.check_in, "check_out": pedido.check_out,
                                       "bloqueios": pedido.bloqueios}}, ensure_ascii=False, indent=2))
    if not pedido.pode_cancelar:
        print("Bloqueada: nada foi aberto no HITS.", file=sys.stderr)
        return SAIDA_BLOQUEADA
    if not args.cancelar:
        print("E-mail de cancelamento: para cancelar no HITS use --cancelar --confirmo-escrita.")
        return SAIDA_OK
    problemas = config.validar_configuracao()
    if problemas:
        print("Configuração: " + "; ".join(problemas), file=sys.stderr)
        return SAIDA_ERRO

    from .sistema_reservas import SistemaReservas

    registro = Registro()
    try:
        with SistemaReservas() as sistema:
            resultado = cancelar(pedido, sistema, registro, args.motivo)
    except (ErroTemporario, ErroSistema, ErroValidacao) as erro:
        print(f"Cancelamento não concluído: {erro}", file=sys.stderr)
        return SAIDA_ERRO
    finally:
        registro.fechar()
    print(f"Resultado: {resultado['resultado']} — voucher {resultado.get('voucher')} — {resultado['detalhe']}")
    if not args.manter_nao_lido:
        marcar_email_se_concluida("concluida", id_email_origem)
    return SAIDA_OK


if __name__ == "__main__":
    raise SystemExit(main())
