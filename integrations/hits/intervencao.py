"""Modo acompanhado: pausa para intervenção manual e grava o que a pessoa fez.

Quando uma etapa do robô falha com a janela visível, em vez de desistir:
1. mostra um painel fixo na própria página do HITS com o motivo;
2. imprime "### INTERVENÇÃO MANUAL ###" no terminal (para quem acompanha);
3. grava cliques, campos alterados e teclas (Enter/Esc/Tab) da pessoa;
4. espera um dos botões do painel:
   - "Fiz a etapa — seguir": o robô pula a etapa e continua;
   - "Arrumei a tela — repetir etapa": o robô tenta a etapa de novo;
   - "Cancelar teste": interrompe (InterrupcaoManual).
Cada intervenção vira um .jsonl em data/intervencoes/ — matéria-prima para
automatizar o que hoje precisou de mão humana.

A gravação é ligada só durante a pausa (flag do lado Python), então cliques
do próprio robô não entram. O painel é redesenhado a cada navegação.
Os arquivos podem conter dados de hóspedes (valores digitados): ficam em
data/, fora do Git. Senhas são sempre mascaradas.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .erros import ErroSistema

log = logging.getLogger(__name__)

SEGUIR = "seguir"
REPETIR = "repetir"
CANCELAR = "cancelar"

MARCADOR_TERMINAL = "### INTERVENÇÃO MANUAL ###"
# Sem "return": não espera a promessa (ela chama de volta o Python).
_JS_REDESENHAR = ("() => { if (window.__hitsInstalarOuvintes) window.__hitsInstalarOuvintes(); "
                  "if (window.__hitsDesenharPainel) window.__hitsDesenharPainel(); }")


class InterrupcaoManual(ErroSistema):
    """A pessoa que acompanhava cancelou o teste pelo painel."""


_JS_OBSERVADOR = r"""
(() => {
  const noPainel = el => !!(el && el.closest && el.closest('#__hits_painel'));
  // Campo de senha: nunca ler .value (achado ao vivo em 2026-12-03: o texto
  // do alvo vazava a senha digitada, só o "valor" era mascarado).
  const ehSenha = el => !!(el && el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'password');
  const texto = el => ehSenha(el) ? '[senha]'
    : ((el.innerText || el.value || el.textContent || '') + '').trim().replace(/\s+/g, ' ').slice(0, 80);
  const desc = el => {
    if (!el || !el.tagName) return {};
    const attr = n => el.getAttribute ? el.getAttribute(n) : null;
    const classes = typeof el.className === 'string' ? el.className.trim().split(/\s+/).slice(0, 4).join(' ') : '';
    const botao = el.closest ? el.closest('button, a, [role=button], li, label') : null;
    return {
      tag: el.tagName.toLowerCase(), id: el.id || null, name: attr('name'), type: attr('type'),
      classes: classes || null, texto: texto(el) || null, placeholder: attr('placeholder'),
      aria_label: attr('aria-label'), ng_click: attr('ng-click'), ng_model: attr('ng-model'),
      role: attr('role'), ancestral_clicavel: botao && botao !== el
        ? {tag: botao.tagName.toLowerCase(), id: botao.id || null, texto: texto(botao) || null,
           ng_click: botao.getAttribute('ng-click')} : null,
    };
  };
  const enviar = (tipo, el, extra) => {
    try { if (window.__hitsRegistrar) window.__hitsRegistrar(Object.assign({tipo, url: location.href, alvo: desc(el)}, extra || {})); } catch (e) {}
  };
  // Se a página reescrever o documento (document.open), os ouvintes somem
  // mas o objeto document continua o mesmo — então em vez de uma marca,
  // testa de verdade: dispara um evento de verificação e reinstala se
  // ninguém responder.
  const instalarOuvintes = () => {
    document.__hitsVivo = false;
    document.dispatchEvent(new Event('__hits_ping'));
    if (document.__hitsVivo) return;
    document.addEventListener('__hits_ping', () => { document.__hitsVivo = true; });
    document.addEventListener('click', e => { if (!noPainel(e.target)) enviar('clique', e.target); }, true);
    document.addEventListener('change', e => {
      const el = e.target; if (noPainel(el)) return;
      let valor = el.value;
      if (ehSenha(el)) valor = '[senha]';
      else if (el.tagName === 'SELECT') valor = (el.selectedOptions[0] || {}).text || el.value;
      // Checkbox/radio: o value é sempre "on"; o que importa é o estado final.
      else if (el.type === 'checkbox' || el.type === 'radio') valor = el.checked ? 'marcado' : 'desmarcado';
      enviar('alteracao', el, {valor: (valor || '').toString().slice(0, 120)});
    }, true);
    document.addEventListener('keydown', e => {
      if (['Enter', 'Escape', 'Tab'].includes(e.key) && !noPainel(e.target)) enviar('tecla', e.target, {tecla: e.key});
    }, true);
  };
  window.__hitsInstalarOuvintes = instalarOuvintes;
  instalarOuvintes();

  const desenhar = async () => {
    if (window.top !== window || !window.__hitsEstado) return;
    let estado; try { estado = await window.__hitsEstado(); } catch (e) { return; }
    let painel = document.getElementById('__hits_painel');
    if (!estado || !estado.pausado) { if (painel) painel.remove(); return; }
    if (painel) return;
    painel = document.createElement('div');
    painel.id = '__hits_painel';
    painel.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;max-width:420px;' +
      'background:#fff8e1;border:2px solid #f59e0b;border-radius:8px;padding:12px 14px;' +
      'font:13px/1.4 system-ui,sans-serif;color:#1f2937;box-shadow:0 6px 24px rgba(0,0,0,.25)';
    const titulo = document.createElement('div');
    titulo.style.cssText = 'font-weight:700;margin-bottom:4px';
    titulo.textContent = 'Robô pausado — etapa: ' + estado.etapa;
    const motivo = document.createElement('div');
    motivo.style.cssText = 'margin-bottom:8px;white-space:pre-wrap;max-height:160px;overflow:auto';
    motivo.textContent = estado.motivo;
    const dica = document.createElement('div');
    dica.style.cssText = 'margin-bottom:8px;color:#6b7280';
    dica.textContent = 'Resolva na tela. O que você fizer agora fica gravado para automatizarmos depois.';
    painel.append(titulo, motivo, dica);
    const botao = (id, rotulo, cor, decisao) => {
      const b = document.createElement('button');
      b.id = id; b.textContent = rotulo;
      b.style.cssText = 'margin:2px 4px 0 0;padding:6px 10px;border:0;border-radius:5px;cursor:pointer;color:#fff;background:' + cor;
      b.onclick = () => { window.__hitsDecidir(decisao); painel.remove(); };
      painel.append(b);
    };
    if (estado.pode_pular) botao('__hits_seguir', 'Fiz a etapa — seguir', '#16a34a', 'seguir');
    if (estado.pode_repetir) botao('__hits_repetir', 'Arrumei a tela — repetir etapa', '#2563eb', 'repetir');
    botao('__hits_cancelar', 'Cancelar teste', '#dc2626', 'cancelar');
    (document.body || document.documentElement).appendChild(painel);
  };
  window.__hitsDesenharPainel = desenhar;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', desenhar);
  else desenhar();
})();
"""


def _eh_senha(alvo) -> bool:
    if not isinstance(alvo, dict):
        return False
    return ((alvo.get("type") or "").lower() == "password"
            or "senha" in (alvo.get("id") or "").lower() or "password" in (alvo.get("id") or "").lower()
            or "password" in (alvo.get("name") or "").lower())


def mascarar_senha(evento: dict) -> dict:
    """Segunda barreira (a primeira é o JS): nenhum texto/valor de campo de
    senha sai deste processo, mesmo que o observador da página falhe."""
    alvo = evento.get("alvo")
    if _eh_senha(alvo):
        alvo["texto"] = "[senha]"
        if "valor" in evento:
            evento["valor"] = "[senha]"
    return evento


@dataclass
class _Pausa:
    etapa: str
    motivo: str
    pode_repetir: bool
    pode_pular: bool = True
    decisao: str | None = None
    eventos: list[dict] = field(default_factory=list)


class Acompanhamento:
    """Instala o observador num contexto do Playwright e conduz as pausas."""

    def __init__(self, ativo: bool, pasta: Path, espera_maxima_s: int = 30 * 60) -> None:
        self.ativo = ativo
        self._pasta = pasta
        self._espera_maxima_s = espera_maxima_s
        self._pausa: _Pausa | None = None

    # --------------------------------------------------- ligação com o JS
    def instalar(self, contexto) -> None:
        if not self.ativo:
            return
        contexto.expose_binding("__hitsRegistrar", self._registrar)
        contexto.expose_binding("__hitsEstado", self._estado)
        contexto.expose_binding("__hitsDecidir", self._decidir)
        contexto.add_init_script(_JS_OBSERVADOR)

    def _registrar(self, _fonte, evento: dict) -> None:
        if self._pausa is not None:
            evento = mascarar_senha(evento)
            evento["quando"] = datetime.now().isoformat(timespec="seconds")
            self._pausa.eventos.append(evento)

    def _estado(self, _fonte) -> dict:
        if self._pausa is None:
            return {"pausado": False}
        return {"pausado": True, "etapa": self._pausa.etapa, "motivo": self._pausa.motivo,
                "pode_repetir": self._pausa.pode_repetir, "pode_pular": self._pausa.pode_pular}

    def _decidir(self, _fonte, decisao: str) -> None:
        pausa = self._pausa
        if pausa is None:
            return
        if (decisao == CANCELAR or (decisao == SEGUIR and pausa.pode_pular)
                or (decisao == REPETIR and pausa.pode_repetir)):
            pausa.decisao = decisao

    # ----------------------------------------------------------- a pausa
    def pedir(self, pagina, etapa: str, motivo: str, pode_repetir: bool = True,
              pode_pular: bool = True) -> str:
        """Pausa até a pessoa decidir no painel. Devolve SEGUIR ou REPETIR;
        CANCELAR (ou tempo esgotado) levanta InterrupcaoManual."""
        if not self.ativo:
            raise ErroSistema(f"Intervenção manual necessária em '{etapa}', mas o modo acompanhado está desligado.")
        if not (pode_repetir or pode_pular):
            raise ValueError("A pausa precisa permitir repetir ou seguir.")
        self._pausa = _Pausa(etapa=etapa, motivo=motivo, pode_repetir=pode_repetir, pode_pular=pode_pular)
        url_inicial = pagina.url
        print(f"\n{MARCADOR_TERMINAL} etapa={etapa}: {motivo}", flush=True)
        log.warning("Intervenção manual pedida na etapa %s: %s", etapa, motivo)
        try:
            pagina.bring_to_front()
            pagina.evaluate(_JS_REDESENHAR)
        except Exception:  # noqa: BLE001 — o painel também é desenhado na próxima navegação
            pass
        inicio = time.monotonic()
        try:
            while self._pausa.decisao is None:
                if time.monotonic() - inicio > self._espera_maxima_s:
                    self._pausa.decisao = CANCELAR
                    break
                try:
                    pagina.wait_for_timeout(400)   # processa os eventos do navegador
                except Exception:  # noqa: BLE001 — janela fechada pela pessoa
                    self._pausa.decisao = CANCELAR
                    break
                # Navegação apaga o painel: redesenha (o init script desenha no load,
                # mas uma SPA trocando de rota sem recarregar não dispara isso).
                try:
                    pagina.evaluate(_JS_REDESENHAR)
                except Exception:  # noqa: BLE001
                    pass
            pausa = self._pausa
        finally:
            self._pausa = None
        try:
            pagina.evaluate(_JS_REDESENHAR)
        except Exception:  # noqa: BLE001
            pass
        arquivo = self._salvar(pausa, url_inicial, getattr(pagina, "url", ""))
        print(f"{MARCADOR_TERMINAL} decisão={pausa.decisao} eventos={len(pausa.eventos)} gravado={arquivo}", flush=True)
        if pausa.decisao == CANCELAR:
            raise InterrupcaoManual(f"Teste cancelado na etapa '{etapa}' (intervenção registrada em {arquivo}).")
        return pausa.decisao

    def _salvar(self, pausa: _Pausa, url_inicial: str, url_final: str) -> Path:
        self._pasta.mkdir(parents=True, exist_ok=True)
        arquivo = self._pasta / f"{datetime.now():%Y%m%d_%H%M%S}_{pausa.etapa}.jsonl"
        cabecalho = {"registro": "intervencao", "etapa": pausa.etapa, "motivo": pausa.motivo,
                     "decisao": pausa.decisao, "url_inicial": url_inicial, "url_final": url_final,
                     "quantidade_eventos": len(pausa.eventos)}
        with open(arquivo, "w", encoding="utf-8") as saida:
            saida.write(json.dumps(cabecalho, ensure_ascii=False) + "\n")
            for evento in pausa.eventos:
                saida.write(json.dumps(evento, ensure_ascii=False) + "\n")
        return arquivo
