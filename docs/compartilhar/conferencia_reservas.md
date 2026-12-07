# Conferência de reservas: voucher × sistema (PMS)

Extraído do projeto *automacao-b2b* (Tri Hotéis), em 07/12/2026, para ser reaproveitado em outro projeto.

Depois de inserir a reserva, o robô a reabre no sistema (no projeto de origem, o HITS PMS). Ele lê o que ficou gravado e compara campo a campo com o voucher. Quando existe um caminho de edição conhecido, corrige na hora. Tudo o que conferiu é gravado em banco, e uma tela mostra a última conferência de cada reserva. Em cada reserva, o botão "Ver campos" abre a tabela **Campo | Voucher | Sistema | Resultado**.

## 1. Prompts que deram origem

Foram quatro pedidos, feitos em sequência:

1. **Conferência no robô:**
   > Usaremos a estrutura de inserção da seguinte forma: localizar se a reserva não está em duplicidade > inserção da reserva > após isso conferência para ver se todos os dados estão corretos, se não, editar para o correto
2. **Aba na interface:**
   > Adicione a aba de conferência, para rodar a conferência das reservas já inseridas pelo piloto.
3. **Anexo:**
   > nos campos da conferencia, quero que valide também se foi anexado o voucher
4. **Promotor:**
   > ao final de toda reserva inserida, o robo deve colocar na aba promotor "PILOTO TESTE" e selecionar como em agências o seu nome.

Para pedir algo equivalente em outro projeto, um prompt-base:

> Depois de gravar cada registro no sistema X, reabra o registro e compare campo a campo com a origem (lista de campos). Para cada campo, devolva (esperado, gravado, situação), em que a situação é `correto`, `corrigido`, `divergente` ou `nao_aplicavel`. Corrija sozinho o que tiver caminho de edição seguro e marque o resto como divergente. Coluna que não foi lida conta como divergente. Grave cada conferência numa tabela e mostre numa aba com contadores, filtros (todas, nunca conferidas, com divergência, sem divergência), botão "Conferir" por linha e em lote, e "Ver campos" com a tabela Campo / Origem / Sistema / Resultado.

## 2. Arquitetura e contrato

```
Tela (app.js)  ──POST /api/conferencia/iniciar──▶  API (FastAPI)
      ▲                                               │
      └──GET /api/conferencia (última por reserva)    ▼
                                         robo.executar_conferencia (1 trabalho por vez)
                                               │  para cada localizador
                                               ▼
                         sistema.conferir_reserva(voucher, reserva)   ← Playwright
                           ├─ lê a tela da reserva: observação, anexo, promotor, arrumação
                           └─ lê a linha da lista → regras.conferir_linha_lista (função pura)
                                               │
                                               ▼
                     tabela conferencias (resultado + campos_json) → tela
```

**Contrato central:** `dict[campo, (esperado, gravado, situacao)]`

| situação | significado | selo na tela |
|---|---|---|
| `correto` | igual ao voucher | verde "Correto" |
| `corrigido` | estava errado e o robô corrigiu | laranja "Corrigido" |
| `divergente` | errado, sem correção automática (ou não foi lido) | vermelho "Divergente" |
| `nao_aplicavel` | não dá para conferir nesta execução | cinza "Não conferido" |

**Resultado da reserva:** `divergente` se algum campo for divergente; senão `corrigido` se algum campo foi corrigido; senão `ok`. Se a conferência falhar (sistema fora do ar, navegador caiu), o resultado é `erro`. Uma conferência com erro não conta como concluída.

**Lições do projeto de origem que valem para outros sistemas:**
- A lista de reservas pode trazer o mesmo voucher em várias linhas (por exemplo, o apartamento antigo, "Cancelado", depois de uma troca de quarto). Por isso, `escolher_linha_ativa` prefere a primeira linha que não está cancelada.
- O sistema mostra datas como `dd/mm/aa` e o voucher como `dd/mm/aaaa`. Normalize as duas antes de comparar (`_data_curta`). Valores são comparados como número, com tolerância de 0,01.
- Uma coluna que não foi lida nunca é tratada como correta.
- Os cartões de observação carregam depois do cabeçalho: tente até 10 vezes, com 500 ms entre as tentativas, antes de marcar divergência.


