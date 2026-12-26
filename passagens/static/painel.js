"use strict";
const $ = s => document.querySelector(s);
const MES = ["jan","fev","mar","abr","mai","jun","jul","ago","set","out","nov","dez"];
const reais = v => "R$\u00a0" + Math.round(v).toLocaleString("pt-BR");
const data = iso => { const [a, m, d] = iso.slice(0, 10).split("-"); return `${+d} ${MES[m - 1]}`; };
const comAno = iso => `${data(iso)} ${iso.slice(0, 4)}`;
const hojeISO = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
const maisDias = (iso, n) => new Date(Date.parse(iso + "T12:00Z") + n * 864e5).toISOString().slice(0, 10);
let E, aberto = null, modo = "passagem", dias = 30;

// cria elementos sempre com textContent: nomes vêm de fora
function el(tag, props = {}, ...filhos) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k in n && k !== "list") n[k] = v; else n.setAttribute(k, v);
  }
  n.append(...filhos.filter(f => f != null && f !== false));
  return n;
}
function svg(tag, props = {}, texto) {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) n.setAttribute(k, v);
  if (texto != null) n.textContent = texto;
  return n;
}
let tRecado;
function recado(t) { const r = $("#recado"); r.textContent = t; r.classList.add("visivel"); clearTimeout(tRecado); tRecado = setTimeout(() => r.classList.remove("visivel"), 5000); }
async function pedir(url, corpo) {
  const r = await fetch(url, corpo === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.erro || "O painel não respondeu. Tente de novo."), j);
  return j;
}
async function mudar(url, corpo) { try { await pedir(url, corpo); await carregar(); } catch (e) { recado(e.message); await carregar(); } }

async function carregar() { E = await pedir("/api/estado"); desenhar(); }
function desenhar() { situacao(); alertas(); quadro(); lugares(); if (!$("#form-regras").childElementCount) regras(); avisos(); }

function quando(iso) {
  const h = hojeISO(), hora = iso.slice(11, 16), d = iso.slice(0, 10);
  return (d === h ? "hoje" : d === maisDias(h, -1) ? "ontem" : d === maisDias(h, 1) ? "amanhã" : data(iso)) + " às " + hora;
}
function situacao() {
  const s = E.situacao;
  $("#situacao").textContent = s.buscando ? "Buscando preços…" :
    (s.ultima ? `Última busca ${quando(s.ultima.inicio)}. ` : "Nenhuma busca ainda. ") + `Próxima ${quando(s.proxima)}.`;
  $("#buscar").disabled = s.buscando;
  $("#buscar").textContent = s.buscando ? "Buscando…" : "Buscar agora";
}
function alertas() {
  const s = E.situacao, c = s.chaves, lista = [];
  if (E.demo) lista.push(["Demonstração", "Todos os preços desta tela são simulados."]);
  else {
    if (!c.serpapi && !c.travelpayouts) lista.push(["Falta uma chave para buscar voos", "Rode ./configurar.sh no servidor e informe o token da Travelpayouts e a chave da SerpApi."]);
    else if (!c.serpapi) lista.push(["Sem a chave da SerpApi", "Os preços ficam marcados como “a confirmar”. Rode ./configurar.sh no servidor para incluir a chave."]);
    else if (!c.travelpayouts) lista.push(["Sem o radar gratuito", "Falta o token da Travelpayouts. É ele que olha todas as rotas a cada 2 horas; sem ele, só restam as poucas consultas do plano da SerpApi. Rode ./configurar.sh no servidor."]);
    if (!c.email) lista.push(["Email ainda não configurado", "O bot busca preços, mas não consegue avisar. Rode ./configurar.sh no servidor."]);
    if (s.ultima && s.ultima.situacao === "erro") lista.push(["A última busca falhou", s.ultima.resumo]);
    for (const f of s.falhas) lista.push([`${f.fonte} com problema`, f.erro]);
  }
  $("#alertas").replaceChildren(...lista.map(([t, x]) => el("div", { className: "recado-topo" + (/problema|falhou/.test(t) ? " erro-topo" : "") }, el("strong", { textContent: t }), x)));
}

