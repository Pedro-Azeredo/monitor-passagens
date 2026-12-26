"""Painel web. Feito para ficar só dentro da sua rede Tailscale."""
import fcntl
import ipaddress
import subprocess
import sys
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from flask import Flask, abort, g, jsonify, render_template, request

from . import analise as a, catalogo, config, correio, db, fontes, robo

app = Flask(__name__)
app.json.sort_keys = False


def con():
    if "con" not in g:
        g.con = db.abrir()
    return g.con


@app.teardown_appcontext
def _fechar(_):
    if "con" in g:
        g.pop("con").close()


def _host_confiavel(host):
    nome = (urlsplit("//" + host).hostname or "").lower()
    try:
        ipaddress.ip_address(nome)
        return True
    except ValueError:
        return "." not in nome or nome.endswith((".ts.net", ".local"))


@app.before_request
def _proteger():
    """Sem login, então: só nomes da rede local (barra DNS rebinding) e só o
    próprio painel pode mudar coisas (barra outro site aberto no navegador)."""
    if not _host_confiavel(request.host):
        abort(403)
    if request.method == "POST":
        origem = request.headers.get("Origin")
        # atrás do `tailscale serve` o nome digitado pode vir só neste cabeçalho
        nomes = {request.host, request.headers.get("X-Forwarded-Host", request.host)}
        if not request.is_json or (origem and urlsplit(origem).netloc not in nomes):
            abort(403)


@app.after_request
def _cabecalhos(r):
    r.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api"):
        r.headers["Cache-Control"] = "no-store"
    return r