## 3. Regras de comparação (puras, sem navegador)

Arquivo de origem: `integrations/hits/regras.py`. São funções sem dependência de tela: dá para copiar e testar isoladas.

```python
def normalizar_espacos(texto: str | None) -> str:
    return re.sub(r"\s+", " ", texto or "").strip()
```

```python
def _data_curta(data: str) -> str:
    """'08/12/2026' ou '08/12/26 14:00' -> '08/12/26'."""
    achado = re.search(r"(\d{2})/(\d{2})/(\d{2,4})", data or "")
    if not achado:
        return (data or "").strip()
    dia, mes, ano = achado.groups()
    return f"{dia}/{mes}/{ano[-2:]}"
```

```python
def valor_texto_para_float(valor: str) -> float:
    """'1.850,00' -> 1850.0"""
    return float(valor.replace(".", "").replace(",", "."))
```

```python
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
```

```python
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

    resultado = {
        "check_in": item(dados.get("data_entrada", ""), "Check-in", _data_curta),
        "check_out": item(dados.get("data_saida", ""), "Check-out", _data_curta),
        "status": item("Confirmada", "Status", lambda t: (t or "").strip()),
        "hospedes": item(str(dados.get("qtd_hospedes", "")), "Adt./Cr.", hospedes,
                         lambda e, o: (e or "").strip() == o),
        "valor": item(dados.get("valor", ""), "Valor", lambda t: re.sub(r"[^\d.,]", "", t or ""), valor_igual),
    }
    if categoria_codigo:
        resultado["categoria"] = item(categoria_codigo, "Categoria de apartamento",
                                      lambda t: (t or "").strip().upper())
    return resultado
```

## 4. Leitura no sistema (Playwright)

Arquivo de origem: `integrations/hits/sistema_reservas.py`, classe `SistemaReservas`. Depende dos seletores do HITS (`config.SELETORES`, vindos de `config/selectors.yaml`) — num outro sistema, troque os seletores e mantenha o contrato `(esperado, gravado, situação)`.

### `conferir_reserva`

```python
def conferir_reserva(self, voucher: str, reserva: Reserva,
                     observacao_esperada: str | None = None) -> dict[str, tuple[str, str, str]]:
    """Última etapa da sessão única (duplicidade → inserção → conferência):
    lê de volta o que ficou gravado e compara com o voucher. Corrige
    sozinho o que tem caminho de edição conhecido — arrumação (lápis da
    governança) e anexo do PDF. O anexo do voucher é sempre conferido;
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
            self._abrir_reserva_conferida(voucher, hotel)
        resultado["observacao"] = self._conferir_observacao(observacao_esperada)
        resultado["anexo_pdf"] = self._conferir_anexo(reserva)
        if config.PROMOTOR:
            resultado["promotor"] = self._conferir_promotor()
        if reserva.dados.get("arrumacao"):
            resultado["arrumacao"] = self._conferir_arrumacao(list(reserva.dados["arrumacao"]))
        resultado.update(conferir_linha_lista(
            self._ler_linha_lista(voucher), reserva.dados, self.categoria_codigo or ""))
        self._fechar_aba_se_existir()
    except (ErroTemporario, ErroSistema, ErroValidacao):
        self.capturar_tela(reserva, invalidar_sessao=False)
        raise
    except ErroPlaywright as erro:  # inclui TimeoutError
        self.capturar_tela(reserva, invalidar_sessao=False)
        raise ErroTemporario(f"Falha do navegador na conferência: {erro}") from erro
    for campo, (esperado, gravado, status) in resultado.items():
        nivel = logging.WARNING if status == "divergente" else logging.INFO
        log.log(nivel, "Conferência %-11s %-10s voucher=%r HITS=%r", campo, status,
                esperado.replace("\n", " / "), gravado.replace("\n", " / "))
    return resultado
```