// ---------- preços ----------
const chave = p => [p.origem, p.destino, p.ida, p.volta].join("|");
const horas = m => `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}`;
const escalas = n => n == null ? null : n === 0 ? "direto" : `${n} escala${n > 1 ? "s" : ""}`;
const doRio = o => o.cidade === "Rio de Janeiro" ? "do Rio" : `de ${o.cidade}`;
const bandeira = (b, nome) => el("img", { className: "bandeira", src: `/static/bandeiras/${b}.svg`, alt: nome, title: nome });
function pintar(n, cor) { n.style.setProperty("--cor", cor); return n; }

function quadro() {
  const ativas = E.origens.filter(o => o.ativo), q = $("#quadro");
  if (!ativas.length || !E.rotas.length) { q.replaceChildren(el("div", { className: "lista" }, el("p", { className: "nada" }, "Nenhuma rota ligada. ", el("a", { href: "#lugares", textContent: "Escolha origens e destinos" }), " para começar."))); return; }
  q.style.setProperty("--n", ativas.length);
  const paises = new Map();
  for (const r of E.rotas) paises.set(r.destino.pais, [...(paises.get(r.destino.pais) || []), r]);
  q.replaceChildren(...[...paises].map(([pais, rotas]) => pintar(el("div", { className: "grupo-pais" },
    el("div", { className: "grade grupo-topo" }, el("h2", { textContent: pais }), ...ativas.map(o => el("span", { textContent: `Saindo ${doRio(o)}` }))),
    ...rotas.map(r => cartao(r, ativas))), rotas[0].destino.cor)));
}
function cartao(r, ativas) {
  const of = ativas.map(o => r.ofertas[o.codigo]), com = of.filter(Boolean), menor = Math.min(...com.map(p => p.total));
  const c = el("div", { className: "rota grade" },
    el("div", { className: "lugar" }, el("span", { className: "codigo", textContent: r.destino.codigo }),
      el("div", {}, el("b", { textContent: r.destino.cidade }), bandeira(r.destino.bandeira, r.destino.pais))),
    ...ativas.map((o, i) => oferta(o, of[i], com.length > 1 && of[i]?.total === menor)));
  const p = com.find(x => chave(x) === aberto);
  if (p) c.append(detalhe(p, r.destino, ativas.find(o => o.codigo === p.origem)));
  return c;
}
// Fechado, só o que decide o clique: preço, datas, tempo e se há mala.
function oferta(o, p, vence) {
  const de = el("span", { className: "de", textContent: `Saindo ${doRio(o)}` });
  if (!p) return el("div", { className: "oferta vazia" }, el("div", {}, de, "Sem preço ainda"));
  const tempo = p.minutos ? horas(p.minutos) : p.minutos_rota ? `a partir de ${horas(p.minutos_rota)}` : null;
  const voo = [tempo, escalas(p.escalas), p.bagagem].filter(Boolean).join(", ");
  return el("button", { type: "button", className: "oferta", "aria-expanded": chave(p) === aberto,
      onclick: () => { aberto = aberto === chave(p) ? null : chave(p); quadro(); } }, de,
    el("span", { className: "valor" }, el("b", { textContent: reais(p.preco) }),
      p.bom && el("span", { className: "selo", textContent: p.dif < 0 ? `${-p.dif}% abaixo` : "preço bom" }),
      vence && el("span", { className: "selo neutro", textContent: "menor total" }),
      p.confirmar && "a confirmar"),
    el("span", { textContent: `${data(p.ida)} a ${data(p.volta)}, ${p.dias} dias` }),
    voo && el("span", { textContent: voo }),
    p.terra && el("span", { textContent: `${reais(p.total)} com ${p.terra.onibus != null ? "o ônibus" : "o voo"} até ${ate(p.terra)}` }));
}
const ate = t => t.para === "SAO" ? "São Paulo" : "o Rio";
function detalhe(p, d, o) {
  const cx = el("div", { className: "detalhe" }, el("p", { textContent: "Carregando…" }));
  pedir("/api/passagem?" + new URLSearchParams({ origem: p.origem, destino: p.destino, ida: p.ida, volta: p.volta }))
    .then(x => montarDetalhe(cx, p, d, o, x)).catch(e => cx.replaceChildren(el("p", { textContent: e.message })));
  return cx;
}
function hora(t) { return t ? t.slice(11, 16) : ""; }
function diaSemana(iso) { return new Date(iso.slice(0, 10) + "T12:00Z").toLocaleDateString("pt-BR", { weekday: "short", timeZone: "UTC" }).replace(".", ""); }
function perna(v, iso, falta) {
  if (!v) return el("dd", {}, `${diaSemana(iso)}, ${data(iso)}`, el("small", { textContent: falta }));
  const outroDia = v.chega && v.sai && v.chega.slice(0, 10) !== v.sai.slice(0, 10) ? ` do dia ${+v.chega.slice(8, 10)}` : "";
  const paradas = v.escalas.map(e => `${horas(e.minutos || 0)} em ${e.codigo || e.onde}${e.noite ? " (de noite)" : ""}`);
  return el("dd", {}, `${diaSemana(iso)}, ${data(iso)}, sai ${hora(v.sai)} e chega ${hora(v.chega)}${outroDia}`,
    el("small", { textContent: [v.minutos && horas(v.minutos), escalas(v.escalas.length)].filter(Boolean).join(", ") + (paradas.length ? `: ${paradas.join(", ")}` : "") }),
    el("small", { textContent: v.voos.join(", ") }));
}
function montarDetalhe(cx, p, d, o, x) {
  const corte = maisDias(hojeISO(), -dias), serie = x[modo].filter(s => s[0] >= corte), det = x.detalhes;
  const botao = (txt, on, fn) => el("button", { type: "button", textContent: txt, "aria-pressed": on, onclick: () => { fn(); montarDetalhe(cx, p, d, o, x); } });
  const [principal, ...outros] = x.links, saldo = E.situacao.saldo;
  const conferir = el("button", { type: "button", className: "botao leve", textContent: det ? "Conferir de novo" : "Conferir voo e bagagem",
    onclick: async () => {
      conferir.disabled = true; conferir.textContent = "Consultando o Google…";
      try {
        const r = await pedir("/api/conferir", { origem: p.origem, destino: p.destino, ida: p.ida, volta: p.volta });
        recado(r.resultado === "ok" ? "Passagem conferida agora no Google." : "Essa passagem não está mais à venda. Ela saiu da lista.");
      } catch (e) { recado(e.message); }
      await carregar();
    } });
  const falta = p.confirmar || !det ? "Horários aparecem ao conferir" : "Sem horário informado";
  cx.replaceChildren(
    el("h3", { textContent: `${o.cidade} para ${d.cidade}, ${comAno(p.ida)} a ${comAno(p.volta)}` }),
    el("p", { textContent: [x.voo, p.confirmar ? "Preço visto por outras pessoas nos últimos dias, ainda não confirmado." : null].filter(Boolean).join(". ") }),
    el("div", { className: "acoes" },
      el("a", { className: "botao", href: principal[1], target: "_blank", rel: "noreferrer", textContent: `Ver passagem no ${principal[0]}` }), conferir,
      el("small", { textContent: det ? `Conferida ${quando(det.visto)}` : `Usa até 3 consultas${saldo != null ? ` das ${saldo} que restam no mês` : ""}` })),
    el("dl", { className: "fatos" },
      el("div", {}, el("dt", { textContent: "Ida" }), perna(det?.ida, p.ida, falta)),
      el("div", {}, el("dt", { textContent: "Volta" }), perna(det?.volta, p.volta, falta)),
      el("div", {}, el("dt", { textContent: "Bagagem" }), det?.bagagem?.length ? el("dd", {}, det.bagagem[0], ...det.bagagem.slice(1).map(b => el("small", { textContent: b })))
        : el("dd", {}, "Não informada", el("small", { textContent: "Veja no site antes de comprar" }))),
      x.terra && el("div", {}, el("dt", { textContent: `Ida e volta até ${ate(x.terra)}` }), trecho(x.terra))),
    det?.vendedores?.length ? el("div", {}, el("h4", { textContent: "Quem vende" }), el("table", {}, el("tbody", {}, ...det.vendedores.map(v => el("tr", {},
      el("td", {}, v.nome, el("small", { textContent: [v.cia ? "companhia aérea" : "agência", v.tarifa, ...v.bagagem].filter(Boolean).join(", ") })), el("td", { textContent: reais(v.preco) })))))) : null,
    el("div", { className: "grafico-topo" }, el("h4", { textContent: "Histórico do preço" }), el("div", {},
      el("span", { className: "grupo" }, botao("15 dias", dias === 15, () => dias = 15), botao("30 dias", dias === 30, () => dias = 30)),
      el("span", { className: "grupo" }, botao("Esta passagem", modo === "passagem", () => modo = "passagem"), botao("Melhor da rota", modo === "rota", () => modo = "rota")))),
    serie.length < 2 ? el("p", { className: "apoio", textContent: modo === "passagem" ? "Ainda há só um dia de histórico destas datas. Ao conferir, o Google traz os dias anteriores." : "O histórico da rota aparece a partir do segundo dia de busca." })
      : grafico(serie, modo === "passagem" ? x.faixa : null),
    x.motivos.length ? el("p", {}, el("b", { textContent: "Por que é bom: " }), x.motivos.join("; ") + ".") : null,
    serie.length > 1 ? el("details", {}, el("summary", { textContent: "Ver os preços em tabela" }),
      el("table", {}, el("thead", {}, el("tr", {}, el("th", { textContent: "Dia" }), el("th", { textContent: "Preço" }))),
        el("tbody", {}, ...[...serie].reverse().map(([a, b]) => el("tr", {}, el("td", { textContent: data(a) }), el("td", { textContent: reais(b) })))))) : null,
    el("h4", { textContent: "Comparar as mesmas datas em" }),
    el("div", { className: "links" }, ...outros.map(([n, u]) => el("a", { href: u, target: "_blank", rel: "noreferrer", textContent: n }))));
}
function trecho(t) {
  return el("dd", {}, t.onibus != null ? `${reais(t.onibus)} de ônibus` : `${reais(t.aviao)} de avião`,
    t.onibus != null && t.aviao != null && el("small", { textContent: `ou ${reais(t.aviao)} de avião` }),
    el("small", { textContent: t.estimado ? "Estimativa: ainda não está à venda" : "Saindo na véspera, voltando no dia seguinte" }));
}
function grafico(serie, faixa) {
  const est = innerWidth < 700, L = est ? 380 : 960, A = est ? 250 : 300, m = { e: 66, d: est ? 14 : 24, c: 22, b: 30 };
  const hoje = hojeISO(), ini = maisDias(hoje, -dias), pos = iso => (Date.parse(iso) - Date.parse(ini)) / 864e5;
  const vals = [...serie.map(s => s[1]), ...(faixa || [])];
  let lo = Math.min(...vals), hi = Math.max(...vals); const f = Math.max((hi - lo) * .15, hi * .04); lo -= f * 1.4; hi += f;
  const X = iso => m.e + 8 + pos(iso) / dias * (L - m.e - m.d - 16), Y = v => m.c + (hi - v) / (hi - lo) * (A - m.c - m.b);
  const g = svg("svg", { viewBox: `0 0 ${L} ${A}`, role: "img", "aria-label": `Preço por dia nos últimos ${dias} dias, de ${reais(Math.min(...serie.map(s => s[1])))} a ${reais(Math.max(...serie.map(s => s[1])))}` });
  if (faixa) {
    g.append(svg("rect", { x: m.e, y: Y(faixa[1]), width: L - m.e - m.d, height: Y(faixa[0]) - Y(faixa[1]), fill: "var(--faixa)" }),
      svg("text", { x: m.e + 8, y: Y(faixa[1]) + 17 }, "faixa normal"));
  }
  const bruto = (hi - lo) / 4, mag = 10 ** Math.floor(Math.log10(bruto)), passo = [1, 2, 5, 10].map(k => k * mag).find(k => k >= bruto);
  for (let v = Math.ceil(lo / passo) * passo; v <= hi; v += passo)
    g.append(svg("line", { x1: m.e, x2: L - m.d, y1: Y(v), y2: Y(v), stroke: "var(--grade)" }), svg("text", { x: m.e - 8, y: Y(v) + 5, "text-anchor": "end" }, reais(v)));
  for (let k = 0; k <= dias; k += est ? (dias === 30 ? 10 : 5) : (dias === 30 ? 5 : 3)) {
    const dd = maisDias(hoje, -k); g.append(svg("text", { x: X(dd), y: A - 6, "text-anchor": k === 0 ? "end" : k === dias ? "start" : "middle" }, k === 0 ? "hoje" : data(dd)));
  }
  const ult = serie[serie.length - 1];
  for (const s of serie) g.append(svg("circle", { cx: X(s[0]), cy: Y(s[1]), r: s === ult ? 8 : est ? 4 : 5, fill: s === ult ? "var(--hoje)" : "var(--ponto)", stroke: "var(--folha)", "stroke-width": 2 }));
  const emb = Y(ult[1]) + 28 < A - m.b;
  g.append(svg("text", { class: "forte", x: X(ult[0]) + 8, y: Y(ult[1]) + (emb ? 28 : -16), "text-anchor": "end" }, reais(ult[1])));
  const cx = el("div", { className: "grafico", tabIndex: 0 }, g), dica = el("div", { className: "dica", hidden: true });
  const anel = svg("circle", { r: 11, fill: "none", stroke: "var(--tinta)", "stroke-width": 2, visibility: "hidden" }); g.append(anel); cx.append(dica);
  let i = serie.length - 1;
  const mostrar = n => { i = Math.max(0, Math.min(serie.length - 1, n)); const s = serie[i], e = cx.clientWidth / L;
    dica.replaceChildren(el("b", { textContent: reais(s[1]) }), data(s[0])); dica.hidden = false;
    dica.style.left = Math.max(48, Math.min(cx.clientWidth - 48, X(s[0]) * e)) + "px"; dica.style.top = Y(s[1]) * e + "px";
    anel.setAttribute("cx", X(s[0])); anel.setAttribute("cy", Y(s[1])); anel.setAttribute("visibility", "visible"); };
  const some = () => { dica.hidden = true; anel.setAttribute("visibility", "hidden"); };
  cx.addEventListener("pointermove", ev => { const x = (ev.clientX - cx.getBoundingClientRect().left) * L / cx.clientWidth;
    mostrar(serie.reduce((b, s, n) => Math.abs(X(s[0]) - x) < Math.abs(X(serie[b][0]) - x) ? n : b, 0)); });
  cx.addEventListener("pointerleave", some); cx.addEventListener("blur", some); cx.addEventListener("focus", () => cx.matches(":focus-visible") && mostrar(i));
  cx.addEventListener("keydown", ev => { if (ev.key === "ArrowLeft") mostrar(i - 1); else if (ev.key === "ArrowRight") mostrar(i + 1); else return; ev.preventDefault(); });
  return cx;
}