def buscando():
    config.DADOS.mkdir(parents=True, exist_ok=True)
    with open(config.DADOS / "rodada.lock", "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def proxima():
    n = datetime.now()
    t = n.replace(hour=0, minute=20, second=0, microsecond=0)      # passagens-busca.timer: 0h20, 2h20...
    while t <= n:
        t += timedelta(hours=robo.INTERVALO)
    return t.isoformat(timespec="minutes")


def celula(c, o, d):
    p = a.melhor_agora(c, o["codigo"], d["codigo"])
    if not p:
        return None
    t = a.trecho_terrestre(c, o["codigo"], p["ida"], p["volta"])
    ref = a.referencia(c, o["codigo"], d["codigo"], ("aviasales",) if p["fonte"] == "aviasales" else db.GOOGLE)
    det = a.detalhes(c, p) or {}
    minutos = p["minutos"] or ((det.get("ida") or {}).get("minutos"))
    aprox = None if minutos else a.minutos_da_rota(c, o["codigo"], d["codigo"])
    return {**p, "minutos": minutos, "minutos_rota": aprox, "bagagem": a.bagagem_resumo(det.get("bagagem")),
            "terra": t, "total": a.total(p, t), "confirmar": p["fonte"] == "aviasales",
            "dif": round((p["preco"] / ref - 1) * 100) if ref else None, "comum": ref,
            "bom": bool(a.motivos(c, p)), "dias": a.dias_viagem(p["ida"], p["volta"]), "voo": a.voo_texto(p)}


@app.get("/")
def pagina():
    return render_template("index.html")


@app.get("/api/estado")
def estado():
    c, s = con(), config.segredos()
    ori, des = db.origens(c), db.destinos(c)
    aj = db.ajustes(c)
    for d in des:
        d["cor"], d["bandeira"] = catalogo.VISUAL[d["pais"]]
    rotas = [{"destino": d, "ofertas": {o["codigo"]: celula(c, o, d) for o in ori}} for d in des]
    cota = db.ler(c, "_cota", {}) or {}
    por_dia = cota.get("valor", aj["limite_mensal"] // 30) if s.get("SERPAPI_KEY") else 0
    pl = robo.plano(por_dia)
    ultima = c.execute("SELECT * FROM buscas WHERE situacao!='rodando' ORDER BY id DESC LIMIT 1").fetchone()
    avisos = [{**dict(r), "de": db.nome(c, r["origem"]), "para": db.nome(c, r["destino"])}
              for r in c.execute("SELECT * FROM avisos ORDER BY id DESC LIMIT 40")]
    return jsonify(
        rotas=rotas, origens=db.origens(c, False), destinos=db.destinos(c, False), ajustes=aj,
        limites=db.LIMITES, avisos=avisos,
        publicacoes=[dict(r) for r in c.execute(
            "SELECT url, quando, titulo, site FROM publicacoes WHERE serve=1 ORDER BY quando DESC LIMIT 20")], demo=bool(db.ler(c, "_demo")),
        catalogo={"origens": {k: v[0] for k, v in catalogo.ORIGENS.items()},
                  "paises": {p: {k: v[0] for k, v in x[1].items()} for p, x in catalogo.PAISES.items()},
                  "visual": catalogo.VISUAL},
        situacao={
            "buscando": buscando(), "ultima": dict(ultima) if ultima else None, "proxima": proxima(),
            "saldo": cota.get("resta"), "por_dia": por_dia,
            "intervalo": robo.INTERVALO, "plano": pl,
            "horas_promocao": round(24 / pl["promocoes"]) if pl["promocoes"] else None,
            "chaves": {"serpapi": bool(s.get("SERPAPI_KEY")), "travelpayouts": bool(s.get("TRAVELPAYOUTS_TOKEN")),
                       "email": bool(s.get("SMTP_USUARIO") and s.get("SMTP_SENHA"))},
            "email_para": s.get("EMAIL_PARA"),
            "falhas": [dict(r) for r in c.execute("SELECT fonte, erro, ultimo_ok FROM saude WHERE falhas>0")]})


@app.get("/api/passagem")
def passagem():
    """Dados do gráfico: a mesma passagem e o melhor da rota."""
    c = con()
    o, d, i, v = (request.args.get(k, "") for k in ("origem", "destino", "ida", "volta"))
    p = c.execute("SELECT * FROM precos WHERE origem=? AND destino=? AND ida=? AND volta=? ORDER BY visto DESC LIMIT 1",
                  (o, d, i, v)).fetchone()
    if not p:
        abort(404)
    p = dict(p)
    f = a.faixa(c, o, d, i, v)
    fontes = ("aviasales",) if p["fonte"] == "aviasales" else db.GOOGLE
    return jsonify(passagem=a.serie_passagem(c, o, d, i, v), rota=a.melhor_por_dia(c, o, d, 30, fontes),
                   faixa=[f["baixo"], f["alto"]] if f and f["baixo"] else None, links=a.links(p),
                   voo=a.voo_texto(p), motivos=a.motivos(c, p), detalhes=a.detalhes(c, p),
                   terra=a.trecho_terrestre(c, o, i, v))


@app.post("/api/lugar")
def lugar():
    """Liga, desliga ou muda o teto de uma origem ou destino."""
    c, x = con(), request.get_json()
    cod, tab = str(x.get("codigo", "")), {"origem": "origens", "destino": "destinos"}.get(x.get("tipo"))
    if tab == "origens" and cod in catalogo.ORIGENS:
        conhecido, por = True, db.por_origem
    elif tab == "destinos" and catalogo.achar(cod):
        conhecido, por = True, db.por_destino
    else:
        abort(400)
    if "ativo" in x:
        if x["ativo"]:
            por(c, cod)
        else:
            c.execute(f"UPDATE {tab} SET ativo=0 WHERE codigo=?", (cod,))
    if "teto" in x and tab == "destinos":
        try:
            t = int(x["teto"]) if x["teto"] else None
        except (TypeError, ValueError):
            abort(400)
        if t is not None and not 0 < t < 1_000_000:
            abort(400)
        c.execute("UPDATE destinos SET teto=? WHERE codigo=?", (t, cod))
    c.commit()
    return jsonify(ok=True)


@app.post("/api/pais")
def pais():
    """Liga o país (aeroporto principal, ou os que já estavam na lista) ou desliga tudo dele."""
    c, x = con(), request.get_json()
    p = x.get("pais")
    if p not in catalogo.PAISES:
        abort(400)
    if x.get("ativo"):
        tem = [r["codigo"] for r in c.execute("SELECT codigo FROM destinos WHERE pais=?", (p,))]
        for cod in tem or [next(iter(catalogo.PAISES[p][1]))]:
            db.por_destino(c, cod)
    else:
        c.execute("UPDATE destinos SET ativo=0 WHERE pais=?", (p,))
    c.commit()
    return jsonify(ok=True)


@app.post("/api/regras")
def regras():
    c, x = con(), request.get_json()
    novo = db.ajustes(c)
    for k, v in x.items():
        if k in db.LIMITES:
            lo, hi = db.LIMITES[k]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                return jsonify(erro=f"Use um número de {lo} a {hi}.", campo=k), 400
        elif k == "casa":
            if v not in catalogo.BUSER and v != "":
                abort(400)
        elif isinstance(db.AJUSTES.get(k), bool):
            v = bool(v)
        else:
            abort(400)
        novo[k] = v
    if novo["dias_min"] > novo["dias_max"]:
        return jsonify(erro="A viagem mais curta não pode ser maior que a mais longa.", campo="dias_min"), 400
    if novo["antecedencia"] >= novo["janela"]:
        return jsonify(erro="O início da janela precisa vir antes do fim.", campo="antecedencia"), 400
    for k in x:
        db.gravar(c, k, novo[k])
    c.commit()
    return jsonify(ok=True)


@app.post("/api/buscar")
def buscar():
    if buscando():
        return jsonify(erro="Já há uma busca em andamento."), 409
    if db.ler(con(), "_demo"):
        return jsonify(erro="Na demonstração não há busca de verdade."), 409
    subprocess.Popen([sys.executable, "-m", "passagens", "buscar", "--manual"], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return jsonify(ok=True)


@app.post("/api/conferir")
def conferir():
    x = request.get_json()
    chave = [str(x.get(k, "")) for k in ("origem", "destino", "ida", "volta")]
    if not con().execute("SELECT 1 FROM precos WHERE origem=? AND destino=? AND ida=? AND volta=? LIMIT 1", chave).fetchone():
        abort(404)
    if db.ler(con(), "_demo"):
        return jsonify(erro="Na demonstração não há consulta de verdade."), 409
    try:
        return jsonify(resultado=robo.conferir(*chave))
    except robo.EmAndamento as e:
        return jsonify(erro=str(e)), 409
    except fontes.ErroFonte as e:
        return jsonify(erro=str(e)), 502


@app.post("/api/email-teste")
def email_teste():
    try:
        correio.teste()
    except correio.SemEmail as e:
        return jsonify(erro=str(e)), 400
    except Exception as e:
        return jsonify(erro=f"O servidor de email recusou: {str(e)[:200]}"), 502
    return jsonify(ok=True)