### `_conferir_observacao`

```python
def _conferir_observacao(self, esperado_externo: str | None = None) -> tuple[str, str, str]:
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
    return (esperado, " | ".join(textos)[:300] or "(sem observação)", "divergente")
```

### `_conferir_promotor`

```python
def _conferir_promotor(self) -> tuple[str, str, str]:
    """Promotor na reserva aberta; se faltar, põe e relê."""
    nome = config.PROMOTOR
    gravados = self._promotores_gravados()
    if nome.upper() in gravados:
        return (nome, nome, "correto")
    try:
        self._adicionar_promotor()
    except ErroSistema as erro:
        log.warning("Promotor ausente e não consegui pôr: %s", erro)
    depois = self._promotores_gravados()
    if nome.upper() in depois:
        return (nome, nome, "corrigido")
    return (nome, " | ".join(depois) or "(sem promotor)", "divergente")
```

### `_conferir_anexo`

```python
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
```

### `_conferir_arrumacao`

```python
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
```

### `_ler_linha_lista`

```python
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
```

## 5. Banco (SQLite)

Arquivo de origem: `web/banco.py`. Cada conferência vira uma linha; a tela mostra a última por localizador.

```sql
-- Resultado de cada conferência (a tela mostra a última por localizador).
CREATE TABLE IF NOT EXISTS conferencias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    localizador TEXT NOT NULL,
    voucher TEXT,
    hotel TEXT,
    conferido_em TEXT NOT NULL,
    resultado TEXT NOT NULL CHECK(resultado IN ('ok', 'corrigido', 'divergente', 'erro')),
    campos_json TEXT,
    detalhe TEXT,
    usuario TEXT
);
CREATE INDEX IF NOT EXISTS conferencias_localizador ON conferencias(localizador, id);
```

## 6. Orquestração (robô em segundo plano)

Arquivo de origem: `web/robo.py`. `_disparar`, `_mensagem`, `_atualizar`, `registrar_log`, `abrir_hits` e `com_retry` são utilitários do projeto (fila de 1 trabalhador, painel de progresso, log, sessão do navegador e repetição com espera).

```python
def nunca_conferidas() -> list[str]:
    """Reservas conferíveis que nenhuma conferência concluiu ainda (pedido de
    2026-12-07: "se já foi conferida em algum momento, não precisa repassar").
    Conferência que parou com erro (HITS fora, navegador caiu) não conta."""
    with connect() as conn:
        conferidas = {linha["localizador"] for linha in conn.execute(
            "SELECT DISTINCT localizador FROM conferencias WHERE resultado IN ('ok', 'corrigido', 'divergente')")}
    return [r["localizador"] for r in reservas_inseridas()
            if r["status"] in CONFERIVEIS and r["tem_dados"] and r["localizador"] not in conferidas]
```

```python
def iniciar_conferencia(usuario: str, localizadores: list[str] | None) -> int:
    alvo = [r["localizador"] for r in reservas_inseridas()
            if r["status"] in CONFERIVEIS and r["tem_dados"]
            and (localizadores is None or r["localizador"] in localizadores)]
    if not alvo:
        raise ValueError("Nenhuma reserva inserida para conferir.")
    _disparar("conferencia", usuario, len(alvo), executar_conferencia, usuario, alvo)
    return len(alvo)
```

