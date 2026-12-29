let currentUser = null;

function esc(v){return String(v ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
async function api(url, options={}) {
  const response=await fetch(url,{headers:{"Content-Type":"application/json"},...options});
  const data=await response.json().catch(()=>({}));
  if(response.status===401 && !url.startsWith("/api/auth/")){showAuthScreen();throw new Error("Sua sessão expirou. Entre novamente.");}
  if(!response.ok){const error=new Error(data.detail||"Não foi possível realizar a operação.");error.status=response.status;throw error;}
  return data;
}
// Confirmação dentro da aplicação, no lugar do confirm() do navegador.
// Devolve uma Promise<boolean>: true no botão de confirmar; false em Cancelar, Esc ou clique fora.
function confirmar({titulo,texto="",ok="Confirmar",cancelar="Cancelar",perigo=false}){
  return new Promise(resolve=>{
    const d=document.createElement("dialog");d.className="dialogo dlg-confirmar";
    d.innerHTML=`<h2></h2><p class="dlg-confirmar-texto"></p><div class="acoes-dialogo"><button type="button" class="btn-secundario" data-r="0"></button><button type="button" data-r="1"></button></div>`;
    d.querySelector("h2").textContent=titulo;d.querySelector("p").textContent=texto;
    const [bNao,bSim]=d.querySelectorAll("button");bNao.textContent=cancelar;bSim.textContent=ok;
    if(perigo)bSim.classList.add("btn-perigo");
    let resposta=false;
    d.addEventListener("click",e=>{const b=e.target.closest("[data-r]");if(b){resposta=b.dataset.r==="1";d.close();}else if(e.target===d)d.close();});
    d.addEventListener("close",()=>{d.remove();resolve(resposta);});
    document.body.appendChild(d);d.showModal();bSim.focus();
  });
}
function toast(message){const el=document.getElementById("toast");el.textContent=message;el.classList.add("show");setTimeout(()=>el.classList.remove("show"),3000);}

// Tema igual ao da Central: data-tema="claro|escuro", guardado em localStorage "tema".
function applyTheme(tema){
  document.documentElement.setAttribute("data-tema",tema==="escuro"?"escuro":"claro");
}
function toggleTheme(){const novo=document.documentElement.getAttribute("data-tema")==="escuro"?"claro":"escuro";localStorage.setItem("tema",novo);applyTheme(novo);if(typeof desenharGraficosCredito==="function"&&!document.getElementById("graficosCredito").classList.contains("hidden"))desenharGraficosCredito();if(typeof desenharGraficosNoshow==="function"&&!document.getElementById("graficosNoshow").classList.contains("hidden"))desenharGraficosNoshow();}

// Celular/tablet: o menu lateral vira barra no topo com o botão ☰ (como na Central).
function toggleMobileMenu(force){
  const sidebar=document.querySelector(".sidebar"),botao=document.getElementById("abre-menu");
  if(!sidebar||!botao)return;
  const aberto=typeof force==="boolean"?force:!sidebar.classList.contains("menu-aberto");
  sidebar.classList.toggle("menu-aberto",aberto);
  botao.setAttribute("aria-expanded",String(aberto));
  botao.textContent=aberto?"✕":"☰";
}
function showTab(id){
  document.querySelectorAll(".panel").forEach(p=>p.classList.toggle("hidden",p.id!==id));
  document.querySelectorAll(".tab").forEach(t=>t.classList.toggle("active",t.dataset.tab===id));
  toggleMobileMenu(false);
  // O painel do robô fica dentro da tela aberta, logo abaixo dos cartões.
  const slot=document.querySelector(`#${id} .progresso-slot`);
  if(slot)slot.appendChild(document.getElementById("progresso"));
  if(id==="users"&&currentUser?.role==="admin")renderUsers().catch(e=>toast(e.message));
  const comRobo=ABAS_ROBO.includes(id);
  if(!comRobo){document.getElementById("progresso").classList.add("hidden");pararAtualizacao();}
  if(id==="coleta")carregarColeta().catch(e=>toast(e.message));
  if(id==="conferencia")carregarConferencia().catch(e=>toast(e.message));
  if(id==="cancelamento")carregarCancelamento().catch(e=>toast(e.message));
  if(id==="log")carregarLog().catch(e=>toast(e.message));
  if(id==="credito")carregarCredito().catch(e=>toast(e.message));
  if(id==="cobrancas")carregarCobrancas().catch(e=>toast(e.message));
  if(id==="relatorioCredito")carregarRelatorioCredito().catch(e=>toast(e.message));
  if(id==="graficosCredito")carregarGraficosCredito().catch(e=>toast(e.message));
  if(id==="noshow")carregarNoshow().catch(e=>toast(e.message));
  if(id==="relatorioNoshow")carregarRelatorioNoshow().catch(e=>toast(e.message));
  if(id==="graficosNoshow")carregarGraficosNoshow().catch(e=>toast(e.message));
}

function showAuthScreen(firstSetup=false){
  currentUser=null;
  document.getElementById("appShell").hidden=true;
  document.getElementById("authScreen").classList.remove("hidden");
  document.getElementById("setupForm").classList.toggle("hidden",!firstSetup);
  document.getElementById("loginForm").classList.toggle("hidden",firstSetup);
  document.getElementById("authTitle").textContent=firstSetup?"Primeiro acesso":"Entrar";
  document.getElementById("authDescription").textContent=firstSetup?"Crie a conta ADMIN para cadastrar os acessos da equipe.":"Use seu usuário e senha.";
  document.getElementById("authError").textContent="";
}
function enterApp(user){
  currentUser=user;
  const isAdmin=user.role==="admin";
  document.getElementById("authScreen").classList.add("hidden");
  document.getElementById("appShell").hidden=false;
  document.querySelectorAll("[data-admin-only]").forEach(el=>el.classList.toggle("role-hidden",!isAdmin));
  document.querySelectorAll("[data-credito-only]").forEach(el=>el.classList.toggle("role-hidden",!user.credito));
  document.getElementById("userName").textContent=user.display_name;
  document.getElementById("userRole").textContent=isAdmin?"Admin":"Operador";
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
  document.getElementById("userList").innerHTML=users.filter(u=>u.role==="operador").map(u=>`<article class="user-row"><div><strong>${esc(u.display_name)}</strong><small>Usuário: ${esc(u.username)}</small></div><div class="acao-botoes"><label class="acesso-credito" title="O Crédito escreve no HITS: libere só a quem cobra."><input type="checkbox" data-credito-username="${esc(u.username)}" ${u.credito?"checked":""}> Crédito</label><button class="danger-button" data-delete-username="${esc(u.username)}" data-delete-name="${esc(u.display_name)}">Excluir acesso</button></div></article>`).join("")||'<p class="muted empty-users">Nenhum acesso de operador cadastrado.</p>';
}
async function liberarCredito(username,liberado){
  try{await api(`/api/admin/users/${encodeURIComponent(username)}/credito`,{method:"PUT",body:JSON.stringify({liberado})});toast(liberado?"Crédito liberado.":"Crédito retirado.");}
  catch(e){toast(e.message);await renderUsers();}
}
async function createAccount(event){
  event.preventDefault();const form=event.currentTarget;const values=Object.fromEntries(new FormData(form));
  try{await api("/api/admin/users",{method:"POST",body:JSON.stringify(values)});form.reset();toast("Acesso criado.");await renderUsers();}
  catch(e){toast(e.message);}
}
async function deleteUser(username,name){
  if(!await confirmar({titulo:`Excluir o acesso de ${name}?`,texto:"A pessoa deixa de entrar na aplicação.",ok:"Excluir",perigo:true}))return;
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
document.getElementById("userList").addEventListener("change",event=>{const c=event.target.closest("[data-credito-username]");if(c)liberarCredito(c.dataset.creditoUsername,c.checked);});
document.addEventListener("keydown",event=>{if(event.key==="Escape")toggleMobileMenu(false);});
document.getElementById("conferenciaFiltros").addEventListener("click",event=>{const b=event.target.closest("[data-filtro]");if(!b)return;conferenciaFiltro=b.dataset.filtro;document.querySelectorAll("#conferenciaFiltros .log-tipo").forEach(x=>x.classList.toggle("active",x===b));renderConferencia();});
document.getElementById("conferenciaBusca").addEventListener("input",()=>renderConferencia());
document.getElementById("conferenciaAbas").addEventListener("click",event=>{const b=event.target.closest("[data-lista]");if(!b)return;conferenciaLista=b.dataset.lista;document.querySelectorAll("#conferenciaAbas [data-lista]").forEach(x=>{x.classList.toggle("active",x===b);x.setAttribute("aria-selected",String(x===b));});selecionadas.clear();renderConferencia();});
document.getElementById("conferenciaTodas").addEventListener("change",event=>{document.querySelectorAll("[data-selecionar]:not(:disabled)").forEach(c=>{c.checked=event.target.checked;c.checked?selecionadas.add(c.dataset.selecionar):selecionadas.delete(c.dataset.selecionar);});atualizarBotaoConferir();});
document.getElementById("conferenciaCorpo").addEventListener("change",event=>{const c=event.target.closest("[data-selecionar]");if(!c)return;c.checked?selecionadas.add(c.dataset.selecionar):selecionadas.delete(c.dataset.selecionar);atualizarBotaoConferir();});
document.getElementById("conferenciaCorpo").addEventListener("click",event=>{
  const b=event.target.closest("[data-conferir]");if(b){conferir([b.dataset.conferir]);return;}
  const d=event.target.closest("[data-detalhes]");if(d){const loc=d.dataset.detalhes;abertas.has(loc)?abertas.delete(loc):abertas.add(loc);renderConferencia();}
});
document.getElementById("logTipos").addEventListener("click",event=>{const b=event.target.closest("[data-tipo]");if(!b)return;logTipo=b.dataset.tipo;document.querySelectorAll(".log-tipo").forEach(x=>x.classList.toggle("active",x===b));carregarLog().catch(e=>toast(e.message));});
document.getElementById("logBusca").addEventListener("input",()=>{clearTimeout(logBuscaTimer);logBuscaTimer=setTimeout(()=>carregarLog().catch(e=>toast(e.message)),300);});
applyTheme(document.documentElement.getAttribute("data-tema"));
initialize();

// ------------------------------------------------------------ coleta
const STATUS = {
  pendente:["Pendente","s-pendente"], aguardando:["Na fila","s-aguardando"], inserindo:["Inserindo…","s-inserindo"],
  concluida:["Concluída","s-concluida"], conferir:["Conferir no HITS","s-conferir"], criada:["Criada sem correção","s-erro"],
  correcao_pendente:["Correção pendente","s-erro"], incerta:["Incerta — verificar no HITS","s-conferir"],
  duplicada:["Já existe no HITS","s-neutro"], bloqueada:["Bloqueada","s-erro"], erro:["Erro","s-erro"],
  nao_reconhecido:["Voucher não reconhecido","s-neutro"],
  cancelamento:["Cancelamento pendente","s-pendente"], cancelada:["Cancelada no HITS","s-neutro"],
  cancelando:["Cancelando…","s-inserindo"]
};
const ETAPAS = ["leitura","criacao","correcao","conferencia"];
const TITULOS_ROBO = {coleta:["Coletando e-mails…","Coleta finalizada","e-mail(s)"], insercao:["Inserindo no HITS…","Inserção finalizada","reserva(s)"], conferencia:["Conferindo no HITS…","Conferência finalizada","reserva(s)"], cancelamento:["Cancelando no HITS…","Cancelamento finalizado","e-mail(s)"], credito:["Coletando o crédito na rede…","Coleta do crédito finalizada","hotel(is)"], credito_hits:["Anotando no HITS…","Anotações do crédito finalizadas","anotação(ões)"], noshow:["Coletando o no show na rede…","Coleta do no show finalizada","hotel(is)"]};
// Os robôs da tela e a aba de cada um (a leitura dos e-mails é um trabalho à parte).
const ROBOS_TELA = [["insercao","Inserção e conferência","coleta"],["conferencia","Conferência","conferencia"],["cancelamento","Cancelamento","cancelamento"],["credito","Crédito","credito"],["noshow","No show","noshow"]];
const ABAS_ROBO = ["coleta","conferencia","cancelamento","credito","noshow"];
const ROBO_DA_ABA = {coleta:"insercao",conferencia:"conferencia",cancelamento:"cancelamento",credito:"credito",noshow:"noshow"};
let robos = {};
let coleta = {robo:{rodando:false}, reservas:[], inseriveis:[], inseriveis_em_lote:[]};
let coletaTimer = null;
let roboAtual = {rodando:false};
let ultimoRodando = {};   // por robô: avisa quando o trabalho dele termina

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
  roboAtual=coleta.robo;robos=coleta.robos||{};
  renderRobos();
  renderColeta();
  agendarAtualizacao();
}
function abaAtual(){return document.querySelector(".panel:not(.hidden)")?.id;}
function algumRodando(){return Object.values(robos).some(r=>r.rodando);}
function agendarAtualizacao(){
  clearTimeout(coletaTimer);
  const aba=abaAtual();
  if(!currentUser||!ABAS_ROBO.includes(aba))return;
  const carregar={coleta:carregarColeta,conferencia:carregarConferencia,cancelamento:carregarCancelamento,credito:carregarCredito,noshow:carregarNoshow}[aba];
  coletaTimer=setTimeout(()=>carregar().catch(()=>agendarAtualizacao()),algumRodando()?1500:10000);
}
// Faixa com os três robôs: o que cada um está fazendo agora.
function situacaoRobo(r){
  if(!r)return ["—","s-neutro"];
  if(r.rodando&&r.parar)return ["Parando…","s-conferir"];
  if(r.rodando&&r.etapa==="aguardando_hits")return ["Esperando a vez no HITS","s-aguardando"];
  if(r.rodando&&r.intervencao)return ["Pausado: precisa de alguém no HITS","s-conferir"];
  if(r.rodando)return [r.total?`Trabalhando · ${r.feitos} de ${r.total}`:"Trabalhando","s-inserindo"];
  if(r.erro)return ["Parou com erro","s-erro"];
  return ["Livre","s-concluida"];
}
function renderRobos(){
  const leitura=robos.leitura;
  document.getElementById("robosStatus").innerHTML=ROBOS_TELA.filter(([nome])=>nome!=="credito"||currentUser?.credito).map(([nome,titulo,aba])=>{
    // Crédito: coleta e anotações no HITS aparecem juntas, mostrando a que estiver trabalhando.
    const r=nome==="credito"&&robos.credito_hits?.rodando?robos.credito_hits:robos[nome];
    const [texto,classe]=situacaoRobo(r);
    return `<a href="#${aba}" class="robo-chip${abaAtual()===aba?" atual":""}" onclick="showTab('${aba}');return false;"><span class="robo-nome">Robô de ${esc(titulo.toLowerCase())}</span><span class="status ${classe}">${esc(texto)}</span></a>`;
  }).join("")+(leitura?.rodando?`<span class="robo-chip leitura"><span class="robo-nome">Leitura dos e-mails</span><span class="status s-inserindo">${esc(leitura.total?`Lendo · ${leitura.feitos} de ${leitura.total}`:"Lendo…")}</span></span>`:"");
}
function pararAtualizacao(){clearTimeout(coletaTimer);coletaTimer=null;}

function renderColeta(){
  const r=coleta.robo, lista=coleta.reservas;
  const conta=fn=>lista.filter(fn).length;
  document.getElementById("qtdPendentes").textContent=conta(x=>coleta.inseriveis_em_lote.includes(x.status)&&!["erro","criada","correcao_pendente"].includes(x.status));
  document.getElementById("qtdProblemas").textContent=conta(x=>["bloqueada","erro","criada","correcao_pendente","nao_reconhecido"].includes(x.status));
  document.getElementById("qtdConferir").textContent=conta(x=>["conferir","incerta"].includes(x.status));
  document.getElementById("qtdConcluidas").textContent=conta(x=>["concluida","duplicada","cancelada"].includes(x.status));
  const u=coleta.ultima_coleta;
  document.getElementById("agendaColeta").innerHTML=textoAgenda(coleta.agenda?.coleta,"Leitura automática dos e-mails")
    +" "+textoAgenda(coleta.agenda?.insercao,"Inserção automática no HITS (novas e paradas no meio)");
  renderControleAutomatico(coleta.agenda);
  document.getElementById("ultimaColeta").textContent=u?`Última coleta em ${dataHora(u.criado_em)} por ${u.usuario||"—"}. ${u.detalhe}`:"Nenhuma coleta feita ainda.";
  const emLote=conta(x=>coleta.inseriveis_em_lote.includes(x.status));
  document.getElementById("btnColetar").disabled=Boolean(robos.leitura?.rodando);
  const btnTodas=document.getElementById("btnInserirTodas");
  btnTodas.disabled=r.rodando||!emLote;
  btnTodas.textContent=emLote?`Inserir ${emLote} pendente(s) no HITS`:"Inserir pendentes no HITS";
  renderProgresso(r);
  const corpo=document.getElementById("reservasCorpo");
  if(!lista.length){corpo.innerHTML=`<tr><td colspan="7" class="vazio">${u?"Nenhuma reserva nova nos e-mails não lidos da última coleta.":"Clique em “Coletar e-mails não lidos” para buscar as reservas."}</td></tr>`;return;}
  corpo.innerHTML=lista.map(x=>{
    const atual=r.rodando&&r.atual?.entry_id===x.entry_id;
    const pode=!r.rodando&&coleta.inseriveis.includes(x.status);
    const rotuloBotao=x.status==="conferir"?"Reconferir":x.status==="incerta"?"Repetir inserção":["erro","criada","correcao_pendente"].includes(x.status)?"Tentar de novo":"Inserir";
    return `<tr class="${atual?"linha-atual":""}">
      <td data-rotulo="Recebido">${dataHora(x.recebido_em)}</td>
      <td data-rotulo="Localizador"><strong>${esc(x.localizador||"—")}</strong>${x.voucher?`<small>Voucher ${esc(x.voucher)}</small>`:""}${x.localizador?"":`<small>${esc(x.assunto||"")}</small>`}</td>
      <td data-rotulo="Hotel">${esc(x.hotel||"—")}${categoriaInfo(x)}</td>
      <td data-rotulo="Período">${dataCurta(x.check_in)} → ${dataCurta(x.check_out)}${x.composicao?`<small>${esc(x.composicao)}</small>`:""}</td>
      <td data-rotulo="Hóspede">${esc(x.hospede||"—")}</td>
      <td data-rotulo="Situação">${statusBadge(x.status)}${x.detalhe?`<small class="detalhe">${esc(x.detalhe)}</small>`:""}</td>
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
  if(ultimoRodando[r.nome]&&!r.rodando)toast(r.erro?`Robô interrompido: ${r.erro}`:(r.resultado||"Concluído."));
  ultimoRodando[r.nome]=r.rodando;
}
async function coletar(){
  try{await api("/api/coleta/iniciar",{method:"POST"});toast("Leitura dos e-mails iniciada.");await recarregarAba();}
  catch(e){toast(e.message);}
}
function recarregarAba(){
  const aba=abaAtual();
  return aba==="cancelamento"?carregarCancelamento():aba==="conferencia"?carregarConferencia():aba==="credito"?carregarCredito():aba==="noshow"?carregarNoshow():carregarColeta();
}
async function inserir(ids){
  const qtd=ids?ids.length:coleta.reservas.filter(x=>coleta.inseriveis_em_lote.includes(x.status)).length;
  const incerta=ids&&ids.length===1&&coleta.reservas.find(x=>x.entry_id===ids[0])?.status==="incerta";
  if(incerta&&!await confirmar({titulo:"Repetir a inserção desta reserva incerta?",texto:"A tentativa anterior parou logo depois do clique que confirma a reserva. ANTES de repetir, confira no HITS (hotel, hóspede e datas) que ela NÃO foi criada: o robô não acha uma reserva criada sem o Localizador do Canal e criaria outra igual.",ok:"Já conferi, não existe no HITS",perigo:true}))return;
  if(!await confirmar({titulo:`Inserir ${qtd} reserva(s) no HITS?`,texto:"O robô vai abrir o HITS neste computador e gravar as reservas. Acompanhe a janela: se precisar de ajuda, ele pausa e espera.",ok:"Inserir"}))return;
  try{const r=await api("/api/coleta/inserir",{method:"POST",body:JSON.stringify({entry_ids:ids})});toast(`Inserção de ${r.quantidade} reserva(s) iniciada.`);await carregarColeta();}
  catch(e){toast(e.message);}
}
async function pararRobo(){
  const aba=abaAtual();
  const nome=aba==="credito"?creditoRoboMostrado:(ROBO_DA_ABA[aba]||"insercao");
  try{await api(`/api/robos/${nome}/parar`,{method:"POST"});await recarregarAba();}
  catch(e){toast(e.message);}
}
document.getElementById("reservasCorpo").addEventListener("click",event=>{const b=event.target.closest("[data-inserir]");if(b)inserir([b.dataset.inserir]);});

// ------------------------------------------------------------ log
const TIPOS_LOG = {insercao:["Inserção","s-concluida"],alteracao:["Alteração","s-conferir"],cancelamento:["Cancelamento","s-erro"],conferencia:["Conferência","s-aguardando"],ocorrencia:["Ocorrência","s-neutro"],coleta:["Coleta","s-pendente"],credito:["Crédito","s-conferir"],noshow:["No show","s-pendente"]};
let logTipo = "";
let logBuscaTimer = null;
async function carregarLog(){
  const params=new URLSearchParams();
  if(logTipo)params.set("tipo",logTipo);
  const busca=document.getElementById("logBusca").value.trim();
  if(busca)params.set("busca",busca);
  const dados=await api(`/api/log?${params}`);
  document.querySelectorAll(".log-tipo[data-tipo]").forEach(b=>{const n=b.querySelector("span");if(n)n.textContent=dados.totais[b.dataset.tipo]??0;});
  const vazio=logTipo==="cancelamento"&&!busca?"Nenhum cancelamento registrado ainda.":"Nenhum registro encontrado.";
  document.getElementById("logCorpo").innerHTML=dados.registros.map(x=>{const [rotulo,classe]=TIPOS_LOG[x.tipo]||[x.tipo,"s-neutro"];
    const reserva=(x.localizador?`<strong>${esc(x.localizador)}</strong>`:"")+[x.voucher?`Voucher ${x.voucher}`:"",x.hotel].filter(Boolean).map(v=>`<small>${esc(v)}</small>`).join("")||"—";
    return `<tr><td data-rotulo="Data e hora">${dataHora(x.criado_em)}</td><td data-rotulo="Tipo"><span class="status ${classe}">${rotulo}</span></td><td data-rotulo="Reserva" class="log-reserva">${reserva}</td><td data-rotulo="Detalhe">${esc(x.detalhe)}${x.restauravel?` <button class="secondary mini" type="button" data-restaurar-hotel="${esc(x.hotel)}" data-restaurar-voucher="${esc(x.voucher)}">Restaurar</button>`:""}</td><td data-rotulo="Acionado por">${esc(x.usuario||"—")}</td></tr>`;}).join("")||`<tr><td colspan="5" class="vazio">${vazio}</td></tr>`;
}

// ------------------------------------------------------------ conferência
const RESULTADOS = {ok:["Sem divergência","s-concluida"],corrigido:["Corrigida","s-conferir"],divergente:["Com divergência","s-erro"],erro:["Não conferida","s-erro"],cancelada:["Cancelada no HITS","s-neutro"]};
const CAMPOS = {check_in:"Check-in",check_out:"Check-out",status:"Status",hospedes:"Hóspedes",valor:"Valor",categoria:"Categoria",observacao:"Observação",anexo_pdf:"Voucher anexado",arrumacao:"Arrumação",promotor:"Promotor",segmento:"Segmento",canal_origem:"Canal de origem"};
const STATUS_CAMPO = {correto:["Correto","s-concluida"],corrigido:["Corrigido","s-conferir"],divergente:["Divergente","s-erro"],nao_aplicavel:["Não conferido","s-neutro"]};
let conferencia = {reservas:[]};
let conferenciaFiltro = "";
// Pedido de 2026-12-10: reservas com o check-in já passado ficam numa aba à parte.
let conferenciaLista = "aberta";
const selecionadas = new Set();
const abertas = new Set();

async function carregarConferencia(){
  conferencia=await api("/api/conferencia");
  roboAtual=conferencia.robo;robos=conferencia.robos||{};
  renderRobos();
  const existentes=new Set(conferencia.reservas.filter(x=>x.conferivel).map(x=>x.localizador));
  [...selecionadas].forEach(l=>{if(!existentes.has(l))selecionadas.delete(l);});
  renderProgresso(conferencia.robo);
  renderConferencia();
  agendarAtualizacao();
}
// Pedido de 2026-12-10: reserva cancelada não conta como "nunca conferida".
function nuncaConferida(x){return !x.ultima_conferencia&&x.status!=="cancelada";}
function filtroConferencia(x){
  const u=x.ultima_conferencia;
  if(conferenciaFiltro==="nunca"&&!nuncaConferida(x))return false;
  if(conferenciaFiltro==="divergente"&&!(u&&["divergente","erro"].includes(u.resultado)))return false;
  if(conferenciaFiltro==="ok"&&!(u&&["ok","corrigido"].includes(u.resultado)))return false;
  const busca=document.getElementById("conferenciaBusca").value.trim().toLowerCase();
  return !busca||[x.localizador,x.voucher,x.hotel].some(v=>String(v||"").toLowerCase().includes(busca));
}
// Trabalhos automáticos (web/agenda.py): intervalo e próxima execução.
function textoAgenda(t,nome){
  if(!t)return "";
  if(t.pausado)return `<span class="agenda-auto desligada">${esc(nome)} pausada</span>`;
  if(!t.intervalo_min)return `<span class="agenda-auto desligada">${esc(nome)} desligada</span>`;
  const cada=t.intervalo_min%60===0?`${t.intervalo_min/60} h`:`${t.intervalo_min} min`;
  const hora=v=>new Date(v).toLocaleTimeString("pt-BR",{hour:"2-digit",minute:"2-digit"});
  const proxima=t.proxima?(new Date(t.proxima)<=new Date()?" · roda assim que o robô ficar livre":` · próxima às ${hora(t.proxima)}`):"";
  const ultima=t.ultima?` · última às ${hora(t.ultima)}${t.resultado&&t.resultado!=="disparado"?` (${esc(t.resultado)})`:""}`:"";
  return `<span class="agenda-auto">${esc(nome)} a cada ${cada}${proxima}${ultima}</span>`;
}
function renderConferencia(){
  document.getElementById("agendaConferencia").innerHTML=textoAgenda(conferencia.agenda?.conferencia,"Conferência automática das reservas nunca conferidas");
  const todas=conferencia.reservas, r=conferencia.robo||{rodando:false};
  const passadas=todas.filter(x=>x.check_in_passado).length;
  document.getElementById("qtdAbaAberta").textContent=todas.length-passadas;
  document.getElementById("qtdAbaPassado").textContent=passadas;
  const lista=todas.filter(x=>Boolean(x.check_in_passado)===(conferenciaLista==="passado"));
  const conta=fn=>lista.filter(fn).length;
  document.getElementById("qtdInseridas").textContent=lista.length;
  document.getElementById("qtdNuncaConferidas").textContent=conta(nuncaConferida);
  document.getElementById("qtdSemDivergencia").textContent=conta(x=>["ok","corrigido"].includes(x.ultima_conferencia?.resultado));
  document.getElementById("qtdDivergentes").textContent=conta(x=>["divergente","erro"].includes(x.ultima_conferencia?.resultado));
  const visiveis=lista.filter(filtroConferencia);
  const corpo=document.getElementById("conferenciaCorpo");
  if(!visiveis.length){corpo.innerHTML=`<tr><td colspan="6" class="vazio">${lista.length?"Nenhuma reserva neste filtro.":conferenciaLista==="passado"?"Nenhuma reserva com o check-in já passado.":todas.length?"Nenhuma reserva em aberto: as demais já passaram do check-in.":"Nenhuma reserva inserida pelo robô ainda."}</td></tr>`;atualizarBotaoConferir();return;}
  corpo.innerHTML=visiveis.map(x=>{
    const u=x.ultima_conferencia, atual=r.rodando&&r.atual?.localizador===x.localizador;
    const pode=x.conferivel&&!r.rodando;
    const motivo=x.conferivel?"":(x.tem_dados?"Só reservas concluídas ou a conferir":"Sem dados do voucher no registro");
    const [rotulo,classe]=u?RESULTADOS[u.resultado]:x.status==="cancelada"?["Cancelada","s-neutro"]:["Nunca conferida","s-neutro"];
    const linhas=[`<tr class="${atual?"linha-atual":""}">
      <td class="col-check"><input type="checkbox" data-selecionar="${esc(x.localizador)}" ${selecionadas.has(x.localizador)?"checked":""} ${pode?"":"disabled"} aria-label="Selecionar ${esc(x.localizador)}" title="${esc(motivo)}"></td>
      <td data-rotulo="Localizador"><strong>${esc(x.localizador)}</strong><small>Voucher ${esc(x.voucher)}</small></td>
      <td data-rotulo="Hotel">${esc(x.hotel||"—")}${categoriaInfo(x)}${x.check_in?`<small>Check-in: ${dataCurta(x.check_in)}</small>`:""}</td>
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
  if(!await confirmar({titulo:`Conferir ${localizadores.length} reserva(s) no HITS?`,texto:"O robô vai abrir o HITS neste computador e ler cada reserva. Se o voucher não estiver anexado e houver o PDF guardado, ele anexa de novo.",ok:"Conferir"}))return;
  try{const r=await api("/api/conferencia/iniciar",{method:"POST",body:JSON.stringify({localizadores})});selecionadas.clear();toast(`Conferência de ${r.quantidade} reserva(s) iniciada.`);await carregarConferencia();}
  catch(e){toast(e.message);}
}

// ------------------------------------------------------------ cancelamento
let cancelamento = {robo:{rodando:false}, cancelamentos:[], cancelaveis:[], cancelaveis_em_lote:[]};
async function carregarCancelamento(){
  cancelamento=await api("/api/cancelamento");
  roboAtual=cancelamento.robo;robos=cancelamento.robos||{};
  renderRobos();
  renderCancelamento();
  agendarAtualizacao();
}
function renderCancelamento(){
  const r=cancelamento.robo, lista=cancelamento.cancelamentos, u=cancelamento.ultima_coleta;
  const conta=fn=>lista.filter(fn).length;
  document.getElementById("qtdCancelPendentes").textContent=conta(x=>["cancelamento","cancelando"].includes(x.status));
  document.getElementById("qtdCancelProblemas").textContent=conta(x=>["bloqueada","erro","incerta","nao_reconhecido"].includes(x.status));
  document.getElementById("qtdCancelFeitos").textContent=conta(x=>x.status==="cancelada");
  document.getElementById("agendaCancelamento").innerHTML=textoAgenda(cancelamento.agenda?.cancelamento,"Cancelamento automático dos avisos do portal");
  document.getElementById("ultimaColetaCancelamento").textContent=u?`Última leitura dos e-mails em ${dataHora(u.criado_em)} por ${u.usuario||"—"}.`:"";
  document.getElementById("btnColetarCancelamento").disabled=Boolean(robos.leitura?.rodando);
  const emLote=conta(x=>cancelamento.cancelaveis_em_lote.includes(x.status));
  const botao=document.getElementById("btnCancelarTodos");
  botao.disabled=r.rodando||!emLote;
  botao.textContent=emLote?`Cancelar ${emLote} pendente(s) no HITS`:"Cancelar pendentes no HITS";
  renderProgresso(r);
  const corpo=document.getElementById("cancelamentoCorpo");
  if(!lista.length){corpo.innerHTML=`<tr><td colspan="6" class="vazio">Nenhum aviso de cancelamento nos e-mails não lidos${u?" da última coleta":""}.</td></tr>`;return;}
  corpo.innerHTML=lista.map(x=>{
    const atual=r.rodando&&r.atual?.entry_id===x.entry_id;
    const pode=!r.rodando&&cancelamento.cancelaveis.includes(x.status);
    return `<tr class="${atual?"linha-atual":""}">
      <td data-rotulo="Recebido">${dataHora(x.recebido_em)}</td>
      <td data-rotulo="Localizador"><strong>${esc(x.localizador||"—")}</strong>${x.voucher?`<small>Voucher ${esc(x.voucher)}</small>`:""}${x.localizador?"":`<small>${esc(x.assunto||"")}</small>`}</td>
      <td data-rotulo="Hotel">${esc(x.hotel||"—")}</td>
      <td data-rotulo="Período">${dataCurta(x.check_in)} → ${dataCurta(x.check_out)}</td>
      <td data-rotulo="Situação">${statusBadge(x.status)}${x.detalhe?`<small class="detalhe">${esc(x.detalhe)}</small>`:""}</td>
      <td class="acao">${pode?`<button class="secondary mini" type="button" data-cancelar="${esc(x.entry_id)}">${x.status==="erro"?"Tentar de novo":"Cancelar no HITS"}</button>`:""}</td>
    </tr>`;}).join("");
}
async function cancelarNoHits(ids){
  const qtd=ids?ids.length:cancelamento.cancelamentos.filter(x=>cancelamento.cancelaveis_em_lote.includes(x.status)).length;
  if(!await confirmar({titulo:`Cancelar ${qtd} reserva(s) no HITS?`,texto:"O robô vai abrir o HITS neste computador, achar cada reserva pelo localizador, conferir hotel, check-in e status e cancelar a reserva toda. Isso não tem volta.",ok:"Cancelar no HITS",cancelar:"Voltar",perigo:true}))return;
  try{const r=await api("/api/cancelamento/iniciar",{method:"POST",body:JSON.stringify({entry_ids:ids})});toast(`Cancelamento de ${r.quantidade} reserva(s) iniciado.`);await carregarCancelamento();}
  catch(e){toast(e.message);}
}
document.getElementById("cancelamentoCorpo").addEventListener("click",event=>{const b=event.target.closest("[data-cancelar]");if(b)cancelarNoHits([b.dataset.cancelar]);});

// Pedido de 2026-12-10: pausar a leitura e a inserção automáticas e, ao
// retomar, escolher de quanto em quanto tempo rodam (seta ao lado do botão).
const OPCOES_TEMPO = [5,10,15,30,60];
let agendaAtual = null;
function automaticoPausado(a){return Boolean(a?.coleta?.pausado&&a?.insercao?.pausado);}
function renderControleAutomatico(a){
  agendaAtual=a||agendaAtual;
  const b=document.getElementById("btnAutomatico"),seta=document.getElementById("btnTempoAutomatico");
  if(!agendaAtual){b.disabled=seta.disabled=true;return;}
  b.disabled=seta.disabled=false;
  const pausado=automaticoPausado(agendaAtual);
  b.innerHTML=pausado?"&#9654; Retomar automático":"&#10073;&#10073; Pausar automático";
  b.classList.toggle("pausado",pausado);
  const atual=agendaAtual.coleta?.intervalo_min;
  document.getElementById("menuTempoAutomatico").innerHTML=
    `<div class="menu-tempo-titulo">${pausado?"Retomar a cada":"Rodar a cada"}</div>`
    +OPCOES_TEMPO.map(m=>`<button type="button" role="menuitemradio" aria-checked="${!pausado&&m===atual}" data-minutos="${m}">${m<60?`${m} min`:"1 hora"}${!pausado&&m===atual?" ✓":""}</button>`).join("");
}
async function alternarAutomatico(){
  const pausado=automaticoPausado(agendaAtual);
  try{
    const r=await api(`/api/agenda/${pausado?"retomar":"pausar"}`,{method:"POST",body:JSON.stringify({})});
    renderControleAutomatico(r.agenda);
    toast(pausado?`Automático retomado: a cada ${r.agenda.coleta.intervalo_min} min.`:"Automático pausado. O que já estava rodando termina normalmente.");
    await recarregarAba();
  }catch(e){toast(e.message);}
}
async function definirTempoAutomatico(minutos){
  fecharMenuTempo();
  try{
    const r=await api("/api/agenda/retomar",{method:"POST",body:JSON.stringify({minutos})});
    renderControleAutomatico(r.agenda);
    toast(`Automático rodando a cada ${minutos<60?`${minutos} min`:"1 hora"}.`);
    await recarregarAba();
  }catch(e){toast(e.message);}
}
function abrirMenuTempo(event){
  event.stopPropagation();
  const menu=document.getElementById("menuTempoAutomatico"),seta=document.getElementById("btnTempoAutomatico");
  const abrir=menu.classList.contains("hidden");
  menu.classList.toggle("hidden",!abrir);seta.setAttribute("aria-expanded",String(abrir));
  if(abrir)menu.querySelector("button")?.focus();
}
function fecharMenuTempo(){
  document.getElementById("menuTempoAutomatico").classList.add("hidden");
  document.getElementById("btnTempoAutomatico").setAttribute("aria-expanded","false");
}
document.getElementById("menuTempoAutomatico").addEventListener("click",event=>{const b=event.target.closest("[data-minutos]");if(b)definirTempoAutomatico(Number(b.dataset.minutos));});
document.addEventListener("click",event=>{if(!event.target.closest("#controleAutomatico"))fecharMenuTempo();});
document.addEventListener("keydown",event=>{if(event.key==="Escape")fecharMenuTempo();});

// ------------------------------------------------------------ crédito
// Pedido de 2026-12-15 (docs/credito.md): reservas chegando sem o crédito lançado.
const SITUACAO_CREDITO = {sem_credito:["Sem crédito","s-erro"],parcial:["Parcial","s-pendente"],paga:["Paga","s-concluida"]};
const HITS_MARCA = {anotar:["Na fila para o HITS","s-aguardando"],anotando:["Anotando no HITS…","s-inserindo"],anotado:["anotado","s-concluida"],
  remover:["Na fila para tirar do HITS","s-aguardando"],removendo:["Tirando do HITS…","s-inserindo"],removido:["tirado do HITS","s-neutro"],
  descartada:["Só no sistema (não vai ao HITS)","s-neutro"],erro:["Não foi ao HITS","s-erro"]};
const OPCOES_DIAS = [3,7,15,30,45,60];
let credito = {robo:{rodando:false}, robo_hits:{rodando:false}, reservas:[], dias:{padrao:15,maximo:60,cobrar_agora:3}};
let creditoAba = "agora";
let creditoRoboMostrado = "credito";

function brl(v){return Number(v||0).toLocaleString("pt-BR",{style:"currency",currency:"BRL"});}
async function carregarCredito(){
  credito=await api("/api/credito");
  robos=credito.robos||{};
  // O painel mostra as anotações enquanto elas rodam (ou se foram as últimas); senão, a coleta.
  const hits=credito.robo_hits, col=credito.robo;
  const mostrar=hits.rodando||(!col.rodando&&hits.concluido_em&&(!col.concluido_em||hits.concluido_em>col.concluido_em))?hits:col;
  creditoRoboMostrado=mostrar.nome||"credito";
  roboAtual=mostrar;
  renderRobos();
  renderProgresso(mostrar);
  renderCredito();
  agendarAtualizacao();
}
function preencherSelect(id,valores,rotuloVazio){
  const sel=document.getElementById(id),atual=sel.value;
  sel.innerHTML=`<option value="">${rotuloVazio}</option>`+valores.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join("");
  if(valores.includes(atual))sel.value=atual;
}
function filtroCreditoAba(x,aba){
  // Com o filtro de check-in preenchido, vale o período escolhido no lugar dos próximos 3 dias.
  if(aba==="agora")return periodoCreditoEscolhido()?x.situacao!=="paga"&&!x.cobrada&&x.check_in>=hojeIso():x.cobrar_agora;
  if(aba==="invalido")return Boolean(x.cartao_invalido);
  if(aba==="todas")return true;
  return x.situacao===aba;
}
function filtroCredito(x){
  const hotel=document.getElementById("creditoHotel").value;
  const empresa=document.getElementById("creditoEmpresa").value.trim().toLowerCase();
  const de=document.getElementById("creditoDe").value,ate=document.getElementById("creditoAte").value;
  const busca=document.getElementById("creditoBusca").value.trim().toLowerCase();
  if(hotel&&x.hotel!==hotel)return false;
  if(empresa&&!String(x.empresa||"").toLowerCase().includes(empresa))return false;
  if(de&&(!x.check_in||x.check_in<de))return false;
  if(ate&&(!x.check_in||x.check_in>ate))return false;
  return !busca||[x.hospede,x.voucher,x.localizador].some(v=>String(v||"").toLowerCase().includes(busca));
}
function marcaCredito(m,rotulo){
  if(!m)return "";
  const [texto,classe]=HITS_MARCA[m.hits]||[m.hits,"s-neutro"];
  return `<div class="marca-credito"><strong>${esc(rotulo)}</strong> · ${esc(m.usuario)} · ${dataHora(m.marcada_em)}<br><span class="status ${classe}">${esc(texto)}</span>${m.hits==="erro"&&m.hits_detalhe?`<small class="detalhe">${esc(m.hits_detalhe)}</small>`:""}${m.hits==="erro"?` <button class="secondary mini" type="button" data-repetir="${m.id}">Tentar de novo</button>`:""}</div>`;
}
function periodoCreditoEscolhido(){return Boolean(document.getElementById("creditoDe").value||document.getElementById("creditoAte").value);}
function renderCredito(){
  const todas=credito.reservas, rc=credito.robo, rh=credito.robo_hits;
  const sel=document.getElementById("creditoDias");
  if(!sel.options.length){sel.innerHTML=OPCOES_DIAS.filter(d=>d<=credito.dias.maximo).map(d=>`<option value="${d}">${d} dias</option>`).join("");sel.value=String(credito.dias.padrao);}
  document.getElementById("btnColetarCredito").disabled=Boolean(rc.rodando);
  const a=credito.agenda?.credito;
  document.getElementById("agendaCredito").innerHTML=!a?"":a.hora?`<span class="agenda-auto">Coleta automática todo dia às ${esc(a.hora)}${a.ultima?` · última em ${dataHora(a.ultima)}`:""}</span>`:`<span class="agenda-auto desligada">Coleta só pelo botão "Coletar agora"</span>`;
  const u=credito.ultima_coleta;
  document.getElementById("creditoUltimaColeta").textContent=u?`Última coleta em ${dataHora(u.concluida_em)} por ${u.usuario||"—"}: ${u.resumo||""}`:"Nenhuma coleta feita ainda.";
  const falhas=Object.keys(u?.falhas||{});
  const caixa=document.getElementById("creditoFalhas");
  caixa.classList.toggle("hidden",!falhas.length);
  caixa.innerHTML=falhas.length?`<strong>${falhas.length} hotel(is) ficaram de fora da última coleta</strong> (o HITS não respondeu, mesmo tentando de novo): ${falhas.map(esc).join(", ")}. As reservas deles podem estar desatualizadas. <button class="secondary mini" type="button" onclick="refazerCredito()" ${rc.rodando?"disabled":""}>Refazer só esses hotéis</button>`:"";
  const pend=document.getElementById("creditoPendentes");
  const parado=credito.anotar_hits&&credito.pendentes_hits&&!rh.rodando;
  pend.classList.toggle("hidden",!parado);
  pend.innerHTML=parado?`${credito.pendentes_hits} anotação(ões) esperando para ir ao HITS${rh.erro?` (o robô parou: ${esc(rh.erro)})`:""}. <button class="secondary mini" type="button" onclick="anotarPendentesCredito()">Anotar pendentes no HITS</button>`:"";
  preencherSelect("creditoHotel",[...new Set(todas.map(x=>x.hotel))].sort(),"Todos");
  document.getElementById("creditoEmpresas").innerHTML=[...new Set(todas.map(x=>x.empresa).filter(Boolean))].sort().map(v=>`<option value="${esc(v)}">`).join("");
  const filtradas=todas.filter(filtroCredito);
  document.querySelectorAll("#creditoAbas [data-aba]").forEach(b=>{b.querySelector("span").textContent=filtradas.filter(x=>filtroCreditoAba(x,b.dataset.aba)).length;});
  const visiveis=filtradas.filter(x=>filtroCreditoAba(x,creditoAba));
  const corpo=document.getElementById("creditoCorpo");
  if(!visiveis.length){corpo.innerHTML=`<tr><td colspan="7" class="vazio">${!u?"Clique em “Coletar agora” para buscar as reservas no HITS.":creditoAba==="agora"?(periodoCreditoEscolhido()?"Nada a cobrar no período de check-in escolhido.":`Nada a cobrar com check-in nos próximos ${credito.dias.cobrar_agora} dias. Para ver outras datas, preencha “Check-in de / até”.`):"Nenhuma reserva nesta lista."}</td></tr>`;return;}
  const atual=rh.rodando?rh.atual?.localizador:null;
  corpo.innerHTML=visiveis.map(x=>{
    const [st,cs]=SITUACAO_CREDITO[x.situacao]||[x.situacao,"s-neutro"];
    const ocupada=[x.cobrada,x.cartao_invalido].some(m=>m&&["anotando","removendo"].includes(m.hits));
    const aCobrar=x.situacao!=="paga";
    const botoes=[];
    if(x.cobrada)botoes.push(`<button class="secondary mini" type="button" data-desfazer="cobrado" ${ocupada?"disabled":""}>Desfazer</button>`);
    else{
      const dica=aCobrar?"":` title="Já veio com crédito na coleta: marque se foi cobrada, para entrar no relatório de cobranças"`;
      botoes.push(`<button class="${aCobrar?"":"secondary "}mini" type="button" data-marcar="cobrado" ${ocupada?"disabled":""}${dica}>Já cobrei</button>`);
      botoes.push(`<button class="secondary mini" type="button" data-marcar="cobrado" data-recepcao="1" ${ocupada?"disabled":""}${dica}>Cobrado pela recepção</button>`);
    }
    if(x.cartao_invalido)botoes.push(`<button class="secondary mini" type="button" data-desfazer="cartao_invalido" ${ocupada?"disabled":""}>Desfazer cartão inválido</button>`);
    else if(aCobrar&&!x.cobrada)botoes.push(`<button class="danger-button mini" type="button" data-marcar="cartao_invalido" ${ocupada?"disabled":""}>Cartão inválido</button>`);
    const conf=x.conferencia?`<a href="#conferencia" class="tag-conferencia" data-conferencia="${esc(x.conferencia.localizador)}" title="${esc(x.conferencia.detalhe||"Diferença aberta na conferência")}">conferência</a>`:"";
    const desfeita=x.desfeita?`<small>Desfeita por ${esc(x.desfeita.usuario)}: <span class="status ${(HITS_MARCA[x.desfeita.hits]||[])[1]||"s-neutro"}">${esc((HITS_MARCA[x.desfeita.hits]||[x.desfeita.hits])[0])}</span></small>`:"";
    return `<tr class="${x.cartao_invalido?"linha-invalido":""} ${atual===x.voucher?"linha-atual":""}" data-hotel="${esc(x.hotel)}" data-voucher="${esc(x.voucher)}">
      <td data-rotulo="Check-in"><strong>${dataCurta(x.check_in)}</strong><small>até ${dataCurta(x.check_out)}</small></td>
      <td data-rotulo="Hotel">${esc(x.hotel)}</td>
      <td data-rotulo="Reserva"><strong>${esc(x.hospede||"—")}</strong><small>Voucher ${esc(x.voucher)}${x.localizador?` · ${esc(x.localizador)}`:""}</small>${x.canal?`<small>${esc(x.canal)}</small>`:""}${conf}</td>
      <td data-rotulo="Empresa">${esc(x.empresa||"—")}</td>
      <td data-rotulo="Crédito"><span class="status ${cs}">${st}</span><small>${x.situacao==="parcial"?`${brl(x.valor_pago)} de ${brl(x.valor)}`:brl(x.valor)}</small></td>
      <td data-rotulo="Cobrança">${marcaCredito(x.cartao_invalido,"Cartão inválido")}${marcaCredito(x.cobrada,x.cobrada?.recepcao?"Cobrado pela recepção":"Cobrado")}${desfeita}${!x.cobrada&&!x.cartao_invalido&&!desfeita?"—":""}</td>
      <td class="acao"><div class="acao-botoes">${botoes.join("")}</div></td>
    </tr>`;}).join("");
}
async function coletarCredito(){
  const dias=Number(document.getElementById("creditoDias").value)||credito.dias.padrao;
  try{const r=await api("/api/credito/coletar",{method:"POST",body:JSON.stringify({dias})});toast(`Coleta do crédito iniciada: ${r.hoteis} hotel(is), check-in nos próximos ${dias} dias.`);await carregarCredito();}
  catch(e){toast(e.message);}
}
async function refazerCredito(){
  try{const r=await api("/api/credito/refazer",{method:"POST"});toast(`Refazendo ${r.hoteis} hotel(is).`);await carregarCredito();}
  catch(e){toast(e.message);}
}
async function anotarPendentesCredito(){
  try{await api("/api/credito/anotar",{method:"POST"});toast("Anotações enviadas ao HITS.");await carregarCredito();}
  catch(e){toast(e.message);}
}
async function marcarCredito(hotel,voucher,tipo,desfazer,recepcao=false){
  const x=credito.reservas.find(r=>r.hotel===hotel&&r.voucher===voucher)||{};
  if(tipo==="cartao_invalido"&&!desfazer&&!await confirmar({titulo:"Marcar cartão inválido?",texto:`O robô vai acrescentar “CARTÃO INVÁLIDO - data - seu nome” na Observação Recepção da reserva ${voucher} (${x.hospede||hotel}) no HITS. A linha fica vermelha para a equipe.`,ok:"Marcar cartão inválido",perigo:true}))return;
  if(desfazer&&!await confirmar({titulo:"Desfazer a marca?",texto:"Se a linha já foi anotada no HITS, o robô tira essa linha da Observação Recepção (o resto da observação fica como está).",ok:"Desfazer"}))return;
  try{
    await api(`/api/credito/${desfazer?"desfazer":"marcar"}`,{method:"POST",body:JSON.stringify({hotel,voucher,tipo,recepcao})});
    toast(desfazer?"Marca desfeita.":recepcao?"Marcada como cobrada pela recepção.":tipo==="cobrado"&&x.situacao==="paga"?"Marcada como cobrada: entra no relatório de cobranças.":tipo==="cobrado"?"Marcada como cobrada. Anotando no HITS…":"Cartão inválido marcado. Anotando no HITS…");
    await carregarCredito();
  }catch(e){toast(e.message);await carregarCredito().catch(()=>{});}
}
async function repetirMarcaCredito(id){
  try{await api(`/api/credito/marcas/${id}/repetir`,{method:"POST"});toast("Tentando de novo no HITS.");await carregarCredito();}
  catch(e){toast(e.message);}
}
document.getElementById("creditoAbas").addEventListener("click",event=>{const b=event.target.closest("[data-aba]");if(!b)return;creditoAba=b.dataset.aba;document.querySelectorAll("#creditoAbas [data-aba]").forEach(x=>{x.classList.toggle("active",x===b);x.setAttribute("aria-selected",String(x===b));});renderCredito();});
["creditoHotel","creditoEmpresa","creditoDe","creditoAte","creditoBusca"].forEach(id=>document.getElementById(id).addEventListener("input",()=>renderCredito()));
document.getElementById("creditoCorpo").addEventListener("click",event=>{
  const linha=event.target.closest("tr[data-voucher]");
  const conf=event.target.closest("[data-conferencia]");
  if(conf){event.preventDefault();document.getElementById("conferenciaBusca").value=conf.dataset.conferencia;showTab("conferencia");return;}
  const rep=event.target.closest("[data-repetir]");if(rep){repetirMarcaCredito(rep.dataset.repetir);return;}
  const m=event.target.closest("[data-marcar]");if(m&&linha){marcarCredito(linha.dataset.hotel,linha.dataset.voucher,m.dataset.marcar,false,Boolean(m.dataset.recepcao));return;}
  const d=event.target.closest("[data-desfazer]");if(d&&linha)marcarCredito(linha.dataset.hotel,linha.dataset.voucher,d.dataset.desfazer,true);
});

// ------------------------------------------------------------ cobranças
let cobrancas = {cobrancas:[],por_pessoa:[],total:{quantidade:0,valor:0}};
function hojeIso(){const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;}
async function carregarCobrancas(){
  const campo=document.getElementById("cobrancasDia");
  if(!campo.value)campo.value=hojeIso();
  cobrancas=await api(`/api/credito/cobrancas?dia=${encodeURIComponent(campo.value)}`);
  document.getElementById("cobrancasPessoas").innerHTML=cobrancas.por_pessoa.map(p=>`<div class="cartao"><div class="rotulo">${esc(p.usuario)}</div><div class="valor">${p.quantidade}</div><div class="detalhe">${brl(p.valor)}</div></div>`).join("")
    +`<div class="cartao ok"><div class="rotulo">Total do dia</div><div class="valor">${cobrancas.total.quantidade}</div><div class="detalhe">${brl(cobrancas.total.valor)}</div></div>`;
  document.getElementById("cobrancasCorpo").innerHTML=cobrancas.cobrancas.map(c=>{const [t,cl]=HITS_MARCA[c.hits]||[c.hits,"s-neutro"];return `<tr>
    <td data-rotulo="Hora">${new Date(c.marcada_em).toLocaleTimeString("pt-BR",{hour:"2-digit",minute:"2-digit"})}</td>
    <td data-rotulo="Quem cobrou">${c.recepcao?`Recepção <small>marcado por ${esc(c.usuario)}</small>`:esc(c.usuario)}</td>
    <td data-rotulo="Hotel">${esc(c.hotel)}</td>
    <td data-rotulo="Reserva"><strong>${esc(c.hospede||"—")}</strong><small>Voucher ${esc(c.voucher)}${c.empresa?` · ${esc(c.empresa)}`:""}</small></td>
    <td data-rotulo="Check-in">${dataCurta(c.check_in)}</td>
    <td data-rotulo="Valor">${brl(c.valor)}${c.situacao==="parcial"?`<small><span class="status s-pendente">Parcial</span></small>`:""}</td>
    <td data-rotulo="No HITS"><span class="status ${cl}">${esc(t)}</span></td></tr>`;}).join("")||`<tr><td colspan="7" class="vazio">Ninguém marcou “Já cobrei” neste dia.</td></tr>`;
}
function linhasCobrancas(){
  const valor=v=>Number(v||0).toFixed(2).replace(".",",");
  return [["Hora","Quem cobrou","Hotel","Hóspede","Voucher","Empresa","Check-in","Valor","Observação"],
    ...cobrancas.cobrancas.map(c=>[new Date(c.marcada_em).toLocaleTimeString("pt-BR",{hour:"2-digit",minute:"2-digit"}),c.recepcao?`Recepção (marcado por ${c.usuario})`:c.usuario,c.hotel,c.hospede||"",c.voucher,c.empresa||"",dataCurta(c.check_in),valor(c.valor),c.situacao==="parcial"?"PARCIAL":""]),
    [],["Quem cobrou","Reservas","Valor"],
    ...cobrancas.por_pessoa.map(p=>[p.usuario,String(p.quantidade),valor(p.valor)]),
    ["Total",String(cobrancas.total.quantidade),valor(cobrancas.total.valor)]];
}
function baixar(nome,tipo,conteudo){
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([conteudo],{type:tipo}));a.download=nome;
  document.body.appendChild(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove();},1000);
}
async function baixarPdf(url,nome,botao){
  botao.disabled=true;
  try{
    const r=await fetch(url);
    if(r.status===401){showAuthScreen();throw new Error("Sua sessão expirou. Entre novamente.");}
    if(!r.ok)throw new Error((await r.json().catch(()=>({}))).detail||"Não foi possível gerar o PDF.");
    baixar(nome,"application/pdf",await r.blob());
  }catch(e){toast(e.message);}
  finally{botao.disabled=false;}
}
function diaArquivo(dia){return `${dia.slice(8,10)}_${dia.slice(5,7)}`;}
// PDF no modelo da equipe: cobradas (VALIDO) e cartões inválidos do dia.
function baixarPdfDia(){
  const dia=document.getElementById("cobrancasDia").value||hojeIso();
  return baixarPdf(`/api/credito/cobrancas/pdf?dia=${encodeURIComponent(dia)}`,`COBRANÇAS - ${diaArquivo(dia)}.pdf`,document.getElementById("btnPdfDia"));
}
// Reservas com check-in no período: todas, cobradas ou não cobradas.
function baixarPdfSituacao(){
  const {de,ate}=periodoRelatorio(),quais=document.getElementById("situacaoQuais");
  if(!de||!ate){toast("Escolha o período (de/até).");return;}
  if(ate<de){toast("A data final é antes da inicial.");return;}
  const nome=`CRÉDITO - ${quais.selectedOptions[0].textContent.toUpperCase()} - ${diaArquivo(de)} a ${diaArquivo(ate)}.pdf`;
  return baixarPdf(`/api/credito/relatorio/situacao?de=${encodeURIComponent(de)}&ate=${encodeURIComponent(ate)}&quais=${quais.value}`,nome,document.getElementById("btnPdfSituacao"));
}
function exportarCobrancas(formato){
  const dia=document.getElementById("cobrancasDia").value||hojeIso();
  if(formato==="pdf"){window.print();return;}   // "Salvar como PDF" na janela de impressão
  const linhas=linhasCobrancas();
  if(formato==="excel"){   // CSV com ";" e BOM: o Excel abre com acentos e colunas certas
    const csv=linhas.map(l=>l.map(v=>`"${String(v).replace(/"/g,'""')}"`).join(";")).join("\r\n");
    baixar(`cobrancas-${dia}.csv`,"text/csv;charset=utf-8",String.fromCharCode(0xFEFF)+csv);return;
  }
  const tabela=linhas.map(l=>l.length?`<tr>${l.map(v=>`<td>${esc(v)}</td>`).join("")}</tr>`:`<tr><td>&nbsp;</td></tr>`).join("");
  baixar(`cobrancas-${dia}.doc`,"application/msword",`<html><head><meta charset="utf-8"></head><body><h1>Cobranças de ${dataCurta(dia)}/${dia.slice(0,4)}</h1><table border="1" cellspacing="0" cellpadding="4">${tabela}</table></body></html>`);
}
document.getElementById("cobrancasDia").addEventListener("change",()=>carregarCobrancas().catch(e=>toast(e.message)));

// ------------------------------------------------- relatório mensal do crédito
let relatorioGuardados=[];
function mesBr(mes){return `${mes.slice(5,7)}/${mes.slice(0,4)}`;}
function pct(v){return v==null?"—":`${(v*100).toFixed(1).replace(".",",")}%`;}
function periodoRelatorio(){
  return {de:document.getElementById("relatorioDe").value,ate:document.getElementById("relatorioAte").value};
}
async function carregarRelatorioCredito(){
  const p=periodoRelatorio();
  const r=await api(`/api/credito/relatorio${p.de&&p.ate?`?de=${encodeURIComponent(p.de)}&ate=${encodeURIComponent(p.ate)}`:""}`);
  document.getElementById("relatorioDe").value=r.inicio;
  document.getElementById("relatorioAte").value=r.fim;
  document.getElementById("relatorioMes").value=r.mes||"";
  relatorioGuardados=r.guardados;
  const t=r.totais;
  const cartao=(rotulo,valor,detalhe,classe="")=>`<div class="cartao ${classe}"><div class="rotulo">${rotulo}</div><div class="valor">${valor}</div>${detalhe?`<div class="detalhe">${detalhe}</div>`:""}</div>`;
  const de=n=>t.identificadas?pct(n/t.identificadas)+" das identificadas":"";
  document.getElementById("relatorioCartoes").innerHTML=
    cartao("Identificadas",t.identificadas,"sem crédito ou parcial")
    +cartao("Cobradas ou pagas antes do check-in",t.antes_do_check_in,de(t.antes_do_check_in),"ok")
    +cartao("Cobradas (equipe ou recepção)",t.cobradas,de(t.cobradas))
    +cartao("Pagas no HITS",t.pagas,de(t.pagas))
    +cartao("Cartão inválido",t.invalidas,de(t.invalidas),t.invalidas?"falha":"")
    +cartao("Não cobradas",t.nao_cobradas,de(t.nao_cobradas))
    +(t.cobradas_tarde?cartao("Cobradas após o check-in",t.cobradas_tarde,""):"")
    +(t.sairam?cartao("Saíram da lista",t.sairam,"canceladas, faturadas…; fora da conta"):"");
  const c=r.totais_cobranca;
  const doTotal=n=>c.cobradas?pct(n/c.cobradas)+" das cobradas":"";
  document.getElementById("relatorioCartoesCobranca").innerHTML=
    cartao("Cobradas pela equipe",c.cobradas,brl(c.valor)+" em reservas","ok")
    +cartao("Antes do check-in",c.antes,doTotal(c.antes))
    +cartao("Depois do check-in",c.depois,doTotal(c.depois))
    +cartao("Cobradas pela recepção",r.totais_recepcao.reservas,[r.totais_recepcao.marcadas?`${r.totais_recepcao.marcadas} marcada(s) na lista`:"",r.totais_recepcao.valor?brl(r.totais_recepcao.valor):""].filter(Boolean).join(" · ")||"marcadas na lista ou lançadas aqui embaixo")
    +cartao("Total cobradas",c.cobradas+r.totais_recepcao.reservas,"equipe + recepção","ok")
    +cartao("Cartões inválidos marcados",c.invalidas,"",c.invalidas?"falha":"");
  const selHotel=document.getElementById("recepcaoHotel"),escolhido=selHotel.value;
  selHotel.innerHTML=`<option value="">—</option>`+r.hoteis_rede.map(h=>`<option>${esc(h)}</option>`).join("");
  selHotel.value=escolhido;
  const dia=document.getElementById("recepcaoDia");
  dia.max=hojeIso();
  if(!dia.value)dia.value=hojeIso();
  document.getElementById("recepcaoLista").innerHTML=r.recepcao.map(x=>`<tr>
    <td data-rotulo="Dia">${dataCurta(x.dia)}</td>
    <td data-rotulo="Hotel">${esc(x.hotel||"—")}</td>
    <td data-rotulo="Reservas">${x.quantidade}</td>
    <td data-rotulo="Valor">${x.valor==null?"—":brl(x.valor)}</td>
    <td data-rotulo="Observação">${esc(x.observacao||"")}</td>
    <td data-rotulo="Lançado por">${esc(x.usuario)} <small class="peq">${dataHora(x.lancada_em)}</small></td>
    <td class="acao"><button class="secondary mini" type="button" data-apagar-recepcao="${x.id}">Apagar</button></td></tr>`).join("")
    ||`<tr><td colspan="7" class="peq">Nenhuma cobrança da recepção lançada no período.</td></tr>`;
  document.getElementById("relatorioEquipe").innerHTML=r.equipe.map(e=>`<tr>
    <td data-rotulo="Membro">${esc(e.usuario)}</td>
    <td data-rotulo="Cobradas">${e.cobradas}</td>
    <td data-rotulo="Antes do check-in">${e.antes}</td>
    <td data-rotulo="Depois do check-in">${e.depois}</td>
    <td data-rotulo="Cartão inválido">${e.invalidas}</td>
    <td data-rotulo="Valor das reservas cobradas">${brl(e.valor)}</td></tr>`).join("")
    ||`<tr><td colspan="6" class="peq">Ninguém marcou cobrança no período.</td></tr>`;
  document.getElementById("relatorioCobrancaDias").innerHTML=r.por_cobranca.map(d=>`<tr class="${d.cobradas||d.invalidas||d.recepcao?"":"sem-reserva"}">
    <td data-rotulo="Dia">${dataCurta(d.dia)}</td>
    <td data-rotulo="Cobradas pela equipe">${d.cobradas}</td>
    <td data-rotulo="Antes do check-in">${d.antes}</td>
    <td data-rotulo="Depois do check-in">${d.depois}</td>
    <td data-rotulo="Recepção">${d.recepcao}</td>
    <td data-rotulo="Cartão inválido">${d.invalidas}</td>
    <td data-rotulo="Valor (equipe)">${brl(d.valor)}</td></tr>`).join("");
  const g=r.guardado;
  const periodo=r.mes?mesBr(r.mes):`${dataCurta(r.inicio)}/${r.inicio.slice(0,4)} a ${dataCurta(r.fim)}/${r.fim.slice(0,4)}`;
  document.getElementById("relatorioGuardado").textContent=!r.mes
    ?`Período ${periodo}. "Extrair relatório" baixa o Excel com os números de agora.`
    :g?`Relatório de ${periodo} guardado em ${dataHora(g.gerado_em)} por ${g.usuario||"—"} (lista abaixo). "Extrair relatório" baixa com os números de agora.`
    :`O relatório de ${periodo} ainda não foi guardado: sai sozinho no dia ${r.dia_entrega} do mês seguinte, ou pelo botão "Guardar o mês". "Extrair relatório" baixa com os números de agora.`;
  document.getElementById("relatorioDias").innerHTML=r.dias.map(d=>`<tr class="${d.identificadas||d.sairam?"":"sem-reserva"}">
    <td data-rotulo="Check-in">${dataCurta(d.dia)}</td>
    <td data-rotulo="Identificadas">${d.identificadas}</td>
    <td data-rotulo="Cobradas">${d.cobradas}</td>
    <td data-rotulo="Pagas no HITS">${d.pagas}</td>
    <td data-rotulo="Cobradas após o check-in">${d.cobradas_tarde}</td>
    <td data-rotulo="Cartão inválido">${d.invalidas}</td>
    <td data-rotulo="Não cobradas">${d.nao_cobradas}</td>
    <td data-rotulo="% antes do check-in">${pct(d.taxa)}</td></tr>`).join("");
  document.getElementById("relatorioLista").innerHTML=r.guardados.map(x=>`<li><a href="/api/credito/relatorio/arquivo?mes=${encodeURIComponent(x.mes)}">Crédito ${mesBr(x.mes)}</a>
    <small>gerado em ${dataHora(x.gerado_em)} por ${esc(x.usuario||"—")} · ${x.totais.antes_do_check_in} de ${x.totais.identificadas} antes do check-in (${pct(x.totais.taxa)}) · ${x.totais.invalidas} cartão(ões) inválido(s)</small></li>`).join("")
    ||`<li class="peq">Nenhum relatório guardado ainda.</li>`;
}
// ------------------------------------------------------------ tela Gráficos do crédito
// Desenho em SVG na largura real da tela (o texto não encolhe), em tons do laranja da
// aplicação (--g-forte, --g-claro, --p-1..5 em style.css, claro e escuro). Cada barra,
// coluna e fatia tem <title>: passar o mouse mostra o número.
let graficosResposta=null;
function gNice(m){const p=Math.pow(10,Math.floor(Math.log10(Math.max(1,m))));return [1,1.2,1.5,2,2.5,3,4,5,6,8,10].map(f=>f*p).find(v=>v>=m)||m;}
function gTicks(max,passos){passos=passos||(Number.isInteger(max)&&max<=5?max:5);return Array.from({length:passos+1},(_,i)=>max*i/passos);}
function gNum(v){return Number(v).toLocaleString("pt-BR",{maximumFractionDigits:1});}
const gRegua=document.createElement("canvas").getContext("2d");
function gMedir(texto,fonte="12px Montserrat"){gRegua.font=fonte;return gRegua.measureText(String(texto)).width;}
// Corta o texto (com …) até caber em `largura` pixels.
function gCaber(texto,largura,fonte){texto=String(texto);if(gMedir(texto,fonte)<=largura)return texto;
  while(texto.length>1&&gMedir(texto+"…",fonte)>largura)texto=texto.slice(0,-1);return texto+"…";}
// Barras deitadas. dados=[{rotulo, valor, fundo?, dica}]: "fundo" desenha uma barra clara atrás
// (o total) e o valor fica por cima, escuro (a parte).
function gBarrasH(dados,{largura,max,fmt=gNum,fmtEixo=gNum}){
  // Espaço do rótulo (esquerda) e do número (direita) pelo tamanho do texto, cabendo na largura.
  const FONTE="italic 12px Montserrat";
  const rot=Math.min(largura*0.36,Math.max(...dados.map(d=>gMedir(d.rotulo,FONTE)))+12);
  const dir=Math.min(largura*0.3,Math.max(...dados.map(d=>gMedir(fmt(d.valor,d),"11px Montserrat")))+10),linha=dados.length>14?20:28,barra=dados.length>14?11:15,topo=6,base=24;
  const L=largura,A=topo+dados.length*linha+base,w=L-rot-dir;
  const teto=gNice(max??Math.max(1,...dados.map(d=>Math.max(d.valor,d.fundo||0))));
  const x=v=>rot+(v/teto)*w;
  const passos=w<200?2:w<330?4:(Number.isInteger(teto)&&teto<=5&&teto>1?teto:5);
  const grade=gTicks(teto,passos).map(v=>`<line class="g2-grade" x1="${x(v)}" x2="${x(v)}" y1="${topo}" y2="${A-base}"/><text class="g2-eixo" x="${x(v)}" y="${A-6}" text-anchor="middle">${fmtEixo(v)}</text>`).join("");
  const barras=dados.map((d,i)=>{const y=topo+i*linha+(linha-barra)/2;
    return `<g><title>${esc(d.dica||`${d.rotulo}: ${fmt(d.valor)}`)}</title>`
      +`<text class="g2-rotulo" x="${rot-8}" y="${y+barra/2+4}" text-anchor="end">${esc(gCaber(d.rotulo,rot-12,FONTE))}</text>`
      +(d.fundo!=null?`<rect class="g2-claro" x="${rot}" y="${y}" width="${Math.max(0,x(d.fundo)-rot)}" height="${barra}" rx="2"/>`:"")
      +`<rect class="g2-forte" x="${rot}" y="${y+(d.fundo!=null?barra*0.2:0)}" width="${Math.max(d.valor?2:0,x(d.valor)-rot)}" height="${d.fundo!=null?barra*0.6:barra}" rx="2"/>`
      +`<text class="g2-valor" x="${x(Math.max(d.valor,d.fundo||0))+5}" y="${y+barra/2+4}">${fmt(d.valor,d)}</text>`
      +`<rect x="0" y="${topo+i*linha}" width="${L}" height="${linha}" fill="transparent"/></g>`;}).join("");
  return `<svg class="g2-svg" viewBox="0 0 ${L} ${A}" width="${L}" height="${A}" role="img">${grade}<line class="g2-base" x1="${rot}" x2="${rot}" y1="${topo}" y2="${A-base}"/>${barras}</svg>`;
}
// Colunas (empilhadas quando há duas séries). dados=[{rotulo, valores:[...], dica}]
function gColunas(dados,{largura,altura=250,series=[]}){
  const esq=40,dir=8,topo=18,n=dados.length,banda=(largura-esq-dir)/Math.max(1,n),deitar=banda<44;
  const base=deitar?52:24,A=altura,h=A-topo-base;
  const teto=gNice(Math.max(1,...dados.map(d=>d.valores.reduce((a,b)=>a+b,0))));
  const y=v=>topo+h-(v/teto)*h,lc=Math.max(3,Math.min(46,banda*0.62));
  const grade=gTicks(teto).map(v=>`<line class="g2-grade" x1="${esq}" x2="${largura-dir}" y1="${y(v)}" y2="${y(v)}"/><text class="g2-eixo" x="${esq-6}" y="${y(v)+4}" text-anchor="end">${gNum(v)}</text>`).join("");
  const cada=deitar?Math.max(1,Math.ceil(16/banda)):1;
  const cols=dados.map((d,i)=>{const cx=esq+banda*i+banda/2;let acc=0;
    const total=d.valores.reduce((a,b)=>a+b,0);
    const partes=d.valores.map((v,s)=>{const y0=y(acc),y1=y(acc+v);acc+=v;return v?`<rect class="${s?"g2-claro":"g2-forte"}" x="${cx-lc/2}" y="${y1}" width="${lc}" height="${Math.max(0,y0-y1)}" rx="${s===d.valores.length-1||!d.valores[s+1]?2:0}"/>`:"";}).join("");
    const rotulo=i%cada?"":deitar?`<text class="g2-eixo" transform="translate(${cx+3},${A-base+10}) rotate(-45)" text-anchor="end">${esc(d.rotulo)}</text>`:`<text class="g2-eixo" x="${cx}" y="${A-6}" text-anchor="middle">${esc(d.rotulo)}</text>`;
    const num=!deitar&&total?`<text class="g2-valor" x="${cx}" y="${y(total)-5}" text-anchor="middle">${gNum(total)}</text>`:"";
    return `<g><title>${esc(d.dica||`${d.rotulo}: ${series.length>1?d.valores.map((v,s)=>`${series[s]} ${v}`).join(", "):total}`)}</title>${partes}${num}${rotulo}<rect x="${cx-banda/2}" y="${topo}" width="${banda}" height="${h}" fill="transparent"/></g>`;}).join("");
  return `<svg class="g2-svg" viewBox="0 0 ${largura} ${A}" width="${largura}" height="${A}" role="img">${grade}<line class="g2-base" x1="${esq}" x2="${largura-dir}" y1="${y(0)}" y2="${y(0)}"/>${cols}</svg>`;
}
// Pizza com rótulo (nome e %) fora de cada fatia de 3% ou mais; a legenda embaixo traz todas.
function gPizza(dados,{largura}){
  const total=dados.reduce((a,d)=>a+d.valor,0);
  if(!total)return `<p class="peq g2-vazio">Nenhuma reserva no período.</p>`;
  const L=Math.min(largura,460),A=Math.min(300,Math.max(220,L*0.62)),r=Math.min(A*0.36,L*0.24),cx=L/2,cy=A/2;
  let ang=-Math.PI/2;
  const fatias=dados.map((d,i)=>{if(!d.valor)return "";const a=d.valor/total*Math.PI*2,a0=ang,a1=ang+a;ang=a1;
    const p=(t,rr=r)=>[cx+rr*Math.cos(t),cy+rr*Math.sin(t)];
    const [x0,y0]=p(a0),[x1,y1]=p(a1),meio=(a0+a1)/2;
    const forma=a>=Math.PI*2-1e-6?`<circle class="g2-p${i+1}" cx="${cx}" cy="${cy}" r="${r}"/>`:`<path class="g2-p${i+1}" d="M${cx},${cy} L${x0},${y0} A${r},${r} 0 ${a>Math.PI?1:0} 1 ${x1},${y1} Z"/>`;
    const [lx,ly]=p(meio,r+16),lado=Math.cos(meio)>=0?"start":"end",pc=d.valor/total;
    const rotulo=pc>=0.03?`<text class="g2-rotulo-p" x="${lx}" y="${ly}" text-anchor="${lado}">${esc(d.rotulo)}<tspan x="${lx}" dy="13">${pct(pc)}</tspan></text>`:"";
    return `<g><title>${esc(d.rotulo)}: ${gNum(d.valor)} (${pct(pc)})</title>${forma}${rotulo}</g>`;}).join("");
  const legenda=`<div class="g2-legenda">${dados.map((d,i)=>`<span><i class="g2-p${i+1}"></i>${esc(d.rotulo)} <strong>${gNum(d.valor)}</strong></span>`).join("")}</div>`;
  return `<svg class="g2-svg" viewBox="0 0 ${L} ${A}" width="${L}" height="${A}" role="img">${fatias}</svg>${legenda}`;
}
// Cores também dentro do SVG (atributo style lido das variáveis), para nunca sair preto.
function gCoresSvg(raiz){
  const escuro=document.documentElement.getAttribute("data-tema")==="escuro";
  const reserva=escuro?{"--g-forte":"#FF7733","--g-claro":"#6B2E12","--p-1":"#FFC4A0","--p-2":"#FF7733","--p-3":"#D9561A","--p-4":"#9A3A10","--p-5":"#5A2309","--texto-suave":"#A89A8F","--laranja-texto":"#FF9C66","--borda":"#3D3129"}
    :{"--g-forte":"#C2410C","--g-claro":"#FFD2B5","--p-1":"#9A3412","--p-2":"#DC561B","--p-3":"#FF8A4C","--p-4":"#FFB98F","--p-5":"#FFD6BD","--texto-suave":"#6E6157","--laranja-texto":"#B8430D","--borda":"#E3D8CE"};
  const css=getComputedStyle(document.documentElement),v=n=>css.getPropertyValue(n).trim()||reserva[n];
  const mapa={".g2-forte":v("--g-forte"),".g2-claro":v("--g-claro"),".g2-eixo":v("--texto-suave"),".g2-rotulo":v("--texto-suave"),
    ".g2-rotulo-p":v("--texto-suave"),".g2-valor":v("--laranja-texto"),".g2-p1":v("--p-1"),".g2-p2":v("--p-2"),".g2-p3":v("--p-3"),".g2-p4":v("--p-4"),".g2-p5":v("--p-5")};
  for(const [sel,cor] of Object.entries(mapa))if(cor)raiz.querySelectorAll(`svg ${sel}`).forEach(el=>el.setAttribute("fill",cor));
  const borda=v("--borda");if(borda)raiz.querySelectorAll("svg .g2-grade").forEach(el=>el.setAttribute("stroke",borda));
}
function gLegenda(series){return `<div class="g2-legenda">${series.map((s,i)=>`<span><i class="${i?"g2-claro":"g2-forte"}"></i>${esc(s)}</span>`).join("")}</div>`;}
function gBloco(id,titulo,nota,largo=false){return `<section class="g2-bloco${largo?" largo":""}"><h3>${titulo}</h3>${nota?`<p class="g2-nota">${nota}</p>`:""}<div class="g2-area" id="${id}"></div></section>`;}
function periodoGraficos(){return {de:document.getElementById("graficosDe").value,ate:document.getElementById("graficosAte").value};}
function mesGraficos(mes){
  const [a,m]=mes.split("-").map(Number),fim=new Date(a,m,0).getDate();
  document.getElementById("graficosDe").value=`${mes}-01`;
  document.getElementById("graficosAte").value=`${mes}-${String(fim).padStart(2,"0")}`;
}
async function carregarGraficosCredito(){
  if(!document.getElementById("graficosDe").value){const mes=hojeIso().slice(0,7);document.getElementById("graficosMes").value=mes;mesGraficos(mes);}
  const {de,ate}=periodoGraficos();
  if(!de||!ate||ate<de){toast("Escolha o período (de/até).");return;}
  graficosResposta=await api(`/api/credito/relatorio?de=${encodeURIComponent(de)}&ate=${encodeURIComponent(ate)}`);
  desenharGraficosCredito();
}
function desenharGraficosCredito(){
  const r=graficosResposta,painel=document.getElementById("painelGraficos");
  if(!r)return;
  if(!r.graficos){painel.innerHTML=`<p class="peq">Os gráficos aparecem depois que o servidor for reiniciado.</p>`;return;}
  const g=r.graficos,ind=g.indicadores,t=r.totais;
  const tile=(rotulo,valor,detalhe="")=>`<div class="g2-tile"><span class="g2-tile-rotulo">${rotulo}</span><strong>${valor}</strong>${detalhe?`<small>${detalhe}</small>`:""}</div>`;
  const periodo=`${dataCurta(r.inicio)}/${r.inicio.slice(0,4)} a ${dataCurta(r.fim)}/${r.fim.slice(0,4)}`;
  painel.innerHTML=`<p class="g2-periodo">Check-in e cobranças de ${periodo}</p>
    <div class="g2-tiles">${tile("Entraram para cobrar",gNum(ind.identificadas),"sem crédito ou parcial")}${tile("Cobradas ou pagas antes do check-in",pct(ind.taxa))}${tile("Cobranças feitas",gNum(ind.cobrancas),"equipe + recepção")}${tile("Valor garantido",brl(ind.valor_garantido))}</div>
    <div class="g2-grade-blocos">
      ${gBloco("g2Canal","Por canal de venda","cobradas ou pagas antes do check-in, sobre as que entraram para cobrar")}
      ${gBloco("g2Semana","Cobranças por dia da semana","")}
      ${gBloco("g2Pizza","O que aconteceu com as reservas","reservas com check-in no período")}
      <section class="g2-bloco"><h3>Indicadores</h3><div class="g2-indicadores">
        ${tile("Valor ainda sem cobrança",brl(ind.valor_sem_cobranca),"não cobradas e cartão inválido")}
        ${tile("Antecedência média",ind.antecedencia_media==null?"—":`${gNum(ind.antecedencia_media)} dia(s)`,"da cobrança da equipe ao check-in")}
        ${tile("Dia com mais cobranças",ind.dia_mais_cobrancas?dataCurta(ind.dia_mais_cobrancas):"—")}
        ${tile("Cobradas pela recepção",gNum(ind.recepcao_marcadas+ind.recepcao_lancadas),`${ind.recepcao_marcadas} marcada(s) · ${ind.recepcao_lancadas} lançada(s) · ${brl(ind.valor_recepcao)}`)}
        ${tile("Cartões inválidos marcados",gNum(ind.invalidas))}
      </div></section>
      ${gBloco("g2Dia","Cobranças por dia","pelo dia em que a cobrança foi feita",true)}
      ${gBloco("g2Hotel","Por hotel","% cobradas ou pagas antes do check-in, do maior para o menor")}
      ${gBloco("g2Antecedencia","Dias entre a cobrança e o check-in","cobranças da equipe e da recepção")}
      ${gBloco("g2Valor","Valor das reservas, pelo resultado","",true)}
    </div>`;
  const larg=id=>document.getElementById(id).clientWidth||320;
  const SERIES=["Equipe","Recepção"];
  const canal=g.por_canal;
  document.getElementById("g2Canal").innerHTML=canal.length?gLegenda(["Cobradas ou pagas antes do check-in","Entraram para cobrar"])
    +gBarrasH(canal.map(c=>({rotulo:c.canal,valor:c.antes,fundo:c.entraram,dica:`${c.canal}: ${c.antes} de ${c.entraram} (${pct(c.taxa)})`})),{largura:larg("g2Canal"),fmt:(v,d)=>`${v} de ${d.fundo}`}):`<p class="peq g2-vazio">Nenhuma reserva no período.</p>`;
  document.getElementById("g2Semana").innerHTML=gLegenda(SERIES)+gColunas(g.dia_semana.map(d=>({rotulo:d.dia.slice(0,3),valores:[d.equipe,d.recepcao]})),{largura:larg("g2Semana"),series:SERIES});
  document.getElementById("g2Pizza").innerHTML=gPizza([
    {rotulo:"Cobradas",valor:t.cobradas},{rotulo:"Pagas no HITS",valor:t.pagas},{rotulo:"Cobradas após o check-in",valor:t.cobradas_tarde},
    {rotulo:"Cartão inválido",valor:t.invalidas},{rotulo:"Não cobradas",valor:t.nao_cobradas}],{largura:larg("g2Pizza")});
  document.getElementById("g2Dia").innerHTML=gLegenda(SERIES)+gColunas(g.por_dia.map(d=>({rotulo:dataCurta(d.dia),valores:[d.equipe,d.recepcao]})),{largura:larg("g2Dia"),altura:260,series:SERIES});
  const hoteis=[...g.por_hotel].filter(h=>h.identificadas).sort((a,b)=>(b.taxa??-1)-(a.taxa??-1)||a.hotel.localeCompare(b.hotel));
  document.getElementById("g2Hotel").innerHTML=hoteis.length?gBarrasH(hoteis.map(h=>({rotulo:h.curto||h.hotel.replace(/^Tri Hotel (& )?/,""),valor:h.taxa||0,dica:`${h.hotel}: ${h.antes} de ${h.identificadas} (${pct(h.taxa)})`})),
    {largura:larg("g2Hotel"),max:1,fmt:v=>pct(v).replace(",0%","%"),fmtEixo:v=>`${Math.round(v*100)}%`}):`<p class="peq g2-vazio">Nenhuma reserva no período.</p>`;
  document.getElementById("g2Antecedencia").innerHTML=gColunas(g.antecedencia.map(a=>({rotulo:a.rotulo.replace(" do check-in","").replace(" antes","").replace(" ou mais","+").replace("No dia","No dia"),valores:[a.reservas],dica:`${a.rotulo}: ${a.reservas}`})),{largura:larg("g2Antecedencia")});
  document.getElementById("g2Valor").innerHTML=gBarrasH(g.valor_por_resultado.map(v=>({rotulo:v.rotulo,valor:v.valor})),
    {largura:larg("g2Valor"),fmt:v=>brl(v),fmtEixo:v=>v>=1e6?`${gNum(v/1e6)} mi`:v>=1e3?`${gNum(v/1e3)} mil`:gNum(v)});
  gCoresSvg(painel);
}
document.getElementById("graficosMes").addEventListener("change",e=>{if(!e.target.value)return;mesGraficos(e.target.value);carregarGraficosCredito().catch(err=>toast(err.message));});
["graficosDe","graficosAte"].forEach(id=>document.getElementById(id).addEventListener("change",()=>{document.getElementById("graficosMes").value="";carregarGraficosCredito().catch(err=>toast(err.message));}));
let graficosRedesenho=0;
window.addEventListener("resize",()=>{clearTimeout(graficosRedesenho);graficosRedesenho=setTimeout(()=>{if(!document.getElementById("graficosCredito").classList.contains("hidden"))desenharGraficosCredito();},150);});
function baixarRelatorioCredito(modelo){
  const {de,ate}=periodoRelatorio();
  if(!de||!ate){toast("Escolha o período (de/até).");return;}
  if(ate<de){toast("A data final é antes da inicial.");return;}
  window.location.href=`/api/credito/relatorio/extrair?de=${encodeURIComponent(de)}&ate=${encodeURIComponent(ate)}${modelo?"&modelo=true":""}`;
}
async function gerarRelatorioCredito(){
  const mes=document.getElementById("relatorioMes").value;
  if(!mes){toast("Para guardar, escolha um mês inteiro no campo Mês.");return;}
  const ja=relatorioGuardados.find(x=>x.mes===mes);
  if(ja&&!await confirmar({titulo:`Substituir o relatório de ${mesBr(mes)}?`,texto:`O guardado em ${dataHora(ja.gerado_em)} por ${ja.usuario||"—"} dá lugar a um novo, com os números de agora.`,ok:"Substituir"}))return;
  try{
    await api("/api/credito/relatorio/gerar",{method:"POST",body:JSON.stringify({mes})});
    toast(`Relatório de ${mesBr(mes)} gerado e guardado.`);
    await carregarRelatorioCredito();
  }catch(e){toast(e.message);}
}
function hojeIso(){const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;}
document.getElementById("recepcaoForm").addEventListener("submit",async e=>{
  e.preventDefault();
  const campo=id=>document.getElementById(id);
  const quantidade=Number(campo("recepcaoQtd").value);
  if(!Number.isInteger(quantidade)||quantidade<1){toast("Informe quantas reservas a recepção cobrou.");return;}
  const valor=campo("recepcaoValor").value;
  const corpo={dia:campo("recepcaoDia").value,hotel:campo("recepcaoHotel").value||null,quantidade,
    valor:valor===""?null:Number(valor),observacao:campo("recepcaoObs").value||null};
  const botao=e.submitter||e.target.querySelector("button[type=submit]");
  botao.disabled=true;
  try{
    await api("/api/credito/recepcao",{method:"POST",body:JSON.stringify(corpo)});
    toast(`Lançado: ${quantidade} reserva(s) cobradas pela recepção em ${dataCurta(corpo.dia)}.`);
    campo("recepcaoQtd").value="";campo("recepcaoValor").value="";campo("recepcaoObs").value="";
    const {de,ate}=periodoRelatorio();
    if(de&&ate&&(corpo.dia<de||corpo.dia>ate))toast(`Lançado em ${dataCurta(corpo.dia)}, fora do período mostrado.`);
    await carregarRelatorioCredito();
  }catch(err){toast(err.message);}
  finally{botao.disabled=false;}
});
document.getElementById("recepcaoLista").addEventListener("click",async e=>{
  const b=e.target.closest("[data-apagar-recepcao]");if(!b)return;
  const linha=b.closest("tr");
  if(!await confirmar({titulo:"Apagar este lançamento da recepção?",texto:`${linha.cells[2].textContent} reserva(s) em ${linha.cells[0].textContent}${linha.cells[1].textContent!=="—"?" — "+linha.cells[1].textContent:""}. Sai dos relatórios extraídos daqui em diante.`,ok:"Apagar",perigo:true}))return;
  try{
    await api(`/api/credito/recepcao/${encodeURIComponent(b.dataset.apagarRecepcao)}`,{method:"DELETE"});
    toast("Lançamento apagado.");
    await carregarRelatorioCredito();
  }catch(err){toast(err.message);}
});
document.getElementById("relatorioMes").addEventListener("change",e=>{
  const mes=e.target.value;if(!mes)return;
  const [a,m]=mes.split("-").map(Number);
  document.getElementById("relatorioDe").value=`${mes}-01`;
  document.getElementById("relatorioAte").value=`${mes}-${String(new Date(a,m,0).getDate()).padStart(2,"0")}`;
  carregarRelatorioCredito().catch(e=>toast(e.message));
});
for(const id of ["relatorioDe","relatorioAte"])document.getElementById(id).addEventListener("change",()=>{
  const {de,ate}=periodoRelatorio();
  if(de&&ate&&ate>=de)carregarRelatorioCredito().catch(e=>toast(e.message));
});

// ------------------------------------------------------------ no show
// Pedido de 2026-12-29 (docs/noshow.md): check-in vencido e a reserva ainda Confirmada no HITS.
const SITUACAO_NOSHOW = {pendente:["Para marcar","s-pendente"],cobrada:["Cobrada no show","s-concluida"],cancelada:["Cancelada","s-erro"],aguardando:["Aguardando retorno","s-aguardando"]};
let noshowDados = {robo:{rodando:false}, reservas:[], dias:{padrao:7,maximo:7}};
let noshowAba = "pendente";
async function carregarNoshow(){
  noshowDados=await api("/api/noshow");
  robos=noshowDados.robos||{};roboAtual=noshowDados.robo;
  renderRobos();
  renderProgresso(noshowDados.robo);
  renderNoshow();
  agendarAtualizacao();
}
function filtroNoshowAba(x,aba){
  if(aba==="removidas")return x.removida;
  if(x.removida)return false;
  if(aba==="todas")return true;
  if(aba==="saiu")return x.situacao==="pendente"&&Boolean(x.saiu_em);
  if(aba==="pendente")return x.situacao==="pendente"&&!x.saiu_em;
  return x.situacao===aba;
}
function filtroNoshow(x){
  const hotel=document.getElementById("noshowHotel").value;
  const agencia=document.getElementById("noshowAgencia").value.trim().toLowerCase();
  const origem=document.getElementById("noshowOrigem").value;
  const busca=document.getElementById("noshowBusca").value.trim().toLowerCase();
  if(hotel&&x.hotel!==hotel)return false;
  if(agencia&&![x.agencia,x.empresa,x.canal].some(v=>String(v||"").toLowerCase().includes(agencia)))return false;
  if(origem==="recepcao"&&!x.recepcao)return false;
  if(origem==="agencia"&&x.recepcao)return false;
  return !busca||[x.hospede,x.voucher,x.localizador].some(v=>String(v||"").toLowerCase().includes(busca));
}
function renderNoshow(){
  const todas=noshowDados.reservas, r=noshowDados.robo;
  const sel=document.getElementById("noshowDias");
  if(!sel.options.length){sel.innerHTML=Array.from({length:noshowDados.dias.maximo},(_,i)=>i+1).map(d=>`<option value="${d}">${d} dia${d>1?"s":""}</option>`).join("");sel.value=String(noshowDados.dias.padrao);}
  document.getElementById("btnColetarNoshow").disabled=Boolean(r.rodando);
  const u=noshowDados.ultima_coleta;
  document.getElementById("noshowUltimaColeta").textContent=u?`Última coleta em ${dataHora(u.concluida_em)} por ${u.usuario||"—"}: ${u.resumo||""}`:"Nenhuma coleta feita ainda.";
  const falhas=Object.keys(u?.falhas||{});
  const caixa=document.getElementById("noshowFalhas");
  caixa.classList.toggle("hidden",!falhas.length);
  caixa.innerHTML=falhas.length?`<strong>${falhas.length} hotel(is) ficaram de fora da última coleta</strong> (o HITS não respondeu, mesmo tentando de novo): ${falhas.map(esc).join(", ")}. <button class="secondary mini" type="button" onclick="refazerNoshow()" ${r.rodando?"disabled":""}>Refazer só esses hotéis</button>`:"";
  const parciais=todas.filter(x=>x.parcial&&filtroNoshowAba(x,"pendente"));
  const avisoQ=document.getElementById("noshowParciais");
  avisoQ.classList.toggle("hidden",!parciais.length);
  avisoQ.innerHTML=parciais.length?`<strong>${parciais.length} reserva(s) com mais de um quarto em que só parte ficou para no show</strong> (os outros quartos foram cancelados, hospedados…): ${parciais.map(x=>`${esc(x.voucher)} (${x.quartos_noshow} de ${x.quartos})`).join(", ")}. Confira no HITS quais quartos cobrar.`:"";
  preencherSelect("noshowHotel",[...new Set(todas.map(x=>x.hotel))].sort(),"Todos");
  document.getElementById("noshowAgencias").innerHTML=[...new Set(todas.map(x=>x.agencia).filter(Boolean))].sort().map(v=>`<option value="${esc(v)}">`).join("");
  const filtradas=todas.filter(filtroNoshow);
  document.querySelectorAll("#noshowAbas [data-aba]").forEach(b=>{b.querySelector("span").textContent=filtradas.filter(x=>filtroNoshowAba(x,b.dataset.aba)).length;});
  const visiveis=filtradas.filter(x=>filtroNoshowAba(x,noshowAba));
  const corpo=document.getElementById("noshowCorpo");
  if(!visiveis.length){corpo.innerHTML=`<tr><td colspan="7" class="vazio">${!u?"Clique em “Coletar agora” para buscar as reservas no HITS.":noshowAba==="pendente"?"Nenhuma reserva para marcar.":"Nenhuma reserva nesta lista."}</td></tr>`;return;}
  corpo.innerHTML=visiveis.map(x=>{
    const [st,cs]=SITUACAO_NOSHOW[x.situacao]||[x.situacao,"s-neutro"];
    const botoes=x.removida?[`<button class="secondary mini" type="button" data-restaurar="1">Restaurar</button>`]
      :["cobrada","cancelada","aguardando"].filter(s=>s!==x.situacao).map(s=>`<button class="${s==="cobrada"?"":"secondary "}mini" type="button" data-noshow="${s}">${s==="cobrada"?"Cobrada no show":s==="cancelada"?"Cancelada":"Aguardando retorno"}</button>`);
    if(!x.removida&&x.situacao!=="pendente")botoes.push(`<button class="secondary mini" type="button" data-noshow="pendente">Desfazer</button>`);
    if(!x.removida)botoes.push(`<button class="btn-lixeira mini" type="button" data-remover="1" title="Remover da lista" aria-label="Remover a reserva ${esc(x.voucher)} da lista">${ICONE_LIXEIRA}</button>`);
    const remocao=x.removida?`<small class="detalhe">Removida por ${esc(x.removida_por||"—")} em ${dataHora(x.removida_em)}${x.motivo_remocao?` — ${esc(x.motivo_remocao)}`:""}</small>`:"";
    const quem=x.marcada_por?`<small>${esc(x.marcada_por)} · ${dataHora(x.marcada_em)}</small>`:"";
    const obs=x.observacao?`<small class="detalhe">${esc(x.observacao)}</small>`:"";
    const saiu=x.saiu_em?`<small title="Visto pela coleta em ${dataHora(x.saiu_em)}">No HITS agora: ${esc(x.status_hits||"—")}</small>`:"";
    return `<tr data-hotel="${esc(x.hotel)}" data-voucher="${esc(x.voucher)}">
      <td data-rotulo="Check-in"><strong>${dataCurta(x.check_in)}</strong><small>até ${dataCurta(x.check_out)}</small></td>
      <td data-rotulo="Hotel">${esc(x.hotel)}</td>
      <td data-rotulo="Reserva"><strong>${esc(x.hospede||"—")}</strong><small>Voucher ${esc(x.voucher)}${x.localizador?` · ${esc(x.localizador)}`:""}</small>${x.canal?`<small>${esc(x.canal)}</small>`:""}${x.parcial?`<span class="status s-conferir" title="A reserva tem ${x.quartos} quartos; só ${x.quartos_noshow} continua(m) Confirmado(s). Os outros: ${esc(x.outros_quartos||"—")}.">&#9888; Só ${x.quartos_noshow} de ${x.quartos} quartos no show</span><small>Outros quartos: ${esc(x.outros_quartos||"—")}</small>`:""}</td>
      <td data-rotulo="Agência / empresa">${x.recepcao?`<strong>Recepção</strong>${x.empresa&&x.empresa!==x.agencia?`<small>${esc(x.empresa)}</small>`:""}`:esc(x.agencia)}</td>
      <td data-rotulo="Valor">${brl(x.valor)}</td>
      <td data-rotulo="Situação"><span class="status ${cs}">${st}</span>${quem}${obs}${saiu}${remocao}</td>
      <td class="acao"><div class="acao-botoes">${botoes.join("")}</div></td>
    </tr>`;}).join("");
}
function pedirObservacao(titulo,texto,{rotulo="Observação (opcional)",ok="Confirmar",perigo=false}={}){
  return new Promise(resolve=>{
    const d=document.createElement("dialog");d.className="dialogo dlg-confirmar";
    d.innerHTML=`<h2></h2><p class="dlg-confirmar-texto"></p><div class="campo"><label for="noshowObs"></label><input id="noshowObs" type="text" maxlength="300"></div><div class="acoes-dialogo"><button type="button" class="btn-secundario" data-r="0">Cancelar</button><button type="button" data-r="1"></button></div>`;
    d.querySelector("h2").textContent=titulo;d.querySelector("p").textContent=texto;d.querySelector("label").textContent=rotulo;
    const bOk=d.querySelector('[data-r="1"]');bOk.textContent=ok;if(perigo)bOk.classList.add("btn-perigo");
    const campo=d.querySelector("input");let resposta=null;
    d.addEventListener("click",e=>{const b=e.target.closest("[data-r]");if(b){resposta=b.dataset.r==="1"?campo.value:null;d.close();}else if(e.target===d)d.close();});
    campo.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();resposta=campo.value;d.close();}});
    d.addEventListener("close",()=>{d.remove();resolve(resposta);});
    document.body.appendChild(d);d.showModal();campo.focus();
  });
}
async function marcarNoshow(hotel,voucher,situacao){
  const x=noshowDados.reservas.find(r=>r.hotel===hotel&&r.voucher===voucher)||{};
  let observacao=null;
  if(situacao!=="pendente"){
    const rotulo=SITUACAO_NOSHOW[situacao][0];
    observacao=await pedirObservacao(`${rotulo}: ${x.hospede||voucher}?`,`${hotel} · voucher ${voucher} · check-in ${dataCurta(x.check_in)}. ${situacao==="aguardando"?"Diga que retorno está esperando (de quem e do quê).":"Fica só no sistema: nada é gravado no HITS."}`);
    if(observacao===null)return;
  }else if(!await confirmar({titulo:"Desfazer a marcação?",texto:`A reserva ${voucher} volta para “Para marcar”.`,ok:"Desfazer"}))return;
  try{await api("/api/noshow/marcar",{method:"POST",body:JSON.stringify({hotel,voucher,situacao,observacao})});toast(situacao==="pendente"?"Marcação desfeita.":"Marcado.");await carregarNoshow();}
  catch(e){toast(e.message);}
}
async function coletarNoshow(){
  const dias=Number(document.getElementById("noshowDias").value)||noshowDados.dias.padrao;
  try{const r=await api("/api/noshow/coletar",{method:"POST",body:JSON.stringify({dias})});toast(`Coleta do no show iniciada: ${r.hoteis} hotel(is), check-in dos últimos ${dias} dia(s).`);await carregarNoshow();}
  catch(e){toast(e.message);}
}
async function refazerNoshow(){
  try{const r=await api("/api/noshow/refazer",{method:"POST"});toast(`Refazendo ${r.hoteis} hotel(is).`);await carregarNoshow();}
  catch(e){toast(e.message);}
}
document.getElementById("noshowAbas").addEventListener("click",event=>{const b=event.target.closest("[data-aba]");if(!b)return;noshowAba=b.dataset.aba;document.querySelectorAll("#noshowAbas [data-aba]").forEach(x=>{x.classList.toggle("active",x===b);x.setAttribute("aria-selected",String(x===b));});renderNoshow();});
["noshowHotel","noshowAgencia","noshowOrigem","noshowBusca"].forEach(id=>document.getElementById(id).addEventListener("input",()=>renderNoshow()));
document.getElementById("noshowCorpo").addEventListener("click",event=>{
  const linha=event.target.closest("tr[data-voucher]");if(!linha)return;
  const b=event.target.closest("[data-noshow]");
  if(b){marcarNoshow(linha.dataset.hotel,linha.dataset.voucher,b.dataset.noshow);return;}
  if(event.target.closest("[data-remover]")){removerNoshow(linha.dataset.hotel,linha.dataset.voucher);return;}
  if(event.target.closest("[data-restaurar]"))restaurarNoshow(linha.dataset.hotel,linha.dataset.voucher);
});
const ICONE_LIXEIRA=`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13M10 11v5.5M14 11v5.5"/></svg>`;
// Pedido de 2026-12-29: remover da lista com confirmação; o Log guarda e permite restaurar.
async function removerNoshow(hotel,voucher){
  const x=noshowDados.reservas.find(r=>r.hotel===hotel&&r.voucher===voucher)||{};
  const motivo=await pedirObservacao(`Remover a reserva ${voucher} da lista?`,`${x.hospede||"—"} · ${hotel} · check-in ${dataCurta(x.check_in)}. Ela sai da lista e dos relatórios do no show; nada é apagado no HITS. Fica registrado no Log, onde dá para restaurar.`,{rotulo:"Motivo (opcional)",ok:"Remover",perigo:true});
  if(motivo===null)return;
  try{await api("/api/noshow/remover",{method:"POST",body:JSON.stringify({hotel,voucher,motivo})});toast("Reserva removida. Para desfazer: lista Removidas ou Log.");await carregarNoshow();}
  catch(e){toast(e.message);}
}
async function restaurarNoshow(hotel,voucher,depois=carregarNoshow){
  if(!await confirmar({titulo:`Restaurar a reserva ${voucher}?`,texto:`${hotel}: ela volta para a lista do no show, com a marcação que tinha.`,ok:"Restaurar"}))return;
  try{await api("/api/noshow/restaurar",{method:"POST",body:JSON.stringify({hotel,voucher})});toast("Reserva restaurada na lista do no show.");await depois();}
  catch(e){toast(e.message);await depois().catch(()=>{});}
}

function linhasRankingNoshow(grupos,vazio){
  if(!grupos.length)return `<tr><td colspan="7" class="vazio">${vazio}</td></tr>`;
  return grupos.map(g=>`<tr><td data-rotulo="Nome"><strong>${esc(g.nome)}</strong></td><td data-rotulo="No show">${g.total}</td><td data-rotulo="Cobradas">${g.cobrada}</td><td data-rotulo="Canceladas">${g.cancelada}</td><td data-rotulo="Aguardando">${g.aguardando}</td><td data-rotulo="Para marcar">${g.pendente}</td><td data-rotulo="Valor">${brl(g.valor)}</td></tr>`).join("");
}
async function carregarRelatorioNoshow(){
  const de=document.getElementById("noshowRelDe"),ate=document.getElementById("noshowRelAte");
  const q=de.value&&ate.value?`?de=${encodeURIComponent(de.value)}&ate=${encodeURIComponent(ate.value)}`:"";
  const r=await api(`/api/noshow/relatorio${q}`);
  de.value=r.inicio;ate.value=r.fim;
  const t=r.totais;
  const cartao=(rotulo,valor,detalhe,classe="")=>`<div class="cartao ${classe}"><div class="rotulo">${rotulo}</div><div class="valor">${valor}</div>${detalhe?`<div class="detalhe">${detalhe}</div>`:""}</div>`;
  const top=r.por_agencia[0],topRec=r.por_recepcao[0];
  document.getElementById("noshowCartoes").innerHTML=
    cartao("No show no período",t.total,brl(t.valor))
    +cartao("Cobradas no show",t.cobrada,brl(t.valor_cobrado),"ok")
    +cartao("Canceladas",t.cancelada,"")
    +cartao("Aguardando retorno",t.aguardando,"")
    +cartao("Para marcar",t.pendente,"",t.pendente?"falha":"")
    +cartao("Da recepção",t.recepcao,`${(100*t.recepcao_pct).toLocaleString("pt-BR",{maximumFractionDigits:1})}% do no show`)
    +cartao("Agência que mais gerou",top?esc(top.nome):"—",top?`${top.total} no show`:"")
    +cartao("Recepção com mais no show",topRec?esc(topRec.nome.replace(/^Tri Hotel (& )?/,"")):"—",topRec?`${topRec.total} no show`:"")
    +(t.sairam_sem_marca?cartao("Saíram do HITS sem marcação",t.sairam_sem_marca,"não contam"):"")
    +(t.parciais?cartao("Só parte dos quartos no show",t.parciais,"reservas com mais de um quarto"):"");
  document.getElementById("noshowRelAgencias").innerHTML=linhasRankingNoshow(r.por_agencia,"Nenhum no show de agência no período.");
  document.getElementById("noshowRelRecepcoes").innerHTML=linhasRankingNoshow(r.por_recepcao,"Nenhum no show de reserva da recepção no período.");
  document.getElementById("noshowRelHoteis").innerHTML=linhasRankingNoshow(r.por_hotel,"Nenhum no show no período.");
}
function baixarExcelNoshow(){
  const de=document.getElementById("noshowRelDe").value,ate=document.getElementById("noshowRelAte").value;
  if(!de||!ate){toast("Preencha De e Até.");return;}
  window.location.href=`/api/noshow/relatorio/excel?de=${encodeURIComponent(de)}&ate=${encodeURIComponent(ate)}`;
}
["noshowRelDe","noshowRelAte"].forEach(id=>document.getElementById(id).addEventListener("change",()=>{const de=document.getElementById("noshowRelDe").value,ate=document.getElementById("noshowRelAte").value;if(de&&ate&&ate>=de)carregarRelatorioNoshow().catch(e=>toast(e.message));}));

// Gráficos do no show: mesmo desenho dos gráficos do crédito (gBarrasH, gColunas, gPizza).
let graficosNoshowResposta=null;
function periodoGns(mes){const [a,m]=mes.split("-").map(Number),fim=new Date(a,m,0).getDate();document.getElementById("gnsDe").value=`${mes}-01`;document.getElementById("gnsAte").value=`${mes}-${String(fim).padStart(2,"0")}`;}
async function carregarGraficosNoshow(){
  if(!document.getElementById("gnsDe").value){const mes=hojeIso().slice(0,7);document.getElementById("gnsMes").value=mes;periodoGns(mes);}
  const de=document.getElementById("gnsDe").value,ate=document.getElementById("gnsAte").value;
  if(!de||!ate||ate<de){toast("Escolha o período (de/até).");return;}
  graficosNoshowResposta=await api(`/api/noshow/relatorio?de=${encodeURIComponent(de)}&ate=${encodeURIComponent(ate)}`);
  desenharGraficosNoshow();
}
function desenharGraficosNoshow(){
  const r=graficosNoshowResposta,painel=document.getElementById("painelGraficosNoshow");
  if(!r)return;
  if(!r.graficos){painel.innerHTML=`<p class="peq">Os gráficos aparecem depois que o servidor for reiniciado.</p>`;return;}
  const g=r.graficos,ind=g.indicadores;
  const tile=(rotulo,valor,detalhe="")=>`<div class="g2-tile"><span class="g2-tile-rotulo">${rotulo}</span><strong>${valor}</strong>${detalhe?`<small>${detalhe}</small>`:""}</div>`;
  const periodo=`${dataCurta(r.inicio)}/${r.inicio.slice(0,4)} a ${dataCurta(r.fim)}/${r.fim.slice(0,4)}`;
  const vazio=`<p class="peq g2-vazio">Nenhuma reserva no período.</p>`;
  const ORIG=["Agências e canais","Recepção"];
  painel.innerHTML=`<p class="g2-periodo">Check-in de ${periodo}</p>
    <div class="g2-tiles">${tile("No show",gNum(ind.total),brl(ind.valor))}${tile("Cobradas no show",ind.taxa_cobrada==null?"—":pct(ind.taxa_cobrada),brl(ind.valor_cobrado))}${tile("Da recepção",gNum(ind.recepcao),`${pct(ind.recepcao_pct)} do no show`)}${tile("Agências com no show",gNum(ind.agencias),ind.parciais?`${ind.parciais} reserva(s) com só parte dos quartos`:"")}</div>
    <div class="g2-grade-blocos">
      ${gBloco("gnsAgencias","Agências que mais geram no show","as 10 primeiras, sem a recepção · escuro: cobradas")}
      ${gBloco("gnsRecepcoes","Recepções que mais fazem no show","reservas da recepção, por hotel · escuro: cobradas")}
      ${gBloco("gnsPizza","O que aconteceu com as reservas","")}
      ${gBloco("gnsSemana","Por dia da semana do check-in","")}
      ${gBloco("gnsDia","Por dia do check-in","",true)}
      ${gBloco("gnsHotel","Por hotel","agências e canais × recepção",true)}
      ${gBloco("gnsValor","Valor das reservas, pela situação","",true)}
    </div>`;
  const larg=id=>document.getElementById(id).clientWidth||320;
  const curto=h=>h.replace(/^Tri Hotel (& )?/,"");
  const ranking=(id,lista,nome)=>{document.getElementById(id).innerHTML=lista.length?gLegenda(["Cobradas no show","No show"])
    +gBarrasH(lista.map(a=>({rotulo:nome(a.nome),valor:a.cobrada,fundo:a.total,dica:`${a.nome}: ${a.total} no show, ${a.cobrada} cobrada(s)`})),{largura:larg(id),fmt:(v,d)=>`${d.fundo} (${v} cobr.)`}):vazio;};
  ranking("gnsAgencias",g.agencias,n=>n);
  ranking("gnsRecepcoes",g.recepcoes,curto);
  document.getElementById("gnsPizza").innerHTML=gPizza(g.situacoes.map(s=>({rotulo:s.rotulo,valor:s.reservas})),{largura:larg("gnsPizza")});
  document.getElementById("gnsSemana").innerHTML=gLegenda(ORIG)+gColunas(g.dia_semana.map(d=>({rotulo:d.dia.slice(0,3),valores:[d.agencias,d.recepcao]})),{largura:larg("gnsSemana"),series:ORIG});
  document.getElementById("gnsDia").innerHTML=gLegenda(ORIG)+gColunas(g.por_dia.map(d=>({rotulo:dataCurta(d.dia),valores:[d.agencias,d.recepcao]})),{largura:larg("gnsDia"),altura:260,series:ORIG});
  document.getElementById("gnsHotel").innerHTML=g.por_hotel.length?gLegenda(ORIG)+gColunas(g.por_hotel.map(h=>({rotulo:curto(h.hotel),valores:[h.agencias,h.recepcao],dica:`${h.hotel}: ${h.agencias} de agências e canais, ${h.recepcao} da recepção`})),{largura:larg("gnsHotel"),altura:280,series:ORIG}):vazio;
  document.getElementById("gnsValor").innerHTML=gBarrasH(g.valor_por_situacao.map(v=>({rotulo:v.rotulo,valor:v.valor})),
    {largura:larg("gnsValor"),fmt:v=>brl(v),fmtEixo:v=>v>=1e6?`${gNum(v/1e6)} mi`:v>=1e3?`${gNum(v/1e3)} mil`:gNum(v)});
  gCoresSvg(painel);
}
document.getElementById("gnsMes").addEventListener("change",e=>{if(!e.target.value)return;periodoGns(e.target.value);carregarGraficosNoshow().catch(err=>toast(err.message));});
["gnsDe","gnsAte"].forEach(id=>document.getElementById(id).addEventListener("change",()=>{document.getElementById("gnsMes").value="";carregarGraficosNoshow().catch(err=>toast(err.message));}));
let graficosNoshowRedesenho=0;
window.addEventListener("resize",()=>{clearTimeout(graficosNoshowRedesenho);graficosNoshowRedesenho=setTimeout(()=>{if(!document.getElementById("graficosNoshow").classList.contains("hidden"))desenharGraficosNoshow();},150);});
document.getElementById("logCorpo").addEventListener("click",event=>{const b=event.target.closest("[data-restaurar-voucher]");if(b)restaurarNoshow(b.dataset.restaurarHotel,b.dataset.restaurarVoucher,carregarLog);});
