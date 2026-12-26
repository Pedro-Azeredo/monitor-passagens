"""Decide o que é preço bom e monta as séries dos gráficos."""
import json
import re
from datetime import date, datetime, timedelta
from statistics import median

from . import catalogo, db

MARCAS = ",".join("?" * len(db.GOOGLE))
MIN_DIAS_HISTORICO = 8


def melhor_por_dia(con, origem, destino, dias=30, fontes=db.GOOGLE):
    """Menor preço que a rota teve em cada dia, em qualquer data de viagem."""
    m = ",".join("?" * len(fontes))
    return [(r[0], r[1]) for r in con.execute(
        f"SELECT dia, MIN(COALESCE(minimo, preco)) FROM precos WHERE origem=? AND destino=? AND dia>=? AND fonte IN ({m}) "
        "GROUP BY dia ORDER BY dia", (origem, destino, db.dias_atras(dias), *fontes))]


def serie_passagem(con, origem, destino, ida, volta, dias=30):
    """Preço de uma mesma passagem (mesmas datas), dia a dia.

    Junta o histórico que o Google informa com o que o bot coletou; no mesmo
    dia, vale o que o bot viu.
    """
    ch = (origem, destino, ida, volta, db.dias_atras(dias))
    s = {r[0]: r[1] for r in con.execute(
        "SELECT dia, preco FROM historico_google WHERE origem=? AND destino=? AND ida=? AND volta=? AND dia>=?", ch)}
    # consulta ao vivo vale mais que calendário/promoção no mesmo dia
    s.update({r[0]: r[1] for r in con.execute(
        f"SELECT dia, COALESCE(MAX(CASE WHEN fonte='google' THEN x END), MIN(x)) FROM "
        "(SELECT *, CASE WHEN dia=date('now','localtime') THEN preco ELSE COALESCE(minimo, preco) END x FROM precos) "
        f"WHERE origem=? AND destino=? AND ida=? AND volta=? AND dia>=? AND fonte IN ({MARCAS}) GROUP BY dia",
        (*ch, *db.GOOGLE))})
    return sorted(s.items())


def faixa(con, origem, destino, ida, volta):
    r = con.execute("SELECT * FROM faixa_google WHERE origem=? AND destino=? AND ida=? AND volta=?",
                    (origem, destino, ida, volta)).fetchone()
    return dict(r) if r else None


def melhor_agora(con, origem, destino, dias=2):
    """Melhor preço recente da rota.

    O do radar, ainda não confirmado, só passa na frente do Google se for
    claramente mais barato.
    """
    g = melhor_da_fonte(con, origem, destino, db.GOOGLE, dias)
    r = melhor_da_fonte(con, origem, destino, ("aviasales",), 1)
    if g and r:
        return r if r["preco"] < g["preco"] * .97 else g
    return g or r or melhor_da_fonte(con, origem, destino, db.GOOGLE, 7)


def minutos_da_rota(con, origem, destino):
    """Menor tempo de ida visto na rota, para quando a oferta não informa o seu."""
    return con.execute("SELECT MIN(minutos) FROM precos WHERE origem=? AND destino=? AND minutos>0 AND dia>=?",
                       (origem, destino, db.dias_atras(60))).fetchone()[0]


def detalhes(con, p):
    """Voos, bagagem e vendedores guardados na última consulta ao vivo desta passagem."""
    r = con.execute("SELECT * FROM detalhes WHERE origem=? AND destino=? AND ida=? AND volta=? AND sem_voo=0",
                    (p["origem"], p["destino"], p["ida"], p["volta"])).fetchone()
    return {**json.loads(r["dados"]), "visto": r["visto"]} if r else None


def melhor_da_fonte(con, origem, destino, fontes, dias):
    """Para cada par de datas vale a observação mais nova, para um preço que já
    subiu não continuar aparecendo como o melhor. Do radar só conta a última
    varredura: o que saiu dela não está mais à venda por aquele preço.
    """
    aj = db.ajustes(con)
    corte = (db.ler(con, "_radar") or "") if fontes == ("aviasales",) else ""
    m = ",".join("?" * len(fontes))
    r = con.execute(
        f"""SELECT p.* FROM precos p JOIN (
              SELECT ida, volta, MAX(visto) v FROM precos
              WHERE origem=? AND destino=? AND dia>=? AND fonte IN ({m}) GROUP BY ida, volta) u
            ON p.ida=u.ida AND p.volta=u.volta AND p.visto=u.v
            WHERE p.origem=? AND p.destino=? AND p.fonte IN ({m}) AND p.ida>?
              AND julianday(p.volta)-julianday(p.ida) BETWEEN ? AND ? AND p.visto>=?
              AND NOT EXISTS (SELECT 1 FROM detalhes x WHERE x.sem_voo=1 AND x.visto>=? AND x.origem=p.origem
                AND x.destino=p.destino AND x.ida=p.ida AND x.volta=p.volta)
              AND NOT (p.fonte='aviasales' AND EXISTS (SELECT 1 FROM precos g WHERE g.fonte='google' AND g.dia>=?
                AND g.origem=p.origem AND g.destino=p.destino AND g.ida=p.ida AND g.volta=p.volta))
            ORDER BY p.preco, p.ida LIMIT 1""",
        (origem, destino, db.dias_atras(dias), *fontes, origem, destino, *fontes, db.hoje(),
         aj["dias_min"], aj["dias_max"], corte, db.dias_atras(1), db.dias_atras(1))).fetchone()
    return dict(r) if r else None


