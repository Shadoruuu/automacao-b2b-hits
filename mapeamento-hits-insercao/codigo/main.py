"""REFERÊNCIA (não executável neste projeto): orquestração Coobrastur do projeto
de origem, mantida para consulta. Depende de módulos que não existem aqui
(nucleo.*, automacao_insercao.*). O robô e os seletores foram movidos para
integrations/hits/; a inserção B2B deste projeto é integrations/hits/insercao_b2b.py.
"""
"""Ponto de entrada: monitora a pasta de e-mails e cadastra as reservas no sistema web.

Uso (a partir da raiz do projeto):
    python -m automacao_insercao.main             # roda continuamente, a cada INTERVALO_MINUTOS
    python -m automacao_insercao.main --uma-vez   # executa um único ciclo e encerra (útil para testes)
    python -m automacao_insercao.main --simular   # só lê e mostra o que extraiu: não abre o HITS nem marca e-mail

Sempre como módulo (-m): rodando "python automacao_insercao/main.py", a pasta
automacao_insercao/email/ esconde o módulo email do Python.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nucleo.config import settings
from nucleo.database.repositorio import Repositorio
from automacao_insercao.email import criar_cliente
from automacao_insercao.email.base import MensagemEmail
from automacao_insercao.notifier.notificador import notificar_erro
from automacao_insercao.parser import extractor
from automacao_insercao.parser.reserva import Reserva
from nucleo.utils.erros import ErroDuplicado, ErroSistema, ErroTemporario, ErroValidacao
from nucleo.utils.logger import obter_logger
from nucleo.utils.retry import com_retry
from automacao_insercao.web.sistema_reservas import SistemaReservas

log = obter_logger("main")


def processar_mensagem(
    mensagem: MensagemEmail, repo: Repositorio, sistema: SistemaReservas, tipo: str = "producao",
    extras: dict | None = None, reserva: Reserva | None = None, com_valor: bool = True,
) -> None:
    # `reserva` já montada (ex.: Coobrastur pelo e-mail "Nova Reserva", cujos
    # campos não vêm do texto de confirmação de sempre); sem ela, extrai do texto.
    if reserva is None:
        reserva = extractor.extrair(mensagem)
    # `extras`: dados que não vêm do texto (ex.: "categoria_nivel" do hotel,
    # calculado pela inserção da Coobrastur a partir do cadastro do HITS).
    reserva.dados.update(extras or {})

    faltantes = reserva.campos_faltantes()
    if not com_valor:
        faltantes = [c for c in faltantes if c != "valor"]   # Coobrastur pelo e-mail: valor vem depois
    if faltantes:
        raise ErroValidacao(f"Campos obrigatórios ausentes: {', '.join(faltantes)}")

    chave = reserva.chave_dedup()
    existente = repo.obter_reserva(chave)
    if existente and existente["status"] == "duplicado":
        log.info("Reserva duplicada ignorada (%s): %s", chave, reserva.resumo())
        return
    if existente and existente["status"] in ("sucesso", "sucesso_parcial", "alterado", "alteracao_parcial"):
        alterados = reserva.campos_alterados(existente["dados"])
        if not alterados:
            log.info("Reserva duplicada ignorada (%s): %s", chave, reserva.resumo())
            return
        _processar_alteracao(mensagem, repo, sistema, reserva, existente, alterados, tipo)
        return

    criar = com_retry(settings.TENTATIVAS, settings.ESPERA_INICIAL_SEGUNDOS)(sistema.criar_reserva)
    voucher = criar(reserva)

    # Grava o voucher assim que a reserva existe — se a correção abaixo falhar,
    # não perdemos o registro nem tentamos recriar a reserva do zero.
    repo.registrar_reserva(
        reserva, "sucesso", "Reserva cadastrada no sistema",
        voucher=voucher, categoria=sistema.categoria_usada, tipo=tipo,
    )
    log.info("Reserva cadastrada com sucesso: %s (voucher %s)", reserva.resumo(), voucher)

    try:
        corrigir = com_retry(settings.TENTATIVAS, settings.ESPERA_INICIAL_SEGUNDOS)(sistema.corrigir_reserva)
        corrigir(voucher, reserva, sistema.usou_fallback_luxo, sistema.motivo_fallback, sistema.usou_fallback_twin,
                 com_valor=com_valor)
    except (ErroTemporario, ErroSistema) as erro:
        detalhe = f"Reserva cadastrada (voucher {voucher}), mas a correção pós-criação (diária/observação/Gestor de Canal) falhou: {erro}"
        repo.registrar_reserva(
            reserva, "sucesso_parcial", detalhe,
            voucher=voucher, categoria=sistema.categoria_usada, tipo=tipo,
        )
        notificar_erro(
            f"Reserva {voucher} cadastrada, correção pendente",
            f"Assunto: {mensagem.assunto}\nVoucher: {voucher}\nMotivo: {erro}",
            anexo=sistema.ultimo_screenshot,
        )

    if sistema.usou_fallback_luxo:
        notificar_erro(
            f"Reserva {voucher} cadastrada com item a CONFERIR",
            f"Hotel: {reserva.dados.get('hotel')}\nVoucher: {voucher}\nMotivo: {sistema.motivo_fallback}\n"
            "A observação da reserva já traz o aviso (CONFERIR ...).",
        )

    if sistema.usou_fallback_twin:
        notificar_erro(
            f"Reserva {voucher} cadastrada em Twin (sem categoria Casal disponível)",
            (
                f"Hotel: {reserva.dados.get('hotel')}\nVoucher: {voucher}\n"
                "Governança precisa montar a cama de casal (observação "
                "'MONTAR CASAL' já registrada na reserva)."
            ),
        )

    # Conferência pós-inserção: campos já lidos de volta durante criar_reserva/
    # corrigir_reserva (sem navegação extra) comparados com o e-mail.
    resultados_verificacao = sistema.obter_verificacao()
    repo.registrar_verificacao(chave, voucher, resultados_verificacao)
    divergentes = [
        campo for campo, (_, _, status) in resultados_verificacao.items() if status == "divergente"
    ]
    if divergentes:
        notificar_erro(
            f"Reserva {voucher} com divergências na verificação",
            (
                f"Assunto: {mensagem.assunto}\nVoucher: {voucher}\n"
                f"Campos divergentes: {divergentes}\nDetalhe: {resultados_verificacao}"
            ),
            anexo=sistema.ultimo_screenshot,
        )


def _processar_alteracao(
    mensagem: MensagemEmail,
    repo: Repositorio,
    sistema: SistemaReservas,
    reserva: Reserva,
    existente: dict,
    alterados: dict[str, tuple[str, str]],
    tipo: str,
) -> None:
    """Reserva já criada mudou por e-mail (mesmo Localizador do Canal, dados
    diferentes) — reaplica o que sabemos editar (valor da diária) e sinaliza
    o resto pra revisão manual, sem tentar recriar a reserva."""
    voucher = existente["voucher"]
    alterar = com_retry(settings.TENTATIVAS, settings.ESPERA_INICIAL_SEGUNDOS)(sistema.alterar_reserva)
    resultado = alterar(voucher, reserva, alterados)

    pendentes = [campo for campo, aplicado in resultado.items() if aplicado == "manual"]
    status = "alteracao_parcial" if pendentes else "alterado"
    detalhe = f"Alteração detectada: {alterados}. Aplicado: {resultado}."
    repo.registrar_reserva(reserva, status, detalhe, voucher=voucher, tipo=tipo)
    log.info("Reserva alterada (voucher %s): %s -> %s", voucher, alterados, resultado)

    if pendentes:
        notificar_erro(
            f"Reserva {voucher} alterada por e-mail — ação manual necessária",
            (
                f"Assunto: {mensagem.assunto}\nVoucher: {voucher}\n"
                f"Campos que mudaram mas não são editáveis automaticamente no HITS PMS: {pendentes}\n"
                f"Valores (novo, antigo): {alterados}"
            ),
            anexo=sistema.ultimo_screenshot,
        )


def _tratar_falha(
    repo: Repositorio,
    mensagem: MensagemEmail,
    status: str,
    detalhe: str,
    screenshot: str | None = None,
    tipo: str = "producao",
) -> None:
    """Registra a falha no banco, salva evidências e notifica — sem parar o loop."""
    log.error("Falha no e-mail %r: %s", mensagem.assunto, detalhe)
    reserva = extractor.extrair(mensagem)
    chave = f"inv:{mensagem.message_id}" if status == "invalido" else reserva.chave_dedup()
    repo.registrar_reserva(reserva, status, detalhe, chave=chave, tipo=tipo)
    notificar_erro(
        "E-mail de reserva incompleto" if status == "invalido" else "Erro ao cadastrar reserva",
        (
            f"Assunto: {mensagem.assunto}\n"
            f"Remetente: {mensagem.remetente}\n"
            f"Motivo: {detalhe}\n\n"
            f"Dados extraídos do e-mail:\n{reserva.como_json()}\n"
            + (f"\nScreenshot: {screenshot}" if screenshot else "")
        ),
        anexo=screenshot,
    )


def executar_ciclo(repo: Repositorio, tipo: str = "producao") -> None:
    cliente = criar_cliente()
    try:
        mensagens = cliente.buscar_novas()
    except ErroTemporario as erro:
        log.error("Falha ao ler a caixa de e-mail: %s", erro)
        return

    novas: list[MensagemEmail] = []
    for mensagem in mensagens:
        if repo.email_ja_processado(mensagem.message_id):
            cliente.marcar_processada(mensagem)  # já tratado antes; só faltava marcar
        else:
            novas.append(mensagem)

    log.info("%d e-mail(s) não lido(s) na pasta, %d novo(s) para processar.", len(mensagens), len(novas))
    if not novas:
        return

    with SistemaReservas(multi_propriedade=settings.SISTEMA_MULTI_PROPRIEDADE) as sistema:
        for mensagem in novas:
            try:
                processar_mensagem(mensagem, repo, sistema, tipo)
            except ErroValidacao as erro:
                _tratar_falha(repo, mensagem, "invalido", str(erro), tipo=tipo)
            except ErroDuplicado as erro:
                _tratar_falha(repo, mensagem, "duplicado", str(erro), sistema.ultimo_screenshot, tipo=tipo)
            except (ErroTemporario, ErroSistema) as erro:
                _tratar_falha(repo, mensagem, "erro", str(erro), sistema.ultimo_screenshot, tipo=tipo)
            except Exception as erro:  # nunca derruba o loop por causa de um e-mail
                log.exception("Erro inesperado ao processar %r", mensagem.assunto)
                _tratar_falha(repo, mensagem, "erro", f"Erro inesperado: {erro}", sistema.ultimo_screenshot, tipo=tipo)
            finally:
                repo.registrar_email(mensagem.message_id)
                cliente.marcar_processada(mensagem)


def simular(cliente=None) -> list[dict]:
    """Lê os e-mails não lidos da pasta monitorada e mostra o que seria
    cadastrado — sem abrir o HITS, sem gravar no banco e sem marcar o e-mail
    como lido (2026-11-19, para ajustar a leitura aos e-mails reais antes de
    ligar a inserção)."""
    cliente = cliente or criar_cliente()
    resultado = []
    for mensagem in cliente.buscar_novas():
        try:
            reserva = extractor.extrair(mensagem)
            faltantes = reserva.campos_faltantes()
            item = {"assunto": mensagem.assunto, "remetente": mensagem.remetente,
                    "faltantes": faltantes, "dados": reserva.como_json()}
        except Exception as erro:  # noqa: BLE001 — simulação nunca para no 1º e-mail ruim
            item = {"assunto": mensagem.assunto, "remetente": mensagem.remetente, "erro": str(erro)}
        resultado.append(item)
        print(f"\n=== {item['assunto']}  ({item['remetente']})")
        if "erro" in item:
            print(f"ERRO ao ler: {item['erro']}")
        else:
            print("Pronta para cadastrar." if not item["faltantes"]
                  else f"Faltam campos obrigatórios: {', '.join(item['faltantes'])}")
            print(item["dados"])
    print(f"\n{len(resultado)} e-mail(s) não lido(s) analisado(s). Nada foi enviado ao HITS nem marcado como lido.")
    return resultado


def main() -> None:
    argumentos = argparse.ArgumentParser(description="Automação e-mail -> sistema de reservas")
    argumentos.add_argument("--uma-vez", action="store_true", help="Executa um ciclo e encerra")
    argumentos.add_argument("--simular", action="store_true",
                            help="Só lê e mostra o que extraiu (não abre o HITS nem marca e-mail como lido)")
    args = argumentos.parse_args()
    if args.simular:
        simular()
        return

    problemas = settings.validar_configuracao()
    if problemas:
        for problema in problemas:
            log.error("Configuração: %s", problema)
        raise SystemExit("Corrija o arquivo .env antes de iniciar (use .env.example como base).")

    repo = Repositorio()
    log.info(
        "Automação iniciada (provedor: %s | intervalo: %d min | headless: %s).",
        settings.EMAIL_PROVEDOR, settings.INTERVALO_MINUTOS, settings.HEADLESS,
    )

    try:
        while True:
            try:
                executar_ciclo(repo)
            except Exception:
                log.exception("Erro inesperado no ciclo — o serviço continua ativo.")
            if args.uma_vez:
                break
            time.sleep(settings.INTERVALO_MINUTOS * 60)
    except KeyboardInterrupt:
        log.info("Encerrado pelo usuário.")


if __name__ == "__main__":
    main()
