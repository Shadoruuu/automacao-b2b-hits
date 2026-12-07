let currentUser = null;

function esc(v){return String(v ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
async function api(url, options={}) {
  const response=await fetch(url,{headers:{"Content-Type":"application/json"},...options});
  const data=await response.json().catch(()=>({}));
  if(response.status===401 && !url.startsWith("/api/auth/")){showAuthScreen();throw new Error("Sua sessão expirou. Entre novamente.");}
  if(!response.ok){const error=new Error(data.detail||"Não foi possível realizar a operação.");error.status=response.status;throw error;}
  return data;
}
function toast(message){const el=document.getElementById("toast");el.textContent=message;el.classList.add("show");setTimeout(()=>el.classList.remove("show"),3000);}

function applyTheme(theme){
  const dark=theme==="dark";
  document.documentElement.dataset.theme=dark?"dark":"light";
  const button=document.getElementById("themeToggle");
  if(button){button.innerHTML=dark?'☀ <span>Tema claro</span>':'☾ <span>Tema escuro</span>';button.setAttribute("aria-label",dark?"Ativar tema claro":"Ativar tema escuro");button.title=dark?"Ativar tema claro":"Ativar tema escuro";}
}
function toggleTheme(){const next=document.documentElement.dataset.theme==="dark"?"light":"dark";localStorage.setItem("automacaoB2bTheme",next);applyTheme(next);}

function setDesktopSidebarCollapsed(collapsed){
  const shell=document.getElementById("appShell"),button=document.getElementById("desktopSidebarToggle");
  shell.classList.toggle("desktop-sidebar-collapsed",collapsed);
  button.setAttribute("aria-expanded",String(!collapsed));
  button.setAttribute("aria-label",collapsed?"Expandir menu lateral":"Recolher menu lateral");
  button.title=collapsed?"Expandir menu lateral":"Recolher menu lateral";
}
function toggleDesktopSidebar(){
  const collapsed=!document.getElementById("appShell").classList.contains("desktop-sidebar-collapsed");
  setDesktopSidebarCollapsed(collapsed);
  localStorage.setItem("automacaoB2bSidebarCollapsed",String(collapsed));
}
function toggleMobileMenu(force){
  const button=document.getElementById("mobileMenuToggle"),menu=document.getElementById("topbarMenu");
  const open=typeof force==="boolean"?force:button.getAttribute("aria-expanded")!=="true";
  button.setAttribute("aria-expanded",String(open));
  button.setAttribute("aria-label",open?"Fechar menu de navegação":"Abrir menu de navegação");
  menu.classList.toggle("open",open);
}
function showTab(id){
  document.querySelectorAll(".panel").forEach(p=>p.classList.toggle("hidden",p.id!==id));
  document.querySelectorAll(".tab").forEach(t=>t.classList.toggle("active",t.dataset.tab===id));
  toggleMobileMenu(false);
  if(id==="users"&&currentUser?.role==="admin")renderUsers().catch(e=>toast(e.message));
  const comRobo=id==="coleta"||id==="conferencia";
  if(!comRobo){document.getElementById("progresso").classList.add("hidden");pararAtualizacao();}
  if(id==="coleta")carregarColeta().catch(e=>toast(e.message));
  if(id==="conferencia")carregarConferencia().catch(e=>toast(e.message));
  if(id==="log")carregarLog().catch(e=>toast(e.message));
}

function showAuthScreen(firstSetup=false){
  currentUser=null;
  document.getElementById("appShell").hidden=true;
  document.getElementById("authScreen").classList.remove("hidden");
  document.getElementById("setupForm").classList.toggle("hidden",!firstSetup);
  document.getElementById("loginForm").classList.toggle("hidden",firstSetup);
  document.getElementById("authTitle").textContent=firstSetup?"Configure o acesso inicial":"Entrar no sistema";
  document.getElementById("authDescription").textContent=firstSetup?"Crie a conta ADMIN para começar a cadastrar os acessos da equipe.":"Use seu usuário e senha para acessar sua área.";
  document.getElementById("authError").textContent="";
}
function setGreeting(){
  const hour=new Date().getHours();const greeting=hour<12?"Bom dia":hour<18?"Boa tarde":"Boa noite";
  document.getElementById("welcomeTitle").textContent=`${greeting}, ${currentUser.display_name}!`;
  const today=new Date().toLocaleDateString("pt-BR",{weekday:"long",day:"2-digit",month:"2-digit",year:"numeric"});
  document.getElementById("welcomeSubtitle").textContent=today;
}
function enterApp(user){
  currentUser=user;
  const isAdmin=user.role==="admin";
  document.getElementById("authScreen").classList.add("hidden");
  document.getElementById("appShell").hidden=false;
  setDesktopSidebarCollapsed(localStorage.getItem("automacaoB2bSidebarCollapsed")==="true");
  document.querySelectorAll("[data-admin-only]").forEach(el=>el.classList.toggle("role-hidden",!isAdmin));
  document.getElementById("userBadge").textContent=`${user.display_name} · ${isAdmin?"ADMIN":"OPERADOR"}`;
  setGreeting();
  showTab("coleta");
}
async function initialize(){
  try{
    const state=await api("/api/auth/status");
    if(state.user)enterApp(state.user);else showAuthScreen(!state.configured);
  }catch(e){document.getElementById("authError").textContent=e.message;}
}
async function logout(){pararAtualizacao();try{await api("/api/auth/logout",{method:"POST"});}finally{showAuthScreen(false);}}

async function renderUsers(){
  const users=await api("/api/admin/users");
  document.getElementById("userList").innerHTML=users.filter(u=>u.role==="operador").map(u=>`<article class="user-row"><div><strong>${esc(u.display_name)}</strong><small>Usuário: ${esc(u.username)}</small></div><button class="danger-button" data-delete-username="${esc(u.username)}" data-delete-name="${esc(u.display_name)}">Excluir acesso</button></article>`).join("")||'<p class="muted empty-users">Nenhum acesso de operador cadastrado.</p>';
}
async function createAccount(event){
  event.preventDefault();const form=event.currentTarget;const values=Object.fromEntries(new FormData(form));
  try{await api("/api/admin/users",{method:"POST",body:JSON.stringify(values)});form.reset();toast("Acesso criado.");await renderUsers();}
  catch(e){toast(e.message);}
}
async function deleteUser(username,name){
  if(!confirm(`Excluir o acesso de ${name}?`))return;
  try{await api(`/api/admin/users/${encodeURIComponent(username)}`,{method:"DELETE"});toast("Acesso excluído.");await renderUsers();}
  catch(e){toast(e.message);}
}

document.getElementById("loginForm").addEventListener("submit",async event=>{
  event.preventDefault();const form=event.currentTarget;const data=Object.fromEntries(new FormData(form));
  try{const result=await api("/api/auth/login",{method:"POST",body:JSON.stringify(data)});form.reset();enterApp(result.user);}
  catch(e){document.getElementById("authError").textContent=e.message;}
});
document.getElementById("setupForm").addEventListener("submit",async event=>{
  event.preventDefault();const form=event.currentTarget;
  const data={username:document.getElementById("setupUsername").value,display_name:document.getElementById("setupName").value,password:document.getElementById("setupPassword").value};
  try{await api("/api/auth/setup",{method:"POST",body:JSON.stringify(data)});form.reset();showAuthScreen(false);document.getElementById("authError").textContent="Conta ADMIN criada. Entre com seu usuário e senha.";}
  catch(e){document.getElementById("authError").textContent=e.message;}
});
document.getElementById("createUserForm").addEventListener("submit",createAccount);
document.getElementById("userList").addEventListener("click",event=>{const button=event.target.closest("[data-delete-username]");if(button)deleteUser(button.dataset.deleteUsername,button.dataset.deleteName);});
document.addEventListener("keydown",event=>{if(event.key==="Escape")toggleMobileMenu(false);});
document.getElementById("conferenciaFiltros").addEventListener("click",event=>{const b=event.target.closest("[data-filtro]");if(!b)return;conferenciaFiltro=b.dataset.filtro;document.querySelectorAll("#conferenciaFiltros .log-tipo").forEach(x=>x.classList.toggle("active",x===b));renderConferencia();});
document.getElementById("conferenciaBusca").addEventListener("input",()=>renderConferencia());
document.getElementById("conferenciaTodas").addEventListener("change",event=>{document.querySelectorAll("[data-selecionar]:not(:disabled)").forEach(c=>{c.checked=event.target.checked;c.checked?selecionadas.add(c.dataset.selecionar):selecionadas.delete(c.dataset.selecionar);});atualizarBotaoConferir();});
document.getElementById("conferenciaCorpo").addEventListener("change",event=>{const c=event.target.closest("[data-selecionar]");if(!c)return;c.checked?selecionadas.add(c.dataset.selecionar):selecionadas.delete(c.dataset.selecionar);atualizarBotaoConferir();});
document.getElementById("conferenciaCorpo").addEventListener("click",event=>{
  const b=event.target.closest("[data-conferir]");if(b){conferir([b.dataset.conferir]);return;}
  const d=event.target.closest("[data-detalhes]");if(d){const loc=d.dataset.detalhes;abertas.has(loc)?abertas.delete(loc):abertas.add(loc);renderConferencia();}
});
document.getElementById("logTipos").addEventListener("click",event=>{const b=event.target.closest("[data-tipo]");if(!b)return;logTipo=b.dataset.tipo;document.querySelectorAll(".log-tipo").forEach(x=>x.classList.toggle("active",x===b));carregarLog().catch(e=>toast(e.message));});
document.getElementById("logBusca").addEventListener("input",()=>{clearTimeout(logBuscaTimer);logBuscaTimer=setTimeout(()=>carregarLog().catch(e=>toast(e.message)),300);});
applyTheme(localStorage.getItem("automacaoB2bTheme")||"light");
initialize();

// ------------------------------------------------------------ coleta
const STATUS = {
  pendente:["Pendente","s-pendente"], aguardando:["Na fila","s-aguardando"], inserindo:["Inserindo…","s-inserindo"],
  concluida:["Concluída","s-concluida"], conferir:["Conferir no HITS","s-conferir"], criada:["Criada sem correção","s-erro"],
  correcao_pendente:["Correção pendente","s-erro"], incerta:["Incerta — verificar no HITS","s-conferir"],
  duplicada:["Já existe no HITS","s-neutro"], bloqueada:["Bloqueada","s-erro"], erro:["Erro","s-erro"],
  nao_reconhecido:["Voucher não reconhecido","s-neutro"]
};
const ETAPAS = ["leitura","criacao","correcao","conferencia"];
const TITULOS_ROBO = {coleta:["Coletando e-mails…","Coleta finalizada","e-mail(s)"], insercao:["Inserindo no HITS…","Inserção finalizada","reserva(s)"], conferencia:["Conferindo no HITS…","Conferência finalizada","reserva(s)"]};
let coleta = {robo:{rodando:false}, reservas:[], inseriveis:[], inseriveis_em_lote:[]};
let coletaTimer = null;
let roboAtual = {rodando:false};
let ultimoRodando = false;

// Categoria vendida no voucher × categoria em que a reserva ficou no HITS.
function categoriaInfo(x){
  if(x.categoria_alocada&&x.categoria_diferente)return `<span class="status s-categoria" title="O voucher vendeu ${esc(x.categoria||"—")}; a reserva ficou em ${esc(x.categoria_alocada)} no HITS.">Categoria diferente</span><small class="categoria-troca">Voucher: <b>${esc(x.categoria||"—")}</b> → HITS: <b>${esc(x.categoria_alocada)}</b></small>`;
  if(x.categoria_alocada)return `<small>Categoria: ${esc(x.categoria_alocada)}</small>`;
  return x.categoria?`<small>Categoria: ${esc(x.categoria)}</small>`:"";
}
function statusBadge(status){const [rotulo,classe]=STATUS[status]||[status,"s-neutro"];return `<span class="status ${classe}">${esc(rotulo)}</span>`;}
function dataHora(v){return v?new Date(v).toLocaleString("pt-BR",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"}):"—";}
function dataCurta(v){if(!v)return "—";const m=String(v).match(/^(\d{4})-(\d{2})-(\d{2})/);return m?`${m[3]}/${m[2]}`:esc(v);}

async function carregarColeta(){
  coleta=await api("/api/coleta");
  roboAtual=coleta.robo;
  renderColeta();
  agendarAtualizacao();
}
function abaAtual(){return document.querySelector(".panel:not(.hidden)")?.id;}
function agendarAtualizacao(){
  clearTimeout(coletaTimer);
  const aba=abaAtual();
  if(!currentUser||!["coleta","conferencia"].includes(aba))return;
  const carregar=aba==="coleta"?carregarColeta:carregarConferencia;
  coletaTimer=setTimeout(()=>carregar().catch(()=>agendarAtualizacao()),roboAtual.rodando?1500:10000);
}
function pararAtualizacao(){clearTimeout(coletaTimer);coletaTimer=null;}

function renderColeta(){
  const r=coleta.robo, lista=coleta.reservas;
  const conta=fn=>lista.filter(fn).length;
  document.getElementById("qtdPendentes").textContent=conta(x=>coleta.inseriveis_em_lote.includes(x.status)&&!["erro","criada","correcao_pendente"].includes(x.status));
  document.getElementById("qtdProblemas").textContent=conta(x=>["bloqueada","erro","criada","correcao_pendente","nao_reconhecido"].includes(x.status));
  document.getElementById("qtdConferir").textContent=conta(x=>["conferir","incerta"].includes(x.status));
  document.getElementById("qtdConcluidas").textContent=conta(x=>["concluida","duplicada"].includes(x.status));
  const u=coleta.ultima_coleta;
  document.getElementById("ultimaColeta").textContent=u?`Última coleta em ${dataHora(u.criado_em)} por ${u.usuario||"—"}. ${u.detalhe}`:"Nenhuma coleta feita ainda.";
  const emLote=conta(x=>coleta.inseriveis_em_lote.includes(x.status));
  document.getElementById("btnColetar").disabled=r.rodando;
  const btnTodas=document.getElementById("btnInserirTodas");
  btnTodas.disabled=r.rodando||!emLote;
  btnTodas.textContent=emLote?`Inserir ${emLote} pendente(s) no HITS`:"Inserir pendentes no HITS";
  renderProgresso(r);
  const corpo=document.getElementById("reservasCorpo");
  if(!lista.length){corpo.innerHTML=`<tr><td colspan="7" class="vazio">${u?"Nenhum e-mail não lido na pasta na última coleta.":"Clique em “Coletar e-mails não lidos” para buscar as reservas."}</td></tr>`;return;}
  corpo.innerHTML=lista.map(x=>{
    const atual=r.rodando&&r.atual?.entry_id===x.entry_id;
    const pode=!r.rodando&&coleta.inseriveis.includes(x.status);
    const rotuloBotao=x.status==="conferir"?"Reconferir":["erro","criada","correcao_pendente"].includes(x.status)?"Tentar de novo":"Inserir";
    return `<tr class="${atual?"linha-atual":""}">
      <td data-label="Recebido">${dataHora(x.recebido_em)}</td>
      <td data-label="Localizador"><strong>${esc(x.localizador||"—")}</strong>${x.voucher?`<small>Voucher ${esc(x.voucher)}</small>`:""}${x.localizador?"":`<small>${esc(x.assunto||"")}</small>`}</td>
      <td data-label="Hotel">${esc(x.hotel||"—")}${categoriaInfo(x)}</td>
      <td data-label="Período">${dataCurta(x.check_in)} → ${dataCurta(x.check_out)}${x.composicao?`<small>${esc(x.composicao)}</small>`:""}</td>
      <td data-label="Hóspede">${esc(x.hospede||"—")}</td>
      <td data-label="Situação">${statusBadge(x.status)}${x.detalhe?`<small class="detalhe">${esc(x.detalhe)}</small>`:""}</td>
      <td class="acao">${pode?`<button class="secondary mini" type="button" data-inserir="${esc(x.entry_id)}">${rotuloBotao}</button>`:""}</td>
    </tr>`;}).join("");
}
function renderProgresso(r){
  const caixa=document.getElementById("progresso");
  const mostrar=r.rodando||r.resultado||r.erro;
  caixa.classList.toggle("hidden",!mostrar);
  if(!mostrar)return;
  const insercao=r.tipo==="insercao";
  const [rodando,finalizado,unidade]=TITULOS_ROBO[r.tipo]||TITULOS_ROBO.coleta;
  document.getElementById("progressoTitulo").textContent=r.rodando?rodando:(r.erro?"Interrompido":finalizado);
  const atual=r.atual?(r.atual.localizador?`${r.atual.localizador}${r.atual.hotel?" · "+r.atual.hotel:""}`:(r.atual.assunto||"")):"";
  document.getElementById("progressoAtual").textContent=r.rodando?atual:(r.erro||r.resultado||"");
  const pct=r.total?Math.round(100*r.feitos/r.total):(r.rodando?0:100);
  document.getElementById("progressoBarra").style.width=`${pct}%`;
  caixa.querySelector(".barra").setAttribute("aria-valuenow",String(pct));
  caixa.classList.toggle("progresso-erro",Boolean(r.erro));
  document.getElementById("progressoContagem").textContent=r.total?`${r.feitos} de ${r.total} ${unidade} · iniciado por ${r.usuario||"—"}`:`Iniciado por ${r.usuario||"—"}`;
  const etapas=document.getElementById("etapas");
  etapas.classList.toggle("hidden",!(insercao&&r.rodando));
  const idx=ETAPAS.indexOf(r.etapa);
  etapas.querySelectorAll("li").forEach((li,i)=>{li.classList.toggle("feita",idx>i);li.classList.toggle("atual",idx===i);});
  const parar=document.getElementById("btnParar");
  parar.classList.toggle("hidden",!(r.rodando&&r.tipo!=="coleta"));
  parar.disabled=Boolean(r.parar);parar.textContent=r.parar?"Parada pedida…":"Parar após a atual";
  const aviso=document.getElementById("intervencao");
  aviso.classList.toggle("hidden",!r.intervencao);
  aviso.textContent=r.intervencao?`O robô pausou e espera alguém na janela do HITS. ${r.intervencao}`:"";
  document.getElementById("progressoMensagens").innerHTML=(r.mensagens||[]).slice(-12).reverse().map(m=>`<li class="msg-${esc(m.nivel)}"><time>${esc(m.hora)}</time>${esc(m.texto)}</li>`).join("");
  if(ultimoRodando&&!r.rodando)toast(r.erro?`Robô interrompido: ${r.erro}`:(r.resultado||"Concluído."));
  ultimoRodando=r.rodando;
}
async function coletar(){
  try{await api("/api/coleta/iniciar",{method:"POST"});toast("Coleta iniciada.");await carregarColeta();}
  catch(e){toast(e.message);}
}
async function inserir(ids){
  const qtd=ids?ids.length:coleta.reservas.filter(x=>coleta.inseriveis_em_lote.includes(x.status)).length;
  if(!confirm(`Inserir ${qtd} reserva(s) no HITS?\n\nO robô vai abrir o HITS neste computador e gravar as reservas. Acompanhe a janela: se precisar de ajuda, ele pausa e espera.`))return;
  try{const r=await api("/api/coleta/inserir",{method:"POST",body:JSON.stringify({entry_ids:ids})});toast(`Inserção de ${r.quantidade} reserva(s) iniciada.`);await carregarColeta();}
  catch(e){toast(e.message);}
}
async function pararRobo(){
  try{await api("/api/coleta/parar",{method:"POST"});await (abaAtual()==="conferencia"?carregarConferencia():carregarColeta());}
  catch(e){toast(e.message);}
}
document.getElementById("reservasCorpo").addEventListener("click",event=>{const b=event.target.closest("[data-inserir]");if(b)inserir([b.dataset.inserir]);});

// ------------------------------------------------------------ log
const TIPOS_LOG = {insercao:["Inserção","s-concluida"],alteracao:["Alteração","s-conferir"],cancelamento:["Cancelamento","s-erro"],conferencia:["Conferência","s-aguardando"],ocorrencia:["Ocorrência","s-neutro"],coleta:["Coleta","s-pendente"]};
let logTipo = "";
let logBuscaTimer = null;
async function carregarLog(){
  const params=new URLSearchParams();
  if(logTipo)params.set("tipo",logTipo);
  const busca=document.getElementById("logBusca").value.trim();
  if(busca)params.set("busca",busca);
  const dados=await api(`/api/log?${params}`);
  document.querySelectorAll(".log-tipo[data-tipo]").forEach(b=>{const n=b.querySelector("span");if(n)n.textContent=dados.totais[b.dataset.tipo]??0;});
  const vazio=logTipo==="cancelamento"&&!busca?"Nenhum cancelamento registrado. O robô ainda não cancela reservas no HITS.":"Nenhum registro encontrado.";
  document.getElementById("logCorpo").innerHTML=dados.registros.map(x=>{const [rotulo,classe]=TIPOS_LOG[x.tipo]||[x.tipo,"s-neutro"];
    const reserva=(x.localizador?`<strong>${esc(x.localizador)}</strong>`:"")+[x.voucher?`Voucher ${x.voucher}`:"",x.hotel].filter(Boolean).map(v=>`<small>${esc(v)}</small>`).join("")||"—";
    return `<tr><td data-label="Data e hora">${dataHora(x.criado_em)}</td><td data-label="Tipo"><span class="status ${classe}">${rotulo}</span></td><td data-label="Reserva" class="log-reserva">${reserva}</td><td data-label="Detalhe">${esc(x.detalhe)}</td><td data-label="Acionado por">${esc(x.usuario||"—")}</td></tr>`;}).join("")||`<tr><td colspan="5" class="vazio">${vazio}</td></tr>`;
}

// ------------------------------------------------------------ conferência
const RESULTADOS = {ok:["Sem divergência","s-concluida"],corrigido:["Corrigida","s-conferir"],divergente:["Com divergência","s-erro"],erro:["Não conferida","s-erro"]};
const CAMPOS = {check_in:"Check-in",check_out:"Check-out",status:"Status",hospedes:"Hóspedes",valor:"Valor",categoria:"Categoria",observacao:"Observação",anexo_pdf:"Voucher anexado",arrumacao:"Arrumação"};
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
      <td data-label="Localizador"><strong>${esc(x.localizador)}</strong><small>Voucher ${esc(x.voucher)}</small></td>
      <td data-label="Hotel">${esc(x.hotel||"—")}${categoriaInfo(x)}</td>
      <td data-label="Situação no robô">${statusBadge(x.status)}<small>${dataHora(x.atualizado_em)}</small></td>
      <td data-label="Última conferência"><span class="status ${classe}">${rotulo}</span>${u?`<small>${dataHora(u.conferido_em)} · ${esc(u.usuario||"—")}</small><small class="detalhe">${esc(u.detalhe||"")}</small>`:""}</td>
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