def referencia(con, origem, destino, fontes=db.GOOGLE, minimo_dias=MIN_DIAS_HISTORICO):
    """Mediana do 'melhor do dia' nos 30 dias anteriores; None se faltar histórico."""
    s = [p for d, p in melhor_por_dia(con, origem, destino, 30, fontes) if d < db.hoje()]
    return median(s) if len(s) >= minimo_dias else None


def motivos(con, p, aj=None):
    """Lista de razões para considerar `p` um preço muito bom (vazia = normal)."""
    aj = aj or db.ajustes(con)
    fontes = ("aviasales",) if p["fonte"] == "aviasales" else db.GOOGLE
    r = []
    d = con.execute("SELECT teto FROM destinos WHERE codigo=?", (p["destino"],)).fetchone()
    if d and d["teto"] and p["preco"] <= d["teto"]:
        r.append(f"está dentro do seu teto de {reais(d['teto'])}")
    f = faixa(con, p["origem"], p["destino"], p["ida"], p["volta"])
    if f and f["baixo"] and fontes == db.GOOGLE and p["preco"] <= f["baixo"] * (1 - aj["folga_google"] / 100):
        r.append(f"o Google considera normal de {reais(f['baixo'])} a {reais(f['alto'])} nessas datas")
    of = con.execute("SELECT media FROM oferta_google WHERE origem=? AND destino=? AND ida=? AND volta=? AND visto>=?",
                     (p["origem"], p["destino"], p["ida"], p["volta"], db.dias_atras(1))).fetchone()
    if of and of["media"] and p["preco"] <= of["media"] * (1 - aj["desconto_min"] / 100):
        r.append(f"está {round((1 - p['preco'] / of['media']) * 100)}% abaixo da média do Google para essa viagem ({reais(of['media'])})")
    ref = referencia(con, p["origem"], p["destino"], fontes)
    if ref and p["preco"] <= ref * (1 - aj["desconto_min"] / 100):
        r.append(f"está {round((1 - p['preco'] / ref) * 100)}% abaixo do melhor preço comum dessa rota em 30 dias")
    return r


def ja_avisado(con, p, aj=None, dias=10):
    """Mesma rota avisada há pouco só volta a avisar se cair mais."""
    aj = aj or db.ajustes(con)
    r = con.execute("SELECT MIN(preco) m FROM avisos WHERE origem=? AND destino=? AND quando>=?",
                    (p["origem"], p["destino"], db.dias_atras(dias))).fetchone()
    return r["m"] is not None and p["preco"] > r["m"] * (1 - aj["queda_reaviso"] / 100)


def trecho_terrestre(con, origem, ida, volta, casa=None):
    """Custo Rio-São Paulo para quem embarca longe de casa.

    Ida na véspera e volta no dia seguinte ao retorno: é a combinação que
    funciona para qualquer horário de voo. None quando não há trecho.
    """
    casa = casa or db.ler(con, "casa")
    r = con.execute("SELECT tp FROM origens WHERE codigo=?", (origem,)).fetchone()
    tp = r["tp"] if r else catalogo.ORIGENS.get(origem, (None, None))[1]
    if tp == casa or tp not in catalogo.BUSER or casa not in catalogo.BUSER:
        return None
    d1 = (date.fromisoformat(ida) - timedelta(days=1)).isoformat()
    d2 = (date.fromisoformat(volta) + timedelta(days=1)).isoformat()
    saida = {"de": casa, "para": tp, "data_ida": d1, "data_volta": d2, "estimado": False}
    for modo in ("onibus", "aviao"):
        partes = []
        for de, para, dia in ((casa, tp, d1), (tp, casa, d2)):
            x = con.execute(f"SELECT {modo} v FROM terrestre WHERE de=? AND para=? AND data=? AND {modo} IS NOT NULL "
                            "ORDER BY dia DESC LIMIT 1", (de, para, dia)).fetchone()
            v = x["v"] if x else None
            if v is None:
                vs = [y["v"] for y in con.execute(
                    f"SELECT {modo} v FROM terrestre WHERE de=? AND para=? AND {modo} IS NOT NULL AND dia>=?",
                    (de, para, db.dias_atras(30)))]
                v = median(vs) if vs else None
                if modo == "onibus" and v is not None:
                    saida["estimado"] = True
            partes.append(v)
        saida[modo] = round(sum(partes)) if None not in partes else None
    return saida if saida["onibus"] is not None or saida["aviao"] is not None else None