```python
def executar_conferencia(usuario: str, localizadores: list[str]) -> str:
    problemas = validar_configuracao()
    if problemas:
        raise RuntimeError("Configuração do HITS: " + "; ".join(problemas))
    finais: dict[str, int] = {}
    registro = abrir_registro()
    try:
        _mensagem("Abrindo o HITS…")
        with abrir_hits() as sistema:
            for indice, localizador in enumerate(localizadores, start=1):
                if ESTADO["parar"]:
                    _mensagem("Parado a pedido antes da próxima reserva.", "aviso")
                    break
                resultado, interrompida = _conferir_um(usuario, localizador, sistema, registro)
                finais[resultado] = finais.get(resultado, 0) + 1
                _atualizar(feitos=indice)
                if interrompida:
                    _mensagem("Conferência cancelada pelo painel do HITS.", "aviso")
                    break
    finally:
        registro.fechar()
    partes = ", ".join(f"{n} {ROTULOS_CONFERENCIA[r]}" for r, n in finais.items())
    return (f"Conferência: {sum(finais.values())} de {len(localizadores)} reserva(s)"
            + (f" — {partes}." if partes else "."))
```

```python
def _salvar_conferencia(usuario: str, localizador: str, voucher: str | None, hotel: str, resultado: str,
                        campos: dict | None, detalhe: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO conferencias(localizador, voucher, hotel, conferido_em, resultado, campos_json, detalhe, usuario) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (localizador, voucher, hotel, now(), resultado,
             json.dumps(campos, ensure_ascii=False) if campos is not None else None, detalhe, usuario))
```

```python
def _conferir_um(usuario: str, localizador: str, sistema, registro: Registro) -> tuple[str, bool]:
    anterior = registro.obter(localizador) or {}
    voucher, hotel = anterior.get("voucher"), anterior.get("hotel") or ""
    _atualizar(atual={"localizador": localizador, "hotel": hotel, "voucher": voucher}, etapa="conferencia")
    _mensagem(f"Conferindo {localizador} (voucher {voucher}) — {hotel or 'hotel ?'}…")
    if not voucher or not anterior.get("dados_json"):
        detalhe = "Sem voucher ou sem os dados do voucher no registro do robô."
        _salvar_conferencia(usuario, localizador, voucher, hotel, "erro", None, detalhe)
        return "erro", False

    reserva = Reserva(dados=json.loads(anterior["dados_json"]))
    try:
        campos = com_retry(hits_config.TENTATIVAS, hits_config.ESPERA_INICIAL_SEGUNDOS)(sistema.conferir_reserva)(
            voucher, reserva, observacao_esperada=reserva.dados.get("observacao_hits") or None)
    except Exception as erro:  # noqa: BLE001 — registra e segue para a próxima
        detalhe = f"Conferência não concluída: {erro}"
        _salvar_conferencia(usuario, localizador, voucher, hotel, "erro", None, detalhe)
        registrar_log("ocorrencia", detalhe, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
        _mensagem(f"{localizador}: {detalhe}", "erro")
        return "erro", isinstance(erro, InterrupcaoManual)

    campos = {campo: list(valores) for campo, valores in campos.items()}
    divergentes = sorted(c for c, (_, _, st) in campos.items() if st == "divergente")
    corrigidos = sorted(c for c, (_, _, st) in campos.items() if st == "corrigido")
    extra = f" Corrigido na conferência: {', '.join(corrigidos)}." if corrigidos else ""
    if divergentes:
        resultado = "divergente"
        detalhe = f"Divergente em {', '.join(divergentes)} — editar no HITS.{extra}"
        registro.registrar(localizador, "conferir", f"Conferência avulsa: {detalhe}", voucher=voucher)
    else:
        resultado = "corrigido" if corrigidos else "ok"
        detalhe = f"Sem divergências ({len(campos)} campos).{extra}"
        registro.registrar(localizador, "concluida", f"Conferência avulsa: {detalhe}", voucher=voucher)
    _salvar_conferencia(usuario, localizador, voucher, hotel, resultado, campos, detalhe)
    registrar_log("conferencia", detalhe, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
    if corrigidos:
        registrar_log("alteracao", f"Corrigido na conferência: {', '.join(corrigidos)}.",
                      localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
    with connect() as conn:   # a mesma reserva pode estar na lista da coleta
        conn.execute("UPDATE fila SET status=?, detalhe=?, atualizado_em=? WHERE localizador=? AND voucher=?",
                     ("conferir" if divergentes else "concluida", detalhe, now(), localizador, voucher))
    _mensagem(f"{localizador}: {detalhe}", "aviso" if divergentes else "info")
    return resultado, False
```

