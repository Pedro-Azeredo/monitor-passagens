"""Monta e envia os emails (texto + HTML, com os gráficos embutidos)."""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from . import analise as a, catalogo, config, db, grafico

env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=True,
                  trim_blocks=True, lstrip_blocks=True)
env.globals.update(reais=a.reais, data=a.data_curta, dias=a.dias_viagem, horas=a.horas)


class SemEmail(Exception):
    pass


def enviar(assunto, texto, html, imagens=()):
    s = config.segredos()
    if not (s.get("SMTP_USUARIO") and s.get("SMTP_SENHA") and s.get("EMAIL_PARA")):
        raise SemEmail("Email não configurado: faltam SMTP_USUARIO, SMTP_SENHA ou EMAIL_PARA")
    m = mensagem(assunto, texto, html, imagens, s["SMTP_USUARIO"], s["EMAIL_PARA"])
    ctx, porta = ssl.create_default_context(), int(s["SMTP_PORTA"])
    if porta == 465:
        with smtplib.SMTP_SSL(s["SMTP_HOST"], porta, context=ctx, timeout=40) as c:
            c.login(s["SMTP_USUARIO"], s["SMTP_SENHA"])
            c.send_message(m)
    else:
        with smtplib.SMTP(s["SMTP_HOST"], porta, timeout=40) as c:
            c.starttls(context=ctx)
            c.login(s["SMTP_USUARIO"], s["SMTP_SENHA"])
            c.send_message(m)


def mensagem(assunto, texto, html, imagens, de, para):
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = assunto, f"Monitor de passagens <{de}>", para
    m.set_content(texto)
    ids = {nome: make_msgid(domain="passagens.local") for nome, _ in imagens}
    for nome, cid in ids.items():
        html = html.replace(f"cid:{nome}", "cid:" + cid[1:-1])
    m.add_alternative(html, subtype="html")
    for nome, png in imagens:
        m.get_payload()[1].add_related(png, "image", "png", cid=ids[nome], filename=nome + ".png")
    return m


def _detalhe(con, p, razoes):
    """Tudo que o email mostra sobre uma passagem."""
    serie = a.serie_passagem(con, p["origem"], p["destino"], p["ida"], p["volta"])
    f = a.faixa(con, p["origem"], p["destino"], p["ida"], p["volta"])
    da_rota = len([1 for d, _ in serie if d < db.hoje()]) < 3
    if da_rota:         # quase sem histórico destas datas: mostra o melhor da rota, e o email avisa
        fontes = ("aviasales",) if p["fonte"] == "aviasales" else db.GOOGLE
        rota = a.melhor_por_dia(con, p["origem"], p["destino"], 30, fontes)
        serie, da_rota = (rota, True) if len(rota) > len(serie) else (serie, False)
    antes = [v for d, v in serie if d < db.hoje()]
    comum = a.median(antes) if antes else None
    terra = a.trecho_terrestre(con, p["origem"], p["ida"], p["volta"])
    # A mesma viagem saindo da outra origem, já com o trecho até lá
    outra = None
    for o in db.origens(con):
        if o["codigo"] == p["origem"]:
            continue
        q = a.melhor_agora(con, o["codigo"], p["destino"])
        if q and (q["fonte"] == "aviasales") == (p["fonte"] == "aviasales"):
            t = a.trecho_terrestre(con, q["origem"], q["ida"], q["volta"])
            q = {**q, "cidade": o["cidade"], "terra": t, "total": a.total(q, t)}
            if outra is None or q["total"] < outra["total"]:
                outra = q
    det = a.detalhes(con, p) or {}
    lugar = con.execute("SELECT pais FROM destinos WHERE codigo=? UNION SELECT pais FROM lugares WHERE codigo=?",
                        (p["destino"], p["destino"])).fetchone()
    return {**p, "detalhes": det, "cor": catalogo.VISUAL.get(lugar["pais"] if lugar else None, ("#1b2733",))[0],
            "de": db.nome(con, p["origem"]), "para": db.nome(con, p["destino"]), "razoes": razoes,
            "voo": a.voo_texto(p), "links": a.links(p), "terra": terra, "total": a.total(p, terra), "outra": outra,
            "longa": bool(p.get("minutos") and p["minutos"] >= 24 * 60),
            "queda": round((1 - p["preco"] / comum) * 100) if comum and p["preco"] < comum else None,
            "comum": comum, "serie": serie, "da_rota": da_rota, "faixa": (f["baixo"], f["alto"]) if f else None}


