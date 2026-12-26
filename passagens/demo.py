"""Base com preços SIMULADOS, para ver o painel e o email antes de ter as chaves."""
import json
import random
from datetime import date, timedelta

from . import db

BASE = {"LIS": 4300, "OPO": 4500, "MAD": 4200, "BCN": 4600, "MIA": 3300, "JFK": 3900, "MCO": 3600, "DUB": 5600}


def criar(caminho=None):
    con = db.abrir(caminho)
    rnd, h = random.Random(7), date.today()
    db.gravar(con, "_demo", True)
    for t in ("detalhes", "precos", "historico_google", "faixa_google", "terrestre", "avisos", "buscas"):
        con.execute(f"DELETE FROM {t}")
    for o, extra in (("GIG", 1.12), ("GRU", 1.0)):
        for d, base in BASE.items():
            ida = h + timedelta(days=rnd.randint(45, 150))
            volta = ida + timedelta(days=rnd.choice([9, 12, 15, 18]))
            i, v = ida.isoformat(), volta.isoformat()
            alvo, p = base * extra, base * extra * rnd.uniform(.97, 1.08)
            for k in range(30, -1, -1):
                p += (alvo - p) * .25 + rnd.gauss(0, base * .025)
                q = p * (.76 if (o, d) == ("GRU", "LIS") and k == 0 else 1)
                dia = (h - timedelta(days=k)).isoformat()
                db.guardar_preco(con, dict(dia=dia, visto=dia + "T19:20:00", origem=o, destino=d, ida=i, volta=v,
                                           fonte="google", preco=q, cia=rnd.choice(["TAP", "Iberia", "LATAM", "Azul"]),
                                           escalas=rnd.choice([0, 1, 1, 2]), minutos=rnd.randint(560, 1900)))
            con.execute("INSERT INTO faixa_google VALUES(?,?,?,?,?,?,?,?)",
                        (o, d, i, v, int(alvo * .93), int(alvo * 1.12), "typical", db.agora()))
    p = con.execute("SELECT * FROM precos WHERE origem='GRU' AND destino='LIS' AND dia=?", (db.hoje(),)).fetchone()
    i, v = date.fromisoformat(p["ida"]), date.fromisoformat(p["volta"])
    con.execute("INSERT OR REPLACE INTO detalhes VALUES('GRU','LIS',?,?,?,0,?)", (p["ida"], p["volta"], db.agora(), json.dumps({
        "ida": {"sai": f"{i} 17:45", "chega": f"{i + timedelta(days=1)} 11:50", "minutos": p["minutos"],
                "voos": ["LATAM LA 8000", "Iberia IB 3110"], "escalas": [{"codigo": "MAD", "minutos": 130, "noite": False}]},
        "volta": {"sai": f"{v} 12:10", "chega": f"{v} 21:55", "minutos": 825, "voos": ["TAP TP 87"], "escalas": []},
        "bagagem": ["1 mala de mão inclusa", "1ª mala despachada: R$ 480"],
        "vendedores": [{"nome": "Agência Exemplo", "preco": p["preco"], "cia": False, "tarifa": None, "bagagem": []},
                       {"nome": "Companhia Exemplo", "preco": p["preco"] + 212, "cia": True, "tarifa": "Economy Light",
                        "bagagem": ["1 mala de mão inclusa"]}]}, ensure_ascii=False)))
    con.execute("DELETE FROM precos WHERE origem='GIG' AND destino='BCN'")
    con.execute("UPDATE precos SET fonte='aviasales', minutos=NULL, link='https://www.aviasales.com/search/exemplo' WHERE origem='GIG' AND destino='DUB'")
    for de, para in (("RIO", "SAO"), ("SAO", "RIO")):
        for k in range(3):
            con.execute("INSERT OR REPLACE INTO terrestre VALUES(?,?,?,?,?,?)",
                        (db.hoje(), de, para, (h + timedelta(days=40 + k)).isoformat(), rnd.uniform(60, 110), rnd.uniform(230, 420)))
    con.execute("INSERT INTO buscas(inicio,fim,situacao,resumo) VALUES(?,?,'ok','demonstração')", (db.agora(), db.agora()))
    p = con.execute("SELECT * FROM precos WHERE origem='GRU' AND destino='LIS' AND dia=?", (db.hoje(),)).fetchone()
    con.execute("INSERT INTO avisos(quando,origem,destino,ida,volta,preco,motivo) VALUES(?,?,?,?,?,?,?)",
                (db.agora(), "GRU", "LIS", p["ida"], p["volta"], p["preco"], "simulado"))
    con.execute("INSERT OR REPLACE INTO publicacoes VALUES('https://example.com/','%s','Voos para Madri a partir de R$ 2.900 (exemplo simulado)','Blog de exemplo',1)" % db.agora())
    con.commit()
    return con