## 7. API (FastAPI)

Arquivo de origem: `web/app.py`.

```python
class PedidoConferencia(BaseModel):
    localizadores: list[str] | None = None   # None = todas as conferíveis


@app.get("/api/conferencia")
def estado_conferencia(user=Depends(require_user)):
    reservas = robo.reservas_inseridas()
    with connect() as conn:
        ultimas = {linha["localizador"]: dict(linha) for linha in conn.execute("""
            SELECT c.localizador, c.voucher, c.conferido_em, c.resultado, c.campos_json, c.detalhe, c.usuario
            FROM conferencias c
            JOIN (SELECT localizador, MAX(id) AS id FROM conferencias GROUP BY localizador) u ON u.id = c.id
        """).fetchall()}
    for reserva in reservas:
        ultima = ultimas.get(reserva["localizador"])
        if ultima:
            ultima["campos"] = json.loads(ultima.pop("campos_json") or "null")
        reserva["ultima_conferencia"] = ultima
        reserva["conferivel"] = reserva["status"] in robo.CONFERIVEIS and reserva["tem_dados"]
    return {"robo": robo.instantaneo(), "agenda": _estado_agenda(), "reservas": reservas}


@app.post("/api/conferencia/iniciar", status_code=202)
def iniciar_conferencia(data: PedidoConferencia, user=Depends(require_user)):
    try:
        quantidade = robo.iniciar_conferencia(user["display_name"], data.localizadores)
    except robo.RoboOcupado as erro:
        raise HTTPException(409, str(erro))
    except ValueError as erro:
        raise HTTPException(400, str(erro))
    return {"ok": True, "quantidade": quantidade}
```

## 8. Tela

### HTML (`web/static/index.html`)

```html
<section id="conferencia" class="panel hidden" aria-labelledby="conferenciaTitulo">
  <div class="cabecalho-pagina">
    <div>
      <h1 id="conferenciaTitulo">Confer&ecirc;ncia das reservas inseridas</h1>
      <p class="resumo">Reabre no HITS as reservas que o rob&ocirc; inseriu e compara com o voucher: check-in, check-out, status, h&oacute;spedes, valor, observa&ccedil;&atilde;o, promotor e se o voucher est&aacute; anexado.</p>
      <p id="agendaConferencia" class="agenda-linha"></p>
    </div>
    <div class="acoes-cabecalho">
      <button id="btnConferirSelecionadas" type="button" onclick="conferir(selecionadasConferencia())">Conferir selecionadas</button>
    </div>
  </div>
  <div class="cartoes">
    <div class="cartao"><div class="rotulo">Inseridas pelo rob&ocirc;</div><div class="valor" id="qtdInseridas">&mdash;</div></div>
    <div class="cartao parcial"><div class="rotulo">Nunca conferidas</div><div class="valor" id="qtdNuncaConferidas">&mdash;</div></div>
    <div class="cartao ok"><div class="rotulo">Sem diverg&ecirc;ncia</div><div class="valor" id="qtdSemDivergencia">&mdash;</div></div>
    <div class="cartao falha"><div class="rotulo">Com diverg&ecirc;ncia ou erro</div><div class="valor" id="qtdDivergentes">&mdash;</div></div>
  </div>
  <div class="progresso-slot"></div>
  <div class="barra-filtros">
    <div class="campo campo-chips">
      <span class="rotulo-campo">Mostrar</span>
      <div id="conferenciaFiltros" class="chips" role="tablist" aria-label="Filtrar reservas">
        <button type="button" class="chip log-tipo active" data-filtro="">Todas</button>
        <button type="button" class="chip log-tipo" data-filtro="nunca">Nunca conferidas</button>
        <button type="button" class="chip log-tipo" data-filtro="divergente">Com diverg&ecirc;ncia</button>
        <button type="button" class="chip log-tipo" data-filtro="ok">Sem diverg&ecirc;ncia</button>
      </div>
    </div>
    <div class="campo largo">
      <label for="conferenciaBusca">Buscar</label>
      <input id="conferenciaBusca" type="search" placeholder="Localizador, voucher ou hotel">
    </div>
  </div>
  <div class="tabela-scroll">
    <table class="tabela-movel tabela-texto tabela-reservas tabela-conferencia">
      <thead><tr><th class="col-check"><input id="conferenciaTodas" type="checkbox" aria-label="Selecionar todas as reservas confer&iacute;veis"></th><th>Localizador</th><th>Hotel</th><th>Situa&ccedil;&atilde;o no rob&ocirc;</th><th>&Uacute;ltima confer&ecirc;ncia</th><th></th></tr></thead>
      <tbody id="conferenciaCorpo"></tbody>
    </table>
  </div>
</section>
```