// ---------- origens e destinos ----------
function ficha(tipo, codigo, cidade, ativo) {
  return el("label", { className: "ficha" }, el("input", { type: "checkbox", checked: ativo, onchange: e => mudar("/api/lugar", { tipo, codigo, ativo: e.target.checked }) }), `${cidade} (${codigo})`);
}
function lugares() {
  const ligadas = new Set(E.origens.filter(o => o.ativo).map(o => o.codigo)), s = E.situacao;
  $("#origens").replaceChildren(...Object.entries(E.catalogo.origens).map(([c, n]) => ficha("origem", c, n, ligadas.has(c))));
  const n = ligadas.size * E.rotas.length;
  $("#cobertura").textContent = !n ? "Ligue ao menos uma origem e um destino." :
    [`São ${n} rotas ligadas.`, s.chaves.travelpayouts && `O radar olha todas a cada ${s.intervalo} horas, inclusive de madrugada.`,
     s.horas_promocao && `As promoções do Google são lidas a cada ${s.horas_promocao} horas, e sobram ${s.plano.confirmar} consultas por dia para confirmar quedas de preço.`].filter(Boolean).join(" ");
  const usados = [...new Set(E.destinos.map(d => d.pais))], porCod = Object.fromEntries(E.destinos.map(d => [d.codigo, d]));
  $("#paises").replaceChildren(...usados.map(p => {
    const ativos = E.destinos.filter(d => d.pais === p && d.ativo);
    const [cor, band] = E.catalogo.visual[p];
    return pintar(el("div", { className: "pais" },
      el("div", { className: "pais-topo" }, el("h3", {}, p, bandeira(band, "")),
        el("button", { type: "button", className: "simples", textContent: ativos.length ? "Desligar país" : "Ligar país", onclick: () => mudar("/api/pais", { pais: p, ativo: !ativos.length }) })),
      el("div", { className: "fichas" }, ...Object.entries(E.catalogo.paises[p]).map(([c, nome]) => ficha("destino", c, nome, !!porCod[c]?.ativo))),
      ativos.length ? el("div", { className: "tetos" }, ...ativos.map(d => el("label", {}, `Avisar sempre que ${d.cidade} custar até R$`,
        el("input", { type: "number", min: 1, step: 50, placeholder: "sem teto", value: d.teto ?? "", onchange: e => mudar("/api/lugar", { tipo: "destino", codigo: d.codigo, teto: +e.target.value || null }) })))) : null), cor);
  }));
  $("#novo-pais").replaceChildren(el("option", { value: "", textContent: "Escolher…" }), ...Object.keys(E.catalogo.paises).filter(p => !usados.includes(p)).sort((a, b) => a.localeCompare(b)).map(p => el("option", { value: p, textContent: p })));
}
$("#novo-pais").addEventListener("change", e => e.target.value && mudar("/api/pais", { pais: e.target.value, ativo: true }));

