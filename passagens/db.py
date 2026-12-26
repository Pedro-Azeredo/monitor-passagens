"""Histórico em SQLite: preços, regras, lugares escolhidos e avisos enviados."""
import json
import sqlite3
from datetime import datetime, timedelta

from . import catalogo, config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS ajustes(chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS origens(codigo TEXT PRIMARY KEY, cidade TEXT, tp TEXT, ativo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS destinos(codigo TEXT PRIMARY KEY, cidade TEXT, pais TEXT, tp TEXT,
  ativo INTEGER DEFAULT 1, teto INTEGER);
CREATE TABLE IF NOT EXISTS lugares(codigo TEXT PRIMARY KEY, cidade TEXT, pais TEXT);
CREATE TABLE IF NOT EXISTS precos(
  dia TEXT, origem TEXT, destino TEXT, ida TEXT, volta TEXT, fonte TEXT,
  preco INTEGER, visto TEXT, cia TEXT, escalas INTEGER, minutos INTEGER, link TEXT, minimo INTEGER,
  PRIMARY KEY(dia, origem, destino, ida, volta, fonte));
CREATE INDEX IF NOT EXISTS i_rota ON precos(origem, destino, dia);
CREATE TABLE IF NOT EXISTS historico_google(
  origem TEXT, destino TEXT, ida TEXT, volta TEXT, dia TEXT, preco INTEGER,
  PRIMARY KEY(origem, destino, ida, volta, dia));
CREATE TABLE IF NOT EXISTS faixa_google(
  origem TEXT, destino TEXT, ida TEXT, volta TEXT, baixo INTEGER, alto INTEGER, nivel TEXT, visto TEXT,
  PRIMARY KEY(origem, destino, ida, volta));
CREATE TABLE IF NOT EXISTS oferta_google(
  origem TEXT, destino TEXT, ida TEXT, volta TEXT, media INTEGER, visto TEXT,
  PRIMARY KEY(origem, destino, ida, volta));
CREATE TABLE IF NOT EXISTS publicacoes(url TEXT PRIMARY KEY, quando TEXT, titulo TEXT, site TEXT, serve INTEGER);
CREATE TABLE IF NOT EXISTS detalhes(
  origem TEXT, destino TEXT, ida TEXT, volta TEXT, visto TEXT, sem_voo INTEGER DEFAULT 0, dados TEXT,
  PRIMARY KEY(origem, destino, ida, volta));
CREATE TABLE IF NOT EXISTS terrestre(
  dia TEXT, de TEXT, para TEXT, data TEXT, onibus REAL, aviao REAL, PRIMARY KEY(dia, de, para, data));
CREATE TABLE IF NOT EXISTS chamadas(quando TEXT, tipo TEXT, rota TEXT, duracao INTEGER, ok INTEGER);
CREATE INDEX IF NOT EXISTS i_chamadas ON chamadas(tipo, quando);
CREATE TABLE IF NOT EXISTS buscas(id INTEGER PRIMARY KEY, inicio TEXT, fim TEXT, situacao TEXT, resumo TEXT);
CREATE TABLE IF NOT EXISTS avisos(id INTEGER PRIMARY KEY, quando TEXT, origem TEXT, destino TEXT,
  ida TEXT, volta TEXT, preco INTEGER, motivo TEXT);
CREATE TABLE IF NOT EXISTS saude(fonte TEXT PRIMARY KEY, falhas INTEGER, ultimo_ok TEXT, erro TEXT, avisado INTEGER);
"""

AJUSTES = {
    "dias_min": 7,             # duração mínima da viagem
    "dias_max": 30,            # duração máxima
    "antecedencia": 14,        # não olhar idas antes de N dias
    "janela": 200,             # olhar idas até N dias à frente (limite do calendário)
    "desconto_min": 15,        # % abaixo do melhor preço comum da rota
    "folga_google": 5,         # % abaixo da faixa normal do Google
    "queda_reaviso": 5,        # % de queda para avisar de novo a mesma rota
    "casa": "RIO",             # cidade onde a viagem começa de verdade
    "resumo_semanal": True,
    "sites_promo": True,       # avisar promoções publicadas em blogs
    "milhas": False,           # incluir as que só valem com milhas ou pontos
    "limite_mensal": 250,      # usado só se a SerpApi não informar o saldo
}
LIMITES = {"dias_min": (1, 60), "dias_max": (1, 60), "antecedencia": (1, 150), "janela": (30, 200),
           "desconto_min": (5, 60), "folga_google": (0, 40), "queda_reaviso": (1, 40),
           "limite_mensal": (10, 100000)}

# Fontes que vêm do Google Flights e, portanto, são comparáveis entre si
GOOGLE = ("google", "calendario", "promocao")


def agora():
    return datetime.now().isoformat(timespec="seconds")


def hoje():
    return datetime.now().date().isoformat()


def dias_atras(n):
    return (datetime.now().date() - timedelta(days=n)).isoformat()


def abrir(caminho=None):
    if caminho is None:
        config.DADOS.mkdir(parents=True, exist_ok=True)
        caminho = config.DADOS / "passagens.db"
    con = sqlite3.connect(caminho, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(ESQUEMA)
    if "minimo" not in {r["name"] for r in con.execute("PRAGMA table_info(precos)")}:
        con.execute("ALTER TABLE precos ADD COLUMN minimo INTEGER")     # base criada pela versão 1.0
    if not con.execute("SELECT 1 FROM ajustes WHERE chave='_iniciado'").fetchone():
        for c in catalogo.ORIGENS_INICIAIS:
            por_origem(con, c)
        for c in catalogo.DESTINOS_INICIAIS:
            por_destino(con, c)
        gravar(con, "_iniciado", agora())
    con.commit()
    return con


def ler(con, chave, padrao=None):
    r = con.execute("SELECT valor FROM ajustes WHERE chave=?", (chave,)).fetchone()
    return json.loads(r[0]) if r else AJUSTES.get(chave, padrao)


def gravar(con, chave, valor):
    con.execute("INSERT OR REPLACE INTO ajustes VALUES(?,?)", (chave, json.dumps(valor)))


def ajustes(con):
    return {k: ler(con, k) for k in AJUSTES}


def por_origem(con, codigo):
    cidade, tp = catalogo.ORIGENS[codigo]
    con.execute("INSERT INTO origens VALUES(?,?,?,1) ON CONFLICT(codigo) DO UPDATE SET ativo=1",
                (codigo, cidade, tp))


def por_destino(con, codigo):
    cidade, pais, tp = catalogo.achar(codigo)
    con.execute("INSERT INTO destinos VALUES(?,?,?,?,1,NULL) ON CONFLICT(codigo) DO UPDATE SET ativo=1",
                (codigo, cidade, pais, tp))


def origens(con, so_ativas=True):
    q = "SELECT * FROM origens" + (" WHERE ativo=1" if so_ativas else "") + " ORDER BY rowid"
    return [dict(r) for r in con.execute(q)]


def destinos(con, so_ativos=True):
    q = "SELECT * FROM destinos" + (" WHERE ativo=1" if so_ativos else "") + " ORDER BY rowid"
    return [dict(r) for r in con.execute(q)]


def nome(con, codigo):
    for tab in ("origens", "destinos", "lugares"):
        r = con.execute(f"SELECT cidade FROM {tab} WHERE codigo=?", (codigo,)).fetchone()
        if r:
            return r[0]
    achado = catalogo.achar(codigo)
    return achado[0] if achado else codigo


def guardar_preco(con, p):
    """Grava um preço. Em `preco` fica o mais recente do dia; em `minimo`, o menor
    que apareceu, para uma promoção que durou só a madrugada não sumir do histórico."""
    con.execute(
        """INSERT INTO precos(dia,origem,destino,ida,volta,fonte,preco,visto,cia,escalas,minutos,link,minimo)
           VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12,?7)
           ON CONFLICT(dia,origem,destino,ida,volta,fonte) DO UPDATE SET preco=excluded.preco, visto=excluded.visto,
             cia=excluded.cia, escalas=excluded.escalas, minutos=excluded.minutos, link=excluded.link,
             minimo=MIN(COALESCE(precos.minimo, precos.preco), excluded.preco)""",
        (p.get("dia") or hoje(), p["origem"], p["destino"], p["ida"], p["volta"], p["fonte"],
         int(round(p["preco"])), p.get("visto") or agora(), p.get("cia"), p.get("escalas"),
         p.get("minutos"), p.get("link")))


def chamada(con, tipo, rota="", duracao=None, ok=True):
    con.execute("INSERT INTO chamadas VALUES(?,?,?,?,?)", (agora(), tipo, rota, duracao, int(ok)))
    con.commit()


def limpar(con):
    """Apaga preços de viagens que já passaram há 30 dias."""
    for t in ("precos", "historico_google", "faixa_google", "oferta_google", "detalhes"):
        con.execute(f"DELETE FROM {t} WHERE ida < ?", (dias_atras(30),))
    con.execute("DELETE FROM chamadas WHERE quando < ?", (dias_atras(90),))
    con.execute("DELETE FROM publicacoes WHERE quando < ?", (dias_atras(90),))