### JavaScript (`web/static/app.js`)

`api`, `esc`, `toast`, `dataHora`, `statusBadge`, `categoriaInfo`, `renderProgresso` e `agendarAtualizacao` são utilitários do projeto (fetch com sessão, escape de HTML, aviso, data, selo, etc.).

```javascript
document.getElementById("conferenciaFiltros").addEventListener("click",event=>{const b=event.target.closest("[data-filtro]");if(!b)return;conferenciaFiltro=b.dataset.filtro;document.querySelectorAll("#conferenciaFiltros .log-tipo").forEach(x=>x.classList.toggle("active",x===b));renderConferencia();});
document.getElementById("conferenciaBusca").addEventListener("input",()=>renderConferencia());
document.getElementById("conferenciaTodas").addEventListener("change",event=>{document.querySelectorAll("[data-selecionar]:not(:disabled)").forEach(c=>{c.checked=event.target.checked;c.checked?selecionadas.add(c.dataset.selecionar):selecionadas.delete(c.dataset.selecionar);});atualizarBotaoConferir();});
document.getElementById("conferenciaCorpo").addEventListener("change",event=>{const c=event.target.closest("[data-selecionar]");if(!c)return;c.checked?selecionadas.add(c.dataset.selecionar):selecionadas.delete(c.dataset.selecionar);atualizarBotaoConferir();});
document.getElementById("conferenciaCorpo").addEventListener("click",event=>{
  const b=event.target.closest("[data-conferir]");if(b){conferir([b.dataset.conferir]);return;}
  const d=event.target.closest("[data-detalhes]");if(d){const loc=d.dataset.detalhes;abertas.has(loc)?abertas.delete(loc):abertas.add(loc);renderConferencia();}
});
```

