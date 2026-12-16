"""Leitura direta da API do HITS (sem abrir tela de reserva nem trocar de
unidade) — pedido de 2026-11-17, Cartas de crédito: puxar pelo voucher os
dados do hóspede/contato/valores e, do cadastro do hotel, o CNPJ.

Mesmo login de rede e mesma captura de cabeçalhos da exportação da
Conferência (automacao_conferencia/hits_exportacao.py:_pedir_exportacao):
o app do HITS manda `authorization` + `x-api-*` em toda chamada; copiamos da
chamada mais recente e trocamos só `x-api-property-code` pelo código do
hotel consultado. Mapeado ao vivo em 2026-11-17:
- GET api/Reservation/<voucher> com o código do hotel certo traz a reserva
  inteira (Guests[] com Doc/ContactMail/ContactCellPhone, Company, Contact*,
  Credits[] = pagamentos); com o código de outro hotel volta quase vazia;
- GET api/Reservation?Status[]=1..4&IdReservation=<voucher> traz o resumo
  (CheckIn, CheckOut, StatusDesc, Amount, MainGuest);
- GET api/Property/<id> traz o cadastro do hotel (FullName,
  PropertyDocuments[] com o CNPJ, PropertyContacts[], PropertyAddresses[]).
Tudo aqui é leitura, menos `realocar_reserva` (Organizador de mapa do projeto
de origem), a única escrita — não é chamada por nada neste projeto.

ATENÇÃO (docs/HITS/pendencias.md, item 9): é a API interna do app, não uma
API pública. Confirmar autorização antes de usar em produção.
"""
from __future__ import annotations

import re
import threading
import time

import logging

from . import config
from .erros import ErroSistema, ErroTemporario
from .regras import formatar_valor_brl, normalizar_nome_hotel

log = logging.getLogger(__name__)

_URL_PROPRIEDADES = "GetUserProperties"
# Achado ao vivo em 2026-12-15: a escolha de hotel (#/login) não chama mais
# GetUserProperties; os hotéis vêm em User/GetUserBrands/<usuário>/, uma lista
# de marcas, cada uma com "Properties" (IdProperty, Name...).
_URL_MARCAS = "GetUserBrands"


def _hoteis_da_resposta(url: str, dados) -> list[dict]:
    if not isinstance(dados, list):
        return []
    if _URL_MARCAS in url:
        dados = [p for marca in dados if isinstance(marca, dict)
                 for p in (marca.get("Properties") or [])]
    return [p for p in dados if isinstance(p, dict) and p.get("IdProperty") and p.get("Name")]
_STATUS = "Status%5B%5D=1&Status%5B%5D=2&Status%5B%5D=3&Status%5B%5D=4"


def _normalizar(nome: str) -> str:
    return normalizar_nome_hotel(nome)


def _digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def _data(texto) -> str | None:
    """'2026-11-15T00:00:00' / '15/11/2026' -> '2026-11-15'."""
    t = str(texto or "")
    if re.match(r"\d{4}-\d{2}-\d{2}", t):
        return t[:10]
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", t)
    return f"{m[3]}-{m[2]}-{m[1]}" if m else None


# Sessão reaproveitada entre consultas de LEITURA (pedido de 2026-11-27: lançar
# uso de carta levava 15-30 s, quase tudo abrindo navegador e fazendo login a
# cada consulta). Guarda os cabeçalhos de acesso capturados no login; as
# consultas seguintes vão direto na API por HTTP, sem navegador. Se o HITS
# recusar (401/403 = acesso venceu), faz login de novo sozinho.
_SESSAO: dict = {}
_TRAVA_SESSAO = threading.Lock()
VALIDADE_SESSAO_S = 30 * 60

# Pedido de 2026-12-15: o menor número de requisições possível, sem rajadas
# que pareçam invasão para o provedor do HITS. Toda chamada à API espera pelo
# menos este intervalo depois da anterior (vale para o processo inteiro, todos
# os robôs juntos). HITS_API_INTERVALO_MS no .env; padrão 1 s.
INTERVALO_MINIMO_S = max(0, config._env_int("HITS_API_INTERVALO_MS", 1000)) / 1000
_TRAVA_RITMO = threading.Lock()
_ULTIMA_CHAMADA = [0.0]