def aviso(con, boas):
    itens = [_detalhe(con, p, m) for p, m in boas]
    imagens = []
    for i, x in enumerate(itens):
        x["img"] = f"grafico{i}"
        imagens.append((x["img"], grafico.pontos(x["serie"], x["preco"], None if x["da_rota"] else x["faixa"])))
    p = itens[0]
    assunto = f"{p['de']} → {p['para']} por {a.reais(p['preco'])}"
    if p["queda"]:
        assunto += f", {p['queda']}% abaixo do comum"
    if len(itens) > 1:
        assunto += f" (+{len(itens) - 1})"
    linhas = []
    for x in itens:
        linhas += [f"{x['de']} → {x['para']}: {a.reais(x['preco'])} ida e volta",
                   f"{a.data_curta(x['ida'], True)} a {a.data_curta(x['volta'], True)}, {a.dias_viagem(x['ida'], x['volta'])} dias",
                   x["voo"], "Por que avisei: " + "; ".join(x["razoes"])]
        if x["terra"]:
            linhas.append(f"Com o trecho até {x['de']}: {a.reais(x['total'])}")
        linhas += [f"{n}: {u}" for n, u in x["links"]] + [""]
    return assunto, "\n".join(l for l in linhas if l is not None), env.get_template("email.html").render(
        tipo="aviso", itens=itens, demo=db.ler(con, "_demo")), imagens


def resumo(con):
    linhas = []
    for d in db.destinos(con):
        ops = []
        for o in db.origens(con):
            p = a.melhor_agora(con, o["codigo"], d["codigo"], 7)
            if p:
                t = a.trecho_terrestre(con, o["codigo"], p["ida"], p["volta"])
                ref = a.referencia(con, o["codigo"], d["codigo"])
                ops.append({**p, "de": o["cidade"], "terra": t, "total": a.total(p, t), "link": a.links(p)[0][1],
                            "dif": round((p["preco"] / ref - 1) * 100) if ref and p["fonte"] != "aviasales" else None})
        if ops:
            linhas.append({**min(ops, key=lambda x: x["total"]), "para": d["cidade"], "pais": d["pais"]})
    if not linhas:
        return None
    linhas.sort(key=lambda x: x["total"])
    texto = "\n".join(f"{x['para']}: {a.reais(x['preco'])} saindo de {x['de']}, "
                      f"{a.data_curta(x['ida'])} a {a.data_curta(x['volta'])}" for x in linhas)
    return "Resumo da semana: o melhor preço de cada destino", texto, env.get_template("email.html").render(
        tipo="resumo", linhas=linhas, demo=db.ler(con, "_demo")), []


def publicadas(itens):
    n = len(itens)
    return (itens[0]["titulo"] if n == 1 else f"{n} promoções publicadas para os seus destinos",
            "\n\n".join(f"{x['titulo']}\n{x['site']}: {x['url']}" for x in itens),
            env.get_template("email.html").render(tipo="publicadas", itens=itens), [])


def falha(ruins):
    texto = "\n".join(f"{x['fonte']}: {x['erro']}" for x in ruins)
    return ("O monitor de passagens precisa de atenção", texto,
            env.get_template("email.html").render(tipo="falha", ruins=ruins), [])


def teste():
    enviar("Email de teste do monitor de passagens", "Funcionou. Os avisos de preço baixo vão chegar aqui.",
           env.get_template("email.html").render(tipo="teste"))