```javascript
const RESULTADOS = {ok:["Sem divergência","s-concluida"],corrigido:["Corrigida","s-conferir"],divergente:["Com divergência","s-erro"],erro:["Não conferida","s-erro"]};
const CAMPOS = {check_in:"Check-in",check_out:"Check-out",status:"Status",hospedes:"Hóspedes",valor:"Valor",categoria:"Categoria",observacao:"Observação",anexo_pdf:"Voucher anexado",arrumacao:"Arrumação",promotor:"Promotor"};
const STATUS_CAMPO = {correto:["Correto","s-concluida"],corrigido:["Corrigido","s-conferir"],divergente:["Divergente","s-erro"],nao_aplicavel:["Não conferido","s-neutro"]};
let conferencia = {reservas:[]};
let conferenciaFiltro = "";
const selecionadas = new Set();
const abertas = new Set();

async function carregarConferencia(){
  conferencia=await api("/api/conferencia");
  roboAtual=conferencia.robo;
  const existentes=new Set(conferencia.reservas.filter(x=>x.conferivel).map(x=>x.localizador));
  [...selecionadas].forEach(l=>{if(!existentes.has(l))selecionadas.delete(l);});
  renderProgresso(conferencia.robo);
  renderConferencia();
  agendarAtualizacao();
}
function filtroConferencia(x){
  const u=x.ultima_conferencia;
  if(conferenciaFiltro==="nunca"&&u)return false;
  if(conferenciaFiltro==="divergente"&&!(u&&["divergente","erro"].includes(u.resultado)))return false;
  if(conferenciaFiltro==="ok"&&!(u&&["ok","corrigido"].includes(u.resultado)))return false;
  const busca=document.getElementById("conferenciaBusca").value.trim().toLowerCase();
  return !busca||[x.localizador,x.voucher,x.hotel].some(v=>String(v||"").toLowerCase().includes(busca));
}
function renderConferencia(){
  document.getElementById("agendaConferencia").innerHTML=textoAgenda(conferencia.agenda?.conferencia,"Conferência automática das reservas nunca conferidas");
  const lista=conferencia.reservas, r=conferencia.robo||{rodando:false};
  const conta=fn=>lista.filter(fn).length;
  document.getElementById("qtdInseridas").textContent=lista.length;
  document.getElementById("qtdNuncaConferidas").textContent=conta(x=>!x.ultima_conferencia);
  document.getElementById("qtdSemDivergencia").textContent=conta(x=>["ok","corrigido"].includes(x.ultima_conferencia?.resultado));
  document.getElementById("qtdDivergentes").textContent=conta(x=>["divergente","erro"].includes(x.ultima_conferencia?.resultado));
  const visiveis=lista.filter(filtroConferencia);
  const corpo=document.getElementById("conferenciaCorpo");
  if(!visiveis.length){corpo.innerHTML=`<tr><td colspan="6" class="vazio">${lista.length?"Nenhuma reserva neste filtro.":"Nenhuma reserva inserida pelo robô ainda."}</td></tr>`;atualizarBotaoConferir();return;}
  corpo.innerHTML=visiveis.map(x=>{
    const u=x.ultima_conferencia, atual=r.rodando&&r.atual?.localizador===x.localizador;
    const pode=x.conferivel&&!r.rodando;
    const motivo=x.conferivel?"":(x.tem_dados?"Só reservas concluídas ou a conferir":"Sem dados do voucher no registro");
    const [rotulo,classe]=u?RESULTADOS[u.resultado]:["Nunca conferida","s-neutro"];
    const linhas=[`<tr class="${atual?"linha-atual":""}">
      <td class="col-check"><input type="checkbox" data-selecionar="${esc(x.localizador)}" ${selecionadas.has(x.localizador)?"checked":""} ${pode?"":"disabled"} aria-label="Selecionar ${esc(x.localizador)}" title="${esc(motivo)}"></td>
      <td data-rotulo="Localizador"><strong>${esc(x.localizador)}</strong><small>Voucher ${esc(x.voucher)}</small></td>
      <td data-rotulo="Hotel">${esc(x.hotel||"—")}${categoriaInfo(x)}</td>
      <td data-rotulo="Situação no robô">${statusBadge(x.status)}<small>${dataHora(x.atualizado_em)}</small></td>
      <td data-rotulo="Última conferência"><span class="status ${classe}">${rotulo}</span>${u?`<small>${dataHora(u.conferido_em)} · ${esc(u.usuario||"—")}</small><small class="detalhe">${esc(u.detalhe||"")}</small>`:""}</td>
      <td class="acao"><div class="acao-botoes">${u?.campos?`<button class="secondary mini" type="button" data-detalhes="${esc(x.localizador)}" aria-expanded="${abertas.has(x.localizador)}">${abertas.has(x.localizador)?"Ocultar campos":"Ver campos"}</button> `:""}${pode?`<button class="secondary mini" type="button" data-conferir="${esc(x.localizador)}">Conferir</button>`:""}</div></td>
    </tr>`];
    if(u?.campos&&abertas.has(x.localizador)){
      linhas.push(`<tr class="linha-campos"><td></td><td colspan="5"><table class="tabela-campos"><thead><tr><th>Campo</th><th>Voucher</th><th>HITS</th><th>Resultado</th></tr></thead><tbody>${
        Object.entries(u.campos).map(([campo,[esperado,gravado,st]])=>{const [rs,cs]=STATUS_CAMPO[st]||[st,"s-neutro"];return `<tr><td>${esc(CAMPOS[campo]||campo)}</td><td>${esc(esperado||"—")}</td><td>${esc(gravado||"—")}</td><td><span class="status ${cs}">${rs}</span></td></tr>`;}).join("")
      }</tbody></table></td></tr>`);
    }
    return linhas.join("");
  }).join("");
  atualizarBotaoConferir();
}
function selecionadasConferencia(){return [...selecionadas];}
function atualizarBotaoConferir(){
  const b=document.getElementById("btnConferirSelecionadas"),n=selecionadas.size,rodando=Boolean(conferencia.robo?.rodando);
  b.disabled=rodando||!n;b.textContent=n?`Conferir ${n} selecionada(s)`:"Conferir selecionadas";
  const todas=document.getElementById("conferenciaTodas"),marcaveis=document.querySelectorAll("[data-selecionar]:not(:disabled)");
  todas.disabled=rodando||!marcaveis.length;todas.checked=marcaveis.length>0&&[...marcaveis].every(c=>c.checked);
}
async function conferir(localizadores){
  if(!localizadores.length)return;
  if(!confirm(`Conferir ${localizadores.length} reserva(s) no HITS?\n\nO robô vai abrir o HITS neste computador e ler cada reserva. Se o voucher não estiver anexado e houver o PDF guardado, ele anexa de novo.`))return;
  try{const r=await api("/api/conferencia/iniciar",{method:"POST",body:JSON.stringify({localizadores})});selecionadas.clear();toast(`Conferência de ${r.quantidade} reserva(s) iniciada.`);await carregarConferencia();}
  catch(e){toast(e.message);}
}
```