// ---------- regras ----------
function regras() {
  const a = E.ajustes, num = k => el("input", { type: "number", name: k, value: a[k], min: E.limites[k][0], max: E.limites[k][1], "aria-describedby": "erro-regras" });
  const linha = (...x) => el("div", { className: "regra" }, ...x);
  const f = $("#form-regras");
  const casa = el("select", { name: "casa" }, ...[["RIO", "Rio de Janeiro"], ["SAO", "São Paulo"], ["", "não somar trecho"]].map(([v, t]) => el("option", { value: v, textContent: t, selected: v === a.casa })));
  f.replaceChildren(
    el("fieldset", {}, el("legend", { textContent: "Viagem" }),
      linha("Ficar de ", num("dias_min"), " a ", num("dias_max"), " dias."),
      linha("Embarcar entre ", num("antecedencia"), " e ", num("janela"), " dias a partir de hoje."),
      linha(el("label", {}, "Moro em ", casa)),
      el("p", { className: "apoio", textContent: "Quando o voo sai da outra cidade, o painel soma o ônibus até lá para comparar o total." })),
    el("fieldset", {}, el("legend", { textContent: "Quando avisar" }),
      linha("Se o preço estiver ", num("desconto_min"), " % abaixo do preço comum da rota ou da média do Google."),
      linha("Ou se estiver ", num("folga_google"), " % abaixo da faixa que o Google considera normal."),
      linha("Repetir o aviso da mesma rota só se cair mais ", num("queda_reaviso"), " %."),
      linha(el("label", {}, el("input", { type: "checkbox", name: "resumo_semanal", checked: a.resumo_semanal }), " Mandar um resumo todo domingo à noite")),
      linha(el("label", {}, el("input", { type: "checkbox", name: "sites_promo", checked: a.sites_promo }), " Avisar promoções publicadas em blogs de viagem")),
      linha(el("label", {}, el("input", { type: "checkbox", name: "milhas", checked: a.milhas }), " Incluir as que só valem com milhas ou pontos")),
      el("p", { className: "apoio", textContent: "O teto por destino fica em “Origens e destinos”. Duração do voo e escalas aparecem no aviso, mas nunca o bloqueiam." })),
    el("p", { className: "erro", id: "erro-regras", role: "alert" }),
    el("div", { className: "regras-acoes" }, el("button", { className: "botao", textContent: "Salvar regras" }),
      el("button", { type: "button", className: "simples", textContent: "Enviar email de teste", onclick: async e => { e.target.disabled = true; try { await pedir("/api/email-teste", {}); recado(`Email de teste enviado para ${E.situacao.email_para}.`); } catch (x) { recado(x.message); } e.target.disabled = false; } })));
}
$("#form-regras").addEventListener("submit", async e => {
  e.preventDefault(); const f = e.target, x = { casa: f.casa.value, resumo_semanal: f.resumo_semanal.checked, sites_promo: f.sites_promo.checked, milhas: f.milhas.checked };
  for (const i of f.querySelectorAll("input[type=number]")) x[i.name] = i.value === "" ? null : +i.value;
  const erro = $("#erro-regras"); erro.textContent = "";
  try { await pedir("/api/regras", x); recado("Regras salvas."); await carregar(); } catch (er) { erro.textContent = er.message; if (er.campo) f[er.campo].focus(); }
});