def _no_ritmo() -> None:
    """Segura a chamada até passar INTERVALO_MINIMO_S desde a anterior."""
    with _TRAVA_RITMO:
        espera = _ULTIMA_CHAMADA[0] + INTERVALO_MINIMO_S - time.monotonic()
        if espera > 0:
            time.sleep(espera)
        _ULTIMA_CHAMADA[0] = time.monotonic()


# Lista de hotéis da conta de rede (GetUserProperties), guardada a cada vez que
# vem: se numa entrada ela não vier, usa a última (os hotéis mudam raramente).
# Fica junto da sessão salva (storage_state*.json, fora do Git).
_ARQUIVO_HOTEIS = config.STORAGE_STATE_REDE_PATH.parent / "storage_state_rede_hoteis.json"


def _sem_consulta(url: str | None) -> str:
    """Endereço sem ?consulta (pode ter token): só para mensagens."""
    return (url or "—").split("?", 1)[0]


def _ler_hoteis_guardados() -> list[dict]:
    import json

    try:
        dados = json.loads(_ARQUIVO_HOTEIS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in dados if isinstance(p, dict) and p.get("IdProperty") and p.get("Name")] \
        if isinstance(dados, list) else []


def _guardar_hoteis(propriedades: list[dict]) -> None:
    import json

    try:
        _ARQUIVO_HOTEIS.write_text(json.dumps(
            [{"IdProperty": p.get("IdProperty"), "Name": p.get("Name")} for p in propriedades],
            ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        log.warning("Não guardei a lista de hotéis em %s", _ARQUIVO_HOTEIS)


_JS_HOTEIS = """() => {
  const achar = (v, fundo) => {
    if (fundo > 4 || v === null || typeof v !== 'object') return null;
    if (Array.isArray(v)) {
      if (v.length && v.every(p => p && typeof p === 'object' && p.IdProperty && p.Name)) return v;
      for (const x of v) { const r = achar(x, fundo + 1); if (r) return r; }
      return null;
    }
    for (const k of Object.keys(v)) { const r = achar(v[k], fundo + 1); if (r) return r; }
    return null;
  };
  for (const loja of [window.sessionStorage, window.localStorage]) {
    for (let i = 0; i < loja.length; i++) {
      const texto = loja.getItem(loja.key(i)) || '';
      if (texto.indexOf('IdProperty') < 0) continue;
      try { const r = achar(JSON.parse(texto), 0); if (r) return r.map(p => ({IdProperty: p.IdProperty, Name: p.Name})); }
      catch (e) {}
    }
  }
  return [];
}"""


def _hoteis_no_navegador(pagina) -> list[dict]:
    """A lista de hotéis que o próprio HITS guardou no navegador (sessionStorage
    ou localStorage), quando ele não a pede de novo ao servidor."""
    try:
        achados = pagina.evaluate(_JS_HOTEIS) or []
    except Exception:  # noqa: BLE001 — melhor esforço
        return []
    if achados:
        log.info("Lista de hotéis lida do armazenamento do navegador (%d hotéis).", len(achados))
    return [p for p in achados if isinstance(p, dict) and p.get("IdProperty") and p.get("Name")]


class ApiHits:
    """Uso:
        with ApiHits() as api:
            api.reserva("Tri Hotel Canela", "749344")
            api.hotel("Tri Hotel Canela")

    `reusar_sessao=True`: só leitura (reserva/hotel/observações) — reaproveita
    o acesso de um login recente sem abrir navegador. Não serve pra
    realocar_reserva (escrita), que precisa do navegador.
    """

    def __init__(self, reusar_sessao: bool = False) -> None:
        self._sistema = None
        self._cabecalhos: dict[str, str] = {}
        self._endereco = ""
        self._propriedades: list[dict] = []
        self._reusar = reusar_sessao
        self.requisicoes = 0          # chamadas à API feitas por esta sessão (vai para o resumo)
        self._relogin_feito = False   # no máximo um login de novo por sessão

    def __enter__(self) -> "ApiHits":
        if self._reusar:
            with _TRAVA_SESSAO:
                if _SESSAO and time.monotonic() - _SESSAO["quando"] < VALIDADE_SESSAO_S:
                    self._cabecalhos = dict(_SESSAO["cabecalhos"])
                    self._endereco = _SESSAO["endereco"]
                    self._propriedades = list(_SESSAO["propriedades"])
                    return self
        self._abrir_navegador()
        if self._reusar:
            with _TRAVA_SESSAO:
                _SESSAO.update(cabecalhos=dict(self._cabecalhos), endereco=self._endereco,
                               propriedades=list(self._propriedades), quando=time.monotonic())
        return self

    def _abrir_navegador(self) -> None:
        from .sistema_reservas import SistemaReservas

        self._sistema = SistemaReservas(
            usuario=config.REDE_SISTEMA_USUARIO, senha=config.REDE_SISTEMA_SENHA,
            storage_state_path=config.STORAGE_STATE_REDE_PATH, multi_propriedade=True,
        ).__enter__()
        pagina = self._sistema._pagina

        chamadas: list[str] = []      # caminhos de API vistos (sem consulta), para o log se falhar

        def _ao_pedir(pedido):
            if "/api/" in pedido.url and len(chamadas) < 40:
                chamadas.append(_sem_consulta(pedido.url).split("/api/", 1)[-1])
            if "/api/" in pedido.url and "authorization" in pedido.headers:
                self._cabecalhos = {k: v for k, v in pedido.headers.items()
                                    if k.lower() == "authorization" or k.lower().startswith("x-api-")}
                self._endereco = pedido.url.split("/api/", 1)[0]

        def _ao_responder(resposta):
            if self._propriedades or not any(u in resposta.url for u in (_URL_PROPRIEDADES, _URL_MARCAS)):
                return
            try:
                self._propriedades.extend(_hoteis_da_resposta(resposta.url, resposta.json()))
            except Exception:
                pass

        pagina.on("request", _ao_pedir)
        pagina.on("response", _ao_responder)

        def _esperar(segundos: float) -> bool:
            for _ in range(int(segundos * 4)):
                if self._cabecalhos and self._propriedades:
                    return True
                pagina.wait_for_timeout(250)
            return bool(self._cabecalhos and self._propriedades)

        try:
            self._sistema._garantir_login()
            if not _esperar(15):
                # Achado ao vivo em 2026-12-15 (coleta do Crédito das 12:11): com a
                # sessão salva ainda válida, o HITS abre direto em #/home e não pede
                # a lista de hotéis (GetUserProperties), que só vem na tela de
                # escolha de hotel. Abre essa tela uma vez para a lista vir.
                log.info("Lista de hotéis não veio na entrada (%s): abrindo a escolha de hotel.",
                         _sem_consulta(pagina.url))
                # Achado ao vivo no mesmo dia: ir de #/home para #/login só troca a
                # âncora, a página não recarrega e o HITS usa a lista que já tem na
                # memória, sem pedir de novo. Recarrega de verdade nessa tela.
                base = config.SISTEMA_URL.split("#", 1)[0].rstrip("/")
                pagina.goto(f"{base}/#/login", wait_until="domcontentloaded", timeout=60000)
                pagina.reload(wait_until="domcontentloaded", timeout=60000)
                _esperar(20)
            if self._cabecalhos and not self._propriedades:
                self._propriedades.extend(_hoteis_no_navegador(pagina))
        except Exception:
            self.__exit__(None, None, None)
            raise
        if self._cabecalhos and not self._propriedades:
            # Última saída: a lista guardada da última vez que veio (muda raramente).
            self._propriedades.extend(_ler_hoteis_guardados())
            if self._propriedades:
                log.warning("Lista de hotéis do HITS não veio; usando a guardada em %s.", _ARQUIVO_HOTEIS)
        elif self._propriedades:
            _guardar_hoteis(self._propriedades)
        if not self._cabecalhos or not self._propriedades:
            faltou = " e ".join(n for n, ok in (("o acesso (login)", self._cabecalhos),
                                                ("a lista de hotéis", self._propriedades)) if not ok)
            onde = _sem_consulta(pagina.url)
            log.warning("Entrada no HITS sem %s. Chamadas de API vistas: %s", faltou,
                        ", ".join(dict.fromkeys(chamadas)) or "nenhuma")
            self.__exit__(None, None, None)
            raise ErroTemporario(f"HITS abriu, mas não consegui ler {faltou} da conta de rede (tela: {onde}).")

    def __exit__(self, *exc) -> None:
        if self._sistema is not None:
            self._sistema.__exit__(*exc)
            self._sistema = None

    # ------------------------------------------------------------- básico
    def id_hotel(self, hotel: str) -> int:
        alvo = _normalizar(hotel)
        for p in self._propriedades:
            if _normalizar(p.get("Name", "")) == alvo:
                return p["IdProperty"]
        raise ErroSistema(f"Hotel {hotel!r} não encontrado no cadastro do HITS.")

    def _get_http(self, caminho: str, cabecalhos: dict):
        """GET direto (sessão reaproveitada, sem navegador). Devolve
        (status, json|None). 401/403 = acesso venceu."""
        import json as _json
        import urllib.error
        import urllib.request

        pedido = urllib.request.Request(f"{self._endereco}/api/{caminho}", headers=cabecalhos)
        for tentativa in range(2):
            try:
                _no_ritmo()
                self.requisicoes += 1
                with urllib.request.urlopen(pedido, timeout=30) as resposta:
                    corpo = resposta.read()
                    try:
                        return resposta.status, _json.loads(corpo) if corpo else None
                    except ValueError:
                        return resposta.status, None
            except urllib.error.HTTPError as erro:
                return erro.code, None
            except (urllib.error.URLError, OSError) as erro:
                if tentativa == 1:
                    raise ErroTemporario(f"Conexão com o HITS caiu em {caminho.split('?')[0]}.") from erro
                time.sleep(5)

    def _get(self, caminho: str, id_hotel: int | None = None):
        cabecalhos = dict(self._cabecalhos)
        # Achado ao vivo em 2026-12-15 (HITS 2026.9.365): sem pedir o idioma, a
        # API responde em inglês ("None", "Full", "Confirmed", "YES") e as regras,
        # que leem os textos em português, descartavam tudo. Sempre pede pt-BR.
        cabecalhos["accept-language"] = "pt-BR"
        if id_hotel is not None:
            cabecalhos["x-api-property-code"] = str(id_hotel)
        if self._sistema is None:                        # sessão reaproveitada
            status, dados = self._get_http(caminho, cabecalhos)
            if status in (401, 403):                     # acesso venceu: login de novo e repete, UMA vez
                with _TRAVA_SESSAO:
                    _SESSAO.clear()
                if self._relogin_feito:
                    # Já entrou de novo e o HITS continua recusando: parar aqui. Repetir
                    # o login em laço é exatamente o que parece invasão para o provedor.
                    raise ErroSistema(f"HITS recusou o acesso (HTTP {status}) mesmo depois de entrar de novo.")
                self._relogin_feito = True
                log.info("HITS: acesso reaproveitado venceu — fazendo login de novo.")
                self.__enter__()
                return self._get(caminho, id_hotel)
            if status == 404:
                return None
            if not 200 <= status < 300:
                raise ErroTemporario(f"HITS respondeu HTTP {status} em {caminho.split('?')[0]}.")
            return dados
        # Conexão que cai no meio (ECONNRESET, achado em 2026-11-18): tenta de novo uma vez.
        for tentativa in range(2):
            try:
                _no_ritmo()
                self.requisicoes += 1
                resposta = self._sistema._contexto.request.get(f"{self._endereco}/api/{caminho}", headers=cabecalhos)
                break
            except Exception as erro:  # noqa: BLE001
                if tentativa == 1:
                    raise ErroTemporario(f"Conexão com o HITS caiu em {caminho.split('?')[0]}.") from erro
                self._sistema._pagina.wait_for_timeout(5000)
        if resposta.status == 404:
            return None
        if not resposta.ok:
            raise ErroTemporario(f"HITS respondeu HTTP {resposta.status} em {caminho.split('?')[0]}.")
        try:
            return resposta.json()
        except Exception:
            return None

    # ------------------------------------------------------------ reserva
    def reserva(self, hotel: str, voucher: str) -> dict | None:
        """Dados da reserva `voucher` do `hotel` (None se não for desse hotel)."""
        voucher = _digitos(voucher)
        if not voucher:
            return None
        id_hotel = self.id_hotel(hotel)
        completa = self._get(f"Reservation/{voucher}", id_hotel) or {}
        hospedes = completa.get("Guests") or []
        if not hospedes and not completa.get("ContactName"):
            return None                                      # voucher de outro hotel / inexistente
        resumo_lista = self._get(f"Reservation?&{_STATUS}&IdReservation={voucher}", id_hotel) or {}
        itens = resumo_lista.get("data") if isinstance(resumo_lista, dict) else resumo_lista
        resumo = (itens or [{}])[0] if isinstance(itens, list) else {}
        principal = next((h for h in hospedes if h.get("Main")), hospedes[0] if hospedes else {})
        empresa = completa.get("Company") or {}
        pagamentos = completa.get("Credits") or []
        return {
            "voucher": voucher,
            "hotel": hotel,
            "hospede": (principal.get("Name") or resumo.get("MainGuest") or "").strip(),
            "documento": _digitos(principal.get("Doc")),
            "documento_tipo": principal.get("DocTypeName") or "",
            "email": (principal.get("ContactMail") or completa.get("ContactMail") or "").strip(),
            "telefone": (principal.get("ContactCellPhone") or completa.get("ContactCellPhone") or "").strip(),
            "contato_nome": (completa.get("ContactName") or "").strip(),
            "contato_email": (completa.get("ContactMail") or "").strip(),
            "contato_telefone": (completa.get("ContactCellPhone") or "").strip(),
            "empresa": (empresa.get("CompanyName") or (empresa.get("EntityCompany") or {}).get("Name") or "").strip(),
            "empresa_documento": _digitos(empresa.get("CompanyDoc")),
            "check_in": _data(resumo.get("CheckIn")),
            "check_out": _data(resumo.get("CheckOut")),
            "qtd_hospedes": len(hospedes),
            "status": resumo.get("StatusDesc") or "",
            "valor_reserva": float(resumo.get("Amount") or 0),
            "valor_pago": round(sum(float(c.get("Value") or 0) for c in pagamentos), 2),
            "canal": completa.get("NameChannel") or resumo.get("SalesChannelName") or "",
        }

    # ---------------------------------------------------- mapa de reservas
    # Mapeado ao vivo em 2026-11-18 (tela "Mapa de reserva" do HITS):
    # GET Timeline/GetRoomOccupancyTimelineMap?StartDate=&EndDate= devolve
    # Structure[0].children = categorias ({"IdRoomType"}, code "LUXO (LUXO)"),
    # Structure[1].children = apartamentos ({"IdRoomType","IdRoom"}, code "100 (SLIM)")
    # e Events = blocos de ocupação (resource = apartamento, start/end,
    # cssClass reserved-*/occupied*/outOfOrder, id = {"id","IdRoom","IdBusy"...}).
    # O IdBusy do bloco é o ReservationRoomGuid da lista de reservas.
    def mapa_quartos(self, hotel: str, inicio: str, fim: str) -> dict:
        """Apartamentos e blocos de ocupação do hotel entre `inicio` e `fim` (AAAA-MM-DD).
        O HITS recusa (HTTP 400) período longo — a tela dele pede ~31 dias —, então
        lê em pedaços de 30 dias e junta, sem repetir o bloco que cruza a emenda."""
        import json
        from datetime import date, timedelta

        id_hotel = self.id_hotel(hotel)
        de, ate = date.fromisoformat(inicio), date.fromisoformat(fim)
        bruto: dict = {"Structure": [], "Events": []}
        vistos = set()
        while de < ate:
            parte_fim = min(de + timedelta(days=30), ate)
            parte = self._get(f"Timeline/GetRoomOccupancyTimelineMap?StartDate={de}&EndDate={parte_fim}", id_hotel) or {}
            if not bruto["Structure"]:
                bruto["Structure"] = parte.get("Structure") or []
            for ev in parte.get("Events") or []:
                chave = (ev.get("id"), ev.get("start"), ev.get("end"))
                if chave not in vistos:
                    vistos.add(chave)
                    bruto["Events"].append(ev)
            de = parte_fim
        # Structure tem 2 grupos: {"IdRoomType":0} = linhas de TÍTULO de cada
        # categoria (também trazem um IdRoom, mas não são apartamentos — achado
        # ao vivo em 2026-11-18: lidas como quarto, viravam "quarto sempre
        # livre" no cálculo) e {"IdRoomType":-1} = os apartamentos de verdade.
        estrutura = bruto.get("Structure") or []
        categorias, quartos = {}, []
        for grupo in estrutura:
            id_grupo = json.loads(grupo.get("id") or "{}").get("IdRoomType")
            for filho in grupo.get("children") or []:
                ident = json.loads(filho.get("id") or "{}")
                codigo = re.sub(r"\s+", " ", str(filho.get("code") or "")).strip()
                if id_grupo == 0:
                    if ident.get("IdRoomType"):
                        categorias[ident["IdRoomType"]] = codigo
                elif id_grupo == -1 and ident.get("IdRoom"):
                    numero, _, cat = codigo.partition(" (")
                    quartos.append({"id": ident["IdRoom"], "id_categoria": ident.get("IdRoomType"),
                                    "numero": numero.strip(), "categoria_curta": cat.rstrip(")")})
        # Uma estadia que cruza a emenda de dois pedaços vem em dois blocos
        # (cortados nas bordas): junta o mesmo IdBusy no mesmo quarto que se
        # encosta/sobrepõe num bloco só.
        blocos: list[dict] = []
        indice: dict[tuple, list[dict]] = {}
        for ev in sorted(bruto.get("Events") or [], key=lambda e: e.get("start") or ""):
            ident = json.loads(ev.get("id") or "{}")
            css = ev.get("cssClass") or ""
            tipo = ("interditado" if css.startswith("outOfOrder") else
                    "hospedado" if css.startswith("occupied") else
                    "reservado" if css.startswith("reserved") else "outro")
            novo = {"busy": ident.get("IdBusy"), "id_quarto": ident.get("IdRoom"),
                    "inicio": (ev.get("start") or "")[:10], "fim": (ev.get("end") or "")[:10],
                    "tipo": tipo, "hits_bloqueia": bool(ev.get("moveDisabled")),
                    "texto": (ev.get("text") or "").strip(), "css": css.split(" ")[0]}
            chave = (novo["busy"] or ident.get("id"), novo["id_quarto"])
            junto = next((b for b in indice.get(chave, []) if novo["inicio"] <= b["fim"] and b["inicio"] <= novo["fim"]), None)
            if junto:
                junto["inicio"], junto["fim"] = min(junto["inicio"], novo["inicio"]), max(junto["fim"], novo["fim"])
                junto["hits_bloqueia"] = junto["hits_bloqueia"] or novo["hits_bloqueia"]
            else:
                indice.setdefault(chave, []).append(novo)
                blocos.append(novo)
        for q in quartos:
            q["categoria"] = categorias.get(q["id_categoria"], q["categoria_curta"])
        return {"quartos": quartos, "blocos": blocos}

    def reservas_por_checkin(self, hotel: str, inicio: str, fim: str) -> list[dict]:
        """Reservas (status 1..4) com check-in entre `inicio` e `fim`. A API
        corta em 150 resultados: período cheio é dividido ao meio até caber
        (mesma ideia de automacao_credito/coletar.py)."""
        from datetime import date, timedelta

        id_hotel = self.id_hotel(hotel)

        def buscar(de: date, ate: date) -> list[dict]:
            bruto = self._get(f"Reservation?&{_STATUS}&CheckInStartDate={de}&CheckInEndDate={ate}", id_hotel) or {}
            itens = bruto.get("data") if isinstance(bruto, dict) else bruto
            itens = itens or []
            if len(itens) >= 150 and de < ate:
                meio = de + (ate - de) // 2
                return buscar(de, meio) + buscar(meio + timedelta(days=1), ate)
            if len(itens) >= 150:
                log.warning("HITS: %s, %s tem 150+ reservas num dia só; pode faltar alguma.", hotel, de)
            return itens

        vistos, saida = set(), []
        for item in buscar(date.fromisoformat(inicio), date.fromisoformat(fim)):
            chave = item.get("ReservationRoomGuid") or (item.get("IdReservation"), item.get("IdReservationRoom"))
            if chave not in vistos:
                vistos.add(chave)
                saida.append(item)
        return saida

    # ----------------------------------------------- troca de apartamento
    # Mapeado em 2026-11-18 lendo o JS do "Mapa de reserva" do HITS (sem
    # arrastar nada): ao soltar uma RESERVA (Type 1/5) em outro apartamento,
    # o mapa lê Timeline/GetReservationInfo/<IdBusy>, abre o modal de troca
    # (GetReservationRoomSummary + <IdRoom>/get-room-detail) e, ao confirmar,
    # faz PUT ReservationUpdateGroupedRooms/<IdReservation>/<IdReservationRoom>/
    # upgrade-reallocate (opção "manter os valores") ou .../upselling-reallocate
    # (opção "recalcular as diárias pelos novos dados"). Hóspede já hospedado
    # (Type 2) vai por outra tela (folios.reallocate) — o organizador nunca mexe.
    def info_reserva(self, hotel: str, busy: str) -> dict:
        """Reserva dona do bloco `busy` do mapa: IdReservation, IsGroup, GroupName,
        IdReservationIntegration (channel manager) e RoomTypes[] (um por apto)."""
        return self._get(f"Timeline/GetReservationInfo/{busy}", self.id_hotel(hotel)) or {}

    def detalhe_quarto(self, hotel: str, id_quarto: str) -> dict:
        """Apartamento como o modal de troca do HITS usa (Id, Code, RoomNumber, RoomType*)."""
        return self._get(f"ReservationUpdateGroupedRooms/{id_quarto}/get-room-detail", self.id_hotel(hotel)) or {}

    def realocar_reserva(self, hotel: str, corpo: dict) -> None:
        """ESCRITA: troca o apartamento da reserva mantendo as diárias (o mesmo
        PUT que o modal do HITS manda com "manter os valores")."""
        caminho = (f"ReservationUpdateGroupedRooms/{corpo['ReservationId']}/{corpo['ReservationRoomId']}"
                   "/upgrade-reallocate")
        cabecalhos = dict(self._cabecalhos)
        cabecalhos["x-api-property-code"] = str(self.id_hotel(hotel))
        cabecalhos["content-type"] = "application/json"
        cabecalhos["accept-language"] = "pt-BR"
        import json

        # Sem repetir em caso de erro: uma escrita que caiu no meio é conferida
        # relendo a reserva (aplicar.py), nunca reenviada às cegas.
        resposta = self._sistema._contexto.request.put(f"{self._endereco}/api/{caminho}", headers=cabecalhos,
                                                       data=json.dumps(corpo))
        if not resposta.ok:
            try:
                detalhe = "; ".join(resposta.json().get("Messages") or []) or resposta.text()[:200]
            except Exception:  # noqa: BLE001
                detalhe = ""
            raise ErroSistema(f"HITS recusou a troca (HTTP {resposta.status}){': ' + detalhe if detalhe else ''}.")

    def observacoes_reserva(self, hotel: str, voucher) -> str:
        """Todas as observações da reserva (tipos de observação + do quarto), num texto só."""
        det = self._get(f"Reservation/{_digitos(voucher)}", self.id_hotel(hotel)) or {}
        textos = [str(n.get("Note") or "") for n in det.get("NoteTypes") or []]
        for grupo in det.get("GroupedRooms") or []:
            textos += [str(r.get("Note") or "") for r in grupo.get("ResRooms") or []]
        return "\n".join(t for t in textos if t.strip())

    def observacao_e_contato(self, hotel: str, voucher) -> dict:
        """Observações + contato da reserva numa leitura só (Cobranças da
        Central, 2026-11-30 — a tela mostra e edita o contato do hóspede)."""
        det = self._get(f"Reservation/{_digitos(voucher)}", self.id_hotel(hotel)) or {}
        textos = [str(n.get("Note") or "") for n in det.get("NoteTypes") or []]
        for grupo in det.get("GroupedRooms") or []:
            textos += [str(r.get("Note") or "") for r in grupo.get("ResRooms") or []]
        return {
            "observacao": "\n".join(t for t in textos if t.strip()),
            "contato_nome": str(det.get("ContactName") or "").strip(),
            "email": str(det.get("ContactMail") or "").strip(),
            "celular": str(det.get("ContactCellPhone") or "").strip(),
            "telefone": str(det.get("ContactPhone") or "").strip(),
            "valor_pago": round(sum(float(c.get("Value") or 0) for c in det.get("Credits") or []), 2),
        }

    def resumo_credito(self, hotel: str, voucher) -> dict:
        """Crédito (2026-12-15): numa leitura só, as observações (para saber
        se a reserva é faturada), a empresa e quanto já foi pago (Credits[])."""
        det = self._get(f"Reservation/{_digitos(voucher)}", self.id_hotel(hotel)) or {}
        textos = [str(n.get("Note") or "") for n in det.get("NoteTypes") or []]
        for grupo in det.get("GroupedRooms") or []:
            textos += [str(r.get("Note") or "") for r in grupo.get("ResRooms") or []]
        empresa = det.get("Company") or {}
        return {
            "observacao": "\n".join(t for t in textos if t.strip()),
            "empresa": " ".join(str(empresa.get("CompanyName")
                                    or (empresa.get("EntityCompany") or {}).get("Name") or "").split()),
            "valor_pago": round(sum(float(c.get("Value") or 0) for c in det.get("Credits") or []), 2),
        }

    # -------------------------------------------------------------- hotel
    def reserva_por_localizador(self, hotel: str, localizador: str) -> dict | None:
        """Reserva pelo localizador do canal, no MESMO formato de
        automacao_conferencia.hits_exportacao.ler_exportacao (2026-11-27: a
        Conferência abria a tela do HITS pra cada reserva que não vinha na
        exportação, 25 s+ cada). Mapeado ao vivo: a tela chama
        Reservation?Status[]=1..4&IdReservationChannelManager=<loc> (o 1..4 já
        inclui Cancelada = 2). O valor é a soma das diárias (RoomTypes[].Amount
        do detalhe) = "Total de Diárias" da exportação; o Amount da lista NÃO
        serve (cancelada: lista 1.418,20, exportação 0,00)."""
        from urllib.parse import quote

        id_hotel = self.id_hotel(hotel)
        lista = self._get(f"Reservation?&{_STATUS}&IdReservationChannelManager={quote(str(localizador).strip())}",
                          id_hotel) or {}
        itens = lista.get("data") if isinstance(lista, dict) else lista
        if not itens:
            return None
        resumo = itens[0]                                # várias: a primeira, como a busca pela tela
        detalhe = self._get(f"Reservation/{resumo.get('IdReservation')}", id_hotel) or {}
        diarias = sum(float(rt.get("Amount") or 0) for rt in detalhe.get("RoomTypes") or [])

        def br(data) -> str:
            iso = _data(data)
            return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else ""

        return {
            "voucher": str(resumo.get("Voucher") or resumo.get("IdReservation") or ""),
            "nome_hospede": str(resumo.get("MainGuest") or detalhe.get("ContactName") or "").strip(),
            "nome_contato": str(detalhe.get("ContactName") or "").strip(),
            "check_in": br(resumo.get("CheckIn")),
            "check_out": br(resumo.get("CheckOut")),
            "valor": formatar_valor_brl(diarias),
            "status": str(resumo.get("StatusDesc") or "").strip(),
            "hotel_hits": hotel,
        }

    def hotel(self, hotel: str) -> dict:
        cadastro = self._get(f"Property/{self.id_hotel(hotel)}") or {}
        documentos = cadastro.get("PropertyDocuments") or []
        cnpj = next((_digitos(d.get("Doc")) for d in documentos
                     if len(_digitos(d.get("Doc"))) == 14 or "cnpj" in str(d.get("TypeName", "")).lower()), "")
        contatos = cadastro.get("PropertyContacts") or []
        email = next((c.get("Contact") for c in contatos if "@" in str(c.get("Contact") or "")), "")
        endereco = next((a for a in (cadastro.get("PropertyAddresses") or []) if a.get("Primary")), None) or \
            ((cadastro.get("PropertyAddresses") or [None])[0]) or {}
        return {
            "hotel": hotel,
            "nome": " ".join(str(cadastro.get("FullName") or cadastro.get("Name") or "").split()),
            "cnpj": cnpj,
            "email": (email or "").strip(),
            "cidade": ((endereco.get("CityObj") or {}).get("Name") or "").strip(),
        }