def total(p, terra):
    """Preço porta a porta: voo + ônibus até o aeroporto de outra cidade."""
    return p["preco"] + (terra["onibus"] or terra["aviao"] if terra else 0)


# ---------- textos ----------
MES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def reais(v):
    return "R$ " + f"{int(round(v)):,}".replace(",", ".")


def data_curta(iso, ano=False):
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {MES[d.month - 1]}" + (f" {d.year}" if ano else "")


def horas(minutos):
    return f"{minutos // 60}h{minutos % 60:02d}" if minutos else None


def dias_viagem(ida, volta):
    return (date.fromisoformat(volta) - date.fromisoformat(ida)).days


def cia_nome(c):
    return catalogo.CIAS.get(c, c)


def voo_texto(p):
    """'TAP, 1 escala, 14h20 na ida' com o que a fonte informou."""
    t = []
    if p.get("cia"):
        t.append(cia_nome(p["cia"]))
    if p.get("escalas") is not None:
        t.append("direto" if p["escalas"] == 0 else f"{p['escalas']} escala" + ("s" if p["escalas"] > 1 else ""))
    if p.get("minutos"):
        t.append(f"{horas(p['minutos'])} na ida")
    return ", ".join(t)


def links(p):
    """Busca já preenchida nos sites, para comparar antes de comprar."""
    o, d, i, v = p["origem"], p["destino"], p["ida"], p["volta"]
    curto = lambda x: datetime.fromisoformat(x).strftime("%y%m%d")
    radar = p["fonte"] == "aviasales"
    google = (None if radar else p.get("link")) or ("https://www.google.com/travel/flights?hl=pt-BR&curr=BRL&q="
                              f"Flights%20from%20{o}%20to%20{d}%20on%20{i}%20through%20{v}")
    return ([("Aviasales", p["link"])] if radar and p.get("link") else []) + [
        ("Google Flights", google),
        ("Skyscanner", f"https://www.skyscanner.com.br/transporte/passagens-aereas/{o.lower()}/{d.lower()}/{curto(i)}/{curto(v)}/"),
        ("Kayak", f"https://www.kayak.com.br/flights/{o}-{d}/{i}/{v}?sort=price_a"),
        ("Decolar", f"https://www.decolar.com/shop/flights/results/roundtrip/{o}/{d}/{i}/{v}/1/0/0"),
    ]


# ---------- bagagem ----------
_BAGAGEM = (    # o Google responde às vezes em inglês, mesmo pedindo português
    (r"^(\d+) free carry-ons?$", lambda m: f"{m[1]} mala de mão inclusa"),
    (r"^no checked bags?$", lambda m: "Não permite despachar mala"),
    (r"^checked baggage (?:not included|for a fee)$", lambda m: "Mala despachada paga à parte"),
    (r"^carry-on (?:bag )?(?:not included|for a fee)$", lambda m: "Mala de mão paga à parte"),
    (r"^(\d)(?:st|nd|rd|th) checked bag(?: up to (\d+) kg)? free$",
     lambda m: f"{m[1]}ª mala despachada inclusa" + (f", até {m[2]} kg" if m[2] else "")),
    (r"^(\d)(?:st|nd|rd|th) checked bag: ?(?:R\$ ?)?([\d.,]+)(?:-([\d.,]+))?$",
     lambda m: f"{m[1]}ª mala despachada: R$ {m[2]}" + (f" a R$ {m[3]}" if m[3] else "")),
    (r"^bag and fare conditions depend on the return flight$", lambda m: ""),
)


def bagagem_texto(t):
    t = (t or "").strip()
    for padrao, traduzir in _BAGAGEM:
        m = re.match(padrao, t, re.I)
        if m:
            return traduzir(m)
    return t


def bagagem_resumo(linhas):
    """'mala inclusa', 'mala à parte' ou None quando a fonte não diz."""
    t = " ".join(linhas or []).lower()
    if re.search(r"mala despachada inclusa|despachad\w* (gratuit|gr[aá]tis|inclu)", t):
        return "mala inclusa"
    return "mala à parte" if re.search(r"despachad|despachar|checked", t) else None