function avisos() {
  $("#lista-avisos").replaceChildren(...(E.avisos.length ? E.avisos.map(v => el("div", { className: "aviso" }, el("time", { textContent: quando(v.quando) }),
    el("div", {}, `${v.de} para ${v.para}`, el("small", { textContent: `${data(v.ida)} a ${data(v.volta)}. ${v.motivo}` })), el("b", { textContent: reais(v.preco) })))
    : [el("p", { className: "nada", textContent: "Nenhum aviso enviado ainda. Quando um preço passar nas regras, ele aparece aqui e no seu email." })]));
  $("#lista-blogs").replaceChildren(...(E.publicacoes.length ? E.publicacoes.map(v => el("div", { className: "aviso" }, el("time", { textContent: quando(v.quando) }),
    el("div", {}, el("a", { href: v.url, target: "_blank", rel: "noreferrer", textContent: v.titulo }), el("small", { textContent: v.site }))))
    : [el("p", { className: "nada", textContent: "Nada publicado sobre os seus destinos desde que o bot começou a olhar." })]));
}

// ---------- navegação ----------
function navegar() {
  const id = ["precos", "lugares", "regras", "avisos"].find(x => "#" + x === location.hash) || "precos";
  for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== "sec-" + id;
  for (const a of document.querySelectorAll("nav a")) a.hash === "#" + id ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  scrollTo(0, 0);
}
addEventListener("hashchange", navegar); navegar();
let tBusca;
function acompanhar() { clearInterval(tBusca); tBusca = setInterval(async () => { await carregar().catch(() => {}); if (!E.situacao.buscando) { clearInterval(tBusca); recado(E.situacao.ultima?.situacao === "erro" ? "A busca falhou. Veja o aviso no topo." : "Busca concluída."); } }, 4000); }
$("#buscar").addEventListener("click", async () => {
  try { await pedir("/api/buscar", {}); E.situacao.buscando = true; situacao(); acompanhar(); } catch (e) { recado(e.message); }
});
carregar().then(() => E.situacao.buscando && acompanhar()).catch(e => recado(e.message));
