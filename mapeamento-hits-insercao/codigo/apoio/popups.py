"""Proteção contra popups e "camadas" que bloqueiam os cliques do robô no HITS.

Histórico: o widget de marketing "UserGuiding" (que o HITS carrega de
userguiding.com) já parou as coletas três vezes — popup do WhatsApp
(2026-10-01), o fundo escurecido dele, e em 2026-11-10 um pontinho vermelho
pulsando ("hotspot") em cima do ícone de casa, que fez TODO hotel falhar.

Três camadas:
1. `preparar_contexto` — o navegador do robô nem baixa os widgets de
   terceiros (DOMINIOS_BLOQUEADOS). Só afeta o navegador do robô; quem usa
   o HITS normalmente continua vendo tudo. O CSS que esconde hotspots fica
   como reforço, caso o widget um dia venha de outro endereço.
2. `clicar` — se mesmo assim algo ficar na frente de um botão: camada de
   terceiro é escondida e o clique é repetido; a tela de "carregando" do
   HITS (block-ui) é esperada. Janelas do PRÓPRIO HITS nunca são fechadas
   aqui (fechar errado pode cancelar/gravar algo) — viram erro claro.
3. `ErroPopup` / `resumir_erro` — mensagem curta e em português no painel,
   em vez do "Call log" gigante do Playwright.
"""
from __future__ import annotations

import re

from nucleo.utils.erros import ErroTemporario
from nucleo.utils.logger import obter_logger

log = obter_logger(__name__)

# Mapeado ao vivo em 2026-11-11 (requisições de uma navegação real no HITS):
# userguiding.com = static/sdk/user/media.userguiding.com (o widget dos
# popups); movidesk.com = chat de suporte embutido. Nenhum dos dois é usado
# pelo robô.
DOMINIOS_BLOQUEADOS = ("userguiding.com", "movidesk.com")

PADRAO_BLOQUEADOS = re.compile(
    r"^https?://([^/:]*\.)?(" + "|".join(re.escape(d) for d in DOMINIOS_BLOQUEADOS) + r")(:\d+)?(/|$)",
    re.IGNORECASE,
)

SCRIPT_ESCONDER_HOTSPOTS = """
(() => {
  const aplicar = () => {
    if (document.getElementById('sem-hotspot-userguiding')) return;
    const s = document.createElement('style');
    s.id = 'sem-hotspot-userguiding';
    s.textContent = '[id^="ug-hotspot-"], [class*="ug-preview-hotspot"] { display: none !important; }';
    (document.head || document.documentElement).appendChild(s);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', aplicar);
  else aplicar();
})();
"""

# Descobre o que está no centro do alvo do clique. Se for camada de
# terceiro (widget conhecido ou iframe de outro site), esconde na hora.
_JS_TRATAR_BLOQUEADOR = r"""el => {
  const r = el.getBoundingClientRect();
  const topo = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  if (!topo || topo === el || el.contains(topo)) return null;
  let raiz = topo;
  while (raiz.parentElement && raiz.parentElement !== document.body) raiz = raiz.parentElement;
  const nomes = e => (e.id || '') + ' ' + (typeof e.className === 'string' ? e.className : '');
  const desc = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')
    + (typeof e.className === 'string' && e.className.trim()
        ? '.' + e.className.trim().split(/\s+/).slice(0, 3).join('.') : '');
  const terceiro = /userguiding|^__ug|\bug-|movidesk|hotjar|intercom|zendesk|tawk|crisp|hubspot|whatsapp/i;
  const iframeDeFora = topo.tagName === 'IFRAME' && !!topo.src
    && !/hitspms\.net|apphotel\.one/i.test(topo.src);
  const raizDeTerceiro = terceiro.test(nomes(raiz));
  const deTerceiro = iframeDeFora || raizDeTerceiro || terceiro.test(nomes(topo));
  const carregando = !!topo.closest('[class*="block-ui"]');
  if (deTerceiro) {
    const alvo = raizDeTerceiro ? raiz : topo;
    alvo.style.setProperty('display', 'none', 'important');
  }
  return {bloqueador: desc(topo), raiz: desc(raiz), deTerceiro, carregando};
}"""

_INTERCEPTA = "intercepts pointer events"


class ErroPopup(ErroTemporario):
    """Alguma janela/camada ficou na frente do botão e o robô não pôde
    clicar. Continua sendo temporário (vale tentar de novo depois)."""


def preparar_contexto(contexto) -> None:
    """Liga as camadas 1 no contexto do Playwright — chamar logo depois de
    new_context(), antes de abrir a página."""
    contexto.route(PADRAO_BLOQUEADOS, lambda rota: rota.abort())
    contexto.add_init_script(SCRIPT_ESCONDER_HOTSPOTS)


def resumir_erro(exc: BaseException) -> str:
    """`Tipo: mensagem` sem o "Call log" do Playwright (dezenas de linhas
    repetidas que só poluem o painel e o e-mail)."""
    texto = str(exc).split("Call log:")[0].strip()
    return f"{type(exc).__name__}: {texto}"


def _tratar_bloqueador(pagina, seletor: str) -> dict | None:
    try:
        return pagina.locator(seletor).first.evaluate(_JS_TRATAR_BLOQUEADOR)
    except Exception:  # noqa: BLE001 — diagnóstico é melhor esforço
        return None


def clicar(pagina, seletor: str, rotulo: str = "") -> None:
    """`pagina.click(seletor)` que sobrevive a camadas na frente do botão."""
    try:
        pagina.click(seletor)
        return
    except Exception as exc:  # noqa: BLE001
        if _INTERCEPTA not in str(exc):
            raise
    info = _tratar_bloqueador(pagina, seletor) or {}
    if info.get("deTerceiro"):
        log.warning("%s: camada de fora do HITS na frente do botão (%s) — escondi e vou clicar de novo.",
                    rotulo or seletor, info.get("raiz"))
    elif info.get("carregando"):
        try:
            pagina.wait_for_selector('[class*="block-ui"]', state="hidden", timeout=30000)
        except Exception:  # noqa: BLE001
            pass
    try:
        pagina.click(seletor)
    except Exception as exc:  # noqa: BLE001
        if _INTERCEPTA not in str(exc):
            raise
        quem = info.get("bloqueador") or "não identificado"
        raise ErroPopup(
            f"{rotulo + ': ' if rotulo else ''}um aviso na tela do HITS bloqueou o robô "
            f"(não deu pra clicar em {seletor}; o que estava na frente: {quem})"
        ) from exc