### CSS (`web/static/style.css`)

As variáveis (`--ok-fundo`, `--falha-texto`, `--laranja-suave`…) vêm da folha base do projeto; troque pelas cores do outro projeto.

```css
.tabela-reservas td small, .tabela-log td small { display: block; color: var(--texto-suave); font-size: 0.76rem; margin-top: 0.1rem; }
.tabela-reservas td small.detalhe { max-width: 340px; overflow-wrap: anywhere; }
.tabela-reservas td.acao { text-align: right; white-space: nowrap; }
.acao-botoes { display: inline-flex; gap: 0.35rem; flex-wrap: wrap; justify-content: flex-end; }
th.col-check, td.col-check { width: 2.2rem; }
tr.linha-atual td { background: color-mix(in srgb, var(--laranja-suave) 70%, var(--fundo-card)); }
tr.linha-campos td { background: var(--fundo); }
table.tabela-campos { margin: 0.2rem 0; box-shadow: none; }
table.tabela-campos th, table.tabela-campos td { font-size: 0.8rem; padding: 0.4rem 0.6rem; }

/* Selo de situação (mesmo desenho da .pilula da Central). */
.status {
  display: inline-flex; align-items: center; padding: 0.14rem 0.62rem; border-radius: 999px;
  font-size: 0.74rem; font-weight: 700; white-space: nowrap; line-height: 1.5;
  background: var(--fundo); color: var(--texto-suave); border: 1px solid var(--borda-card);
}
.s-concluida { background: var(--ok-fundo); color: var(--ok-texto); border-color: var(--ok-linha); }
.s-pendente, .s-aguardando, .s-inserindo, .s-categoria { background: var(--parcial-fundo); color: var(--parcial-texto); border-color: var(--parcial-linha); }
.s-erro { background: var(--falha-fundo); color: var(--falha-texto); border-color: var(--falha-linha); }
.s-conferir { background: var(--laranja-suave); color: var(--laranja-texto); border-color: color-mix(in srgb, var(--laranja) 35%, transparent); }
```
