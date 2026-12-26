"""Uma rodada de busca: radar, calendário, promoções, confirmação e avisos."""
import calendar
import fcntl
import json
import logging
import math
from datetime import date, datetime, timedelta

from . import analise, catalogo, config, correio, db, fontes

log = logging.getLogger("passagens")
MAX_POR_EMAIL = 4
MAX_ESTREIA = 8             # rotas sem preço nenhum que ganham uma varredura extra por rodada
INTERVALO = 2               # horas entre rodadas; o mesmo do passagens-busca.timer
SINAL = .92                 # queda que já vale gastar uma consulta para confirmar


def plano(por_dia):
    """Divide as consultas do dia: promoções primeiro, depois confirmação, e o resto varre datas."""
    promocoes = max(1, min(24 // INTERVALO, por_dia // 2)) if por_dia else 0
    confirmar = min(por_dia - promocoes, max(2, math.ceil(por_dia * .3)))
    return {"promocoes": promocoes, "confirmar": confirmar, "calendario": por_dia - promocoes - confirmar}


class EmAndamento(Exception):
    pass


class Rodada:
    def __init__(self, con, serp=None, tp=None, buser=None, blogs=None, enviar=correio.enviar, agora=None, manual=False):
        self.con, self.serp, self.tp, self.buser, self.blogs, self.enviar = con, serp, tp, buser, blogs, enviar
        self.manual, self.por_dia, self.resta, self.pedida = manual, 0, 0, False
        self.aj = db.ajustes(con)
        self.origens, self.destinos = db.origens(con), db.destinos(con)
        self.t = agora or datetime.now()
        h = self.t.date()
        self.inicio = h + timedelta(days=self.aj["antecedencia"])
        self.fim = min(h + timedelta(days=self.aj["janela"]), self.inicio + timedelta(days=199))
        self.saldo = 0
        self.n = {"precos": 0, "consultas": 0, "avisos": 0, "publicacoes": 0}

    # ---------- saúde das fontes ----------
    def ok(self, fonte):
        self.con.execute("INSERT OR REPLACE INTO saude VALUES(?,0,?,NULL,0)", (fonte, db.agora()))
        self.con.commit()

    def falha(self, fonte, erro):
        log.warning("%s", erro)
        r = self.con.execute("SELECT * FROM saude WHERE fonte=?", (fonte,)).fetchone()
        self.con.execute("INSERT OR REPLACE INTO saude VALUES(?,?,?,?,?)", (
            fonte, (r["falhas"] if r else 0) + 1, r["ultimo_ok"] if r else None, str(erro)[:300],
            r["avisado"] if r else 0))
        self.con.commit()

    # ---------- orçamento da SerpApi ----------
    def usadas(self, tipo=None, desde=None):
        q, v = "SELECT COUNT(*) FROM chamadas WHERE quando>=? AND tipo NOT IN ('radar', 'extra')", [desde or self.t.date().isoformat()]
        if tipo:
            q, v = q + " AND tipo=?", v + [tipo]
        return self.con.execute(q, v).fetchone()[0]

    def cota(self):
        """Quantas buscas pagas ainda cabem hoje, para o saldo durar até renovar."""
        self.por_dia = 0
        if not self.serp:
            return 0
        dia = self.t.date()
        guardada = db.ler(self.con, "_cota", {}) or {}
        try:
            resta, renova = self.serp.saldo()
        except fontes.ErroFonte as e:
            self.falha(self.serp.nome, e)
            if "401" in str(e) or "Invalid API key" in str(e):
                self.serp = None
                return 0
            resta, renova = None, None
        if resta is None:
            resta = max(0, self.aj["limite_mensal"] - self.usadas(desde=dia.replace(day=1).isoformat()))
        if guardada.get("dia") != dia.isoformat():
            fim_mes = dia.replace(day=calendar.monthrange(dia.year, dia.month)[1])
            faltam = max(1, ((renova if renova and renova > dia else fim_mes + timedelta(days=1)) - dia).days)
            guardada = {"dia": dia.isoformat(), "valor": max(1 if resta else 0, math.floor(resta / faltam))}
        guardada["resta"] = resta
        db.gravar(self.con, "_cota", guardada)
        self.con.commit()
        self.resta = resta
        self.por_dia = guardada["valor"]
        return min(resta, max(0, self.por_dia - self.usadas()))

    def pagar(self, tipo, rota, fn, duracao=None):
        """Executa uma consulta paga; devolve None se falhar."""
        if self.saldo <= 0 or not self.serp:
            return None
        self.saldo -= 1
        self.n["consultas"] += 1
        if self.pedida and tipo != "passagem":
            tipo = "extra"      # pedido da pessoa não come a cota automática do dia
        try:
            r = fn()
        except fontes.ErroFonte as e:
            self.n["falhas"] = self.n.get("falhas", 0) + 1
            db.chamada(self.con, tipo, rota, duracao, False)
            self.falha(self.serp.nome, e)
            if any(x in str(e) for x in ("401", "429", "run out", "Invalid API key")):
                self.saldo = 0      # insistir não resolve nesta rodada
            return None
        db.chamada(self.con, tipo, rota, duracao, True)
        self.ok(self.serp.nome)
        return r

    def guardar(self, lista):
        for p in lista:
            db.guardar_preco(self.con, p)
        self.n["precos"] += len(lista)
        self.con.commit()

    # ---------- etapas ----------
    def radar(self):
        """Travelpayouts: todas as rotas e datas, a cada rodada, de graça."""
        if not self.tp:
            return
        comeco = db.agora()
        meses = fontes.pares_de_meses(self.inicio, self.fim, self.aj["dias_max"])
        for o in self.origens:
            for d in self.destinos:
                try:
                    achados = self.tp.radar(o, d, meses, self.aj["dias_min"], self.aj["dias_max"])
                except fontes.ErroFonte as e:
                    self.falha(self.tp.nome, e)
                    db.chamada(self.con, "radar", ok=False)
                    return
                i, f = self.inicio.isoformat(), self.fim.isoformat()
                achados = [p for p in achados if i <= p["ida"] <= f]
                if achados:     # duração e link só da melhor, que é a que aparece no painel
                    b = min(range(len(achados)), key=lambda k: achados[k]["preco"])
                    try:
                        achados[b] = self.tp.detalhe(achados[b], o, d)
                    except fontes.ErroFonte as e:
                        log.warning("%s", e)
                self.guardar(achados)
        db.gravar(self.con, "_radar", comeco)
        db.chamada(self.con, "radar")
        self.ok(self.tp.nome)

    def faltam_promocoes(self):
        """Quantas consultas de promoção ainda precisam caber no resto do dia."""
        return max(0, plano(self.por_dia)["promocoes"] - self.usadas("promocao"))

    def promocoes(self):
        """Lista de promoções do Google: uma consulta cobre todas as origens e destinos."""
        if self.saldo < 1:
            return
        ultima = self.con.execute("SELECT MAX(quando) FROM chamadas WHERE tipo='promocao'").fetchone()[0]
        horas = (self.t - datetime.fromisoformat(ultima)).total_seconds() / 3600 if ultima else 99
        if horas < (1 if self.manual else 24 / max(1, plano(self.por_dia)["promocoes"]) - .5):
            return
        r = self.pagar("promocao", "", lambda: self.serp.promocoes(
            [o["codigo"] for o in self.origens], self.inicio.isoformat(), self.fim.isoformat(),
            self.aj["dias_min"], self.aj["dias_max"]))
        ativos = {d["codigo"] for d in self.destinos}
        paises = {d["pais"] for d in self.destinos}
        origens = {o["codigo"] for o in self.origens}
        bons = []
        for p in r or []:
            if p["origem"] not in origens or not (p["destino"] in ativos or p["pais"] in paises):
                continue
            # aeroporto desligado de propósito no painel não volta pela porta dos fundos
            if p["destino"] not in ativos and self.con.execute(
                    "SELECT 1 FROM destinos WHERE codigo=? AND ativo=0", (p["destino"],)).fetchone():
                continue
            if p["destino"] not in ativos:
                self.con.execute("INSERT OR REPLACE INTO lugares VALUES(?,?,?)", (p["destino"], p["cidade"], p["pais"]))
            if p.get("media"):
                self.con.execute("INSERT OR REPLACE INTO oferta_google VALUES(?,?,?,?,?,?)",
                                 (p["origem"], p["destino"], p["ida"], p["volta"], int(p["media"]), db.agora()))
            bons.append(p)
        self.guardar(bons)

    def duracoes(self):
        a, b = self.aj["dias_min"], self.aj["dias_max"]
        return sorted({x for x in (7, 10, 15, 21, 28) if a <= x <= b} | {a})

    def fila_calendario(self):
        """Rotas mais atrasadas primeiro; em cada uma, a duração menos vista."""
        fila = []
        for o in self.origens:
            for d in self.destinos:
                rota = f"{o['codigo']}-{d['codigo']}"
                ult = {r["duracao"]: r["q"] for r in self.con.execute(
                    "SELECT duracao, MAX(quando) q FROM chamadas WHERE tipo IN ('calendario','extra') AND rota=? GROUP BY duracao", (rota,))}
                dur = min(self.duracoes(), key=lambda x: (ult.get(x, ""), x))
                fila.append((max(ult.values(), default=""), rota, o["codigo"], d["codigo"], dur))
        # empate (primeiro dia): alterna os destinos em vez de esgotar uma origem
        ordem = {d["codigo"]: i for i, d in enumerate(self.destinos)}
        fila.sort(key=lambda x: (x[0], ordem[x[3]]))
        return fila

    def estreia(self):
        """Rota sem preço de fonte nenhuma ganha uma varredura na hora.

        Fica fora da cota do dia, mas só acontece uma vez por rota e enquanto
        houver folga no mês.
        """
        if not self.serp:
            return
        feitas = 0
        for _, rota, o, d, dur in self.fila_calendario():
            if feitas >= MAX_ESTREIA or self.resta - self.n["consultas"] <= 40:
                break
            if analise.melhor_agora(self.con, o, d) or self.con.execute(
                    "SELECT 1 FROM chamadas WHERE tipo IN ('calendario','extra') AND ok=1 AND rota=?", (rota,)).fetchone():
                continue
            feitas += 1
            guardado, self.saldo = self.saldo, 1
            r = self.pagar("extra", rota, lambda: self.serp.calendario(
                o, d, self.inicio.isoformat(), self.fim.isoformat(), dur), dur)
            self.saldo = guardado
            if r is None:       # falhou: não insiste nas outras
                break
            self.guardar(r)

    def calendarios(self, quantos):
        for _, rota, o, d, dur in self.fila_calendario()[:max(0, quantos)]:
            self.guardar(self.pagar("calendario", rota, lambda: self.serp.calendario(
                o, d, self.inicio.isoformat(), self.fim.isoformat(), dur), dur) or [])

    def candidatas(self):
        """Passagens que merecem uma consulta ao vivo, das mais promissoras para as menos.

        Cada fonte é comparada com o próprio histórico. "Forte" é: dentro do
        teto, promoção listada pelo Google ou queda clara diante do comum.
        """
        pares = {(o["codigo"], d["codigo"]) for o in self.origens for d in self.destinos}
        pares |= {(r["origem"], r["destino"]) for r in self.con.execute(
            "SELECT DISTINCT p.origem, p.destino FROM precos p JOIN lugares l ON l.codigo=p.destino WHERE p.dia=?",
            (db.hoje(),)) if self.rota_ligada(r["origem"], r["destino"])}
        limite = (datetime.now() - timedelta(hours=10)).isoformat(timespec="seconds")
        lista = []
        for o, d in sorted(pares):
            feitas = [r["rota"] for r in self.con.execute(
                "SELECT rota FROM chamadas WHERE tipo='passagem' AND quando>=? AND rota LIKE ?", (limite, f"{o}-{d} %"))]
            if len(feitas) >= 2:    # radar insistindo num preço que não existe mais
                continue
            for grupo in (("promocao",), ("calendario", "google"), ("aviasales",)):
                p = analise.melhor_da_fonte(self.con, o, d, grupo, 0 if grupo[0] != "aviasales" else 1)
                if not p or p["fonte"] == "google" or f"{o}-{d} {p['ida']} {p['volta']}" in feitas:
                    continue
                ref = analise.referencia(self.con, o, d, ("aviasales",) if grupo[0] == "aviasales" else db.GOOGLE, 3)
                nota = p["preco"] / ref if ref else 1.0
                bom = bool(analise.motivos(self.con, p, self.aj))
                if bom or nota <= SINAL:
                    lista.append(((not bom, round(nota, 2), p["preco"]), p))
        vistos, saida = set(), []
        for _, p in sorted(lista, key=lambda x: x[0]):
            if (p["origem"], p["destino"]) not in vistos:      # uma por rota em cada rodada
                vistos.add((p["origem"], p["destino"]))
                saida.append(p)
        return saida

    def confirmar(self, p):
        """Preço ao vivo + faixa normal + histórico das mesmas datas.

        Devolve o preço, None se não há mais voo, ou False se a consulta falhou.
        """
        antes = self.n["falhas"] = self.n.get("falhas", 0)
        chave = (p["origem"], p["destino"], p["ida"], p["volta"])
        r = self.pagar("passagem", f"{chave[0]}-{chave[1]} {chave[2]} {chave[3]}",
                       lambda: self.serp.passagem(*chave))
        if not r:
            if self.n["falhas"] > antes:
                return False
            self.con.execute("INSERT OR REPLACE INTO detalhes VALUES(?,?,?,?,?,1,'{}')", (*chave, db.agora()))
            self.con.commit()
            return None
        self.anotar(chave, r["detalhes"])
        self.guardar([r])
        self.con.execute("INSERT OR REPLACE INTO faixa_google VALUES(?,?,?,?,?,?,?,?)",
                         (*chave, r["baixo"], r["alto"], r["nivel"], db.agora()))
        self.con.executemany("INSERT OR REPLACE INTO historico_google VALUES(?,?,?,?,?,?)",
                             [(*chave, dia, preco) for dia, preco in r["historico"]])
        self.con.commit()
        return r

    def anotar(self, chave, dados):
        self.con.execute("INSERT OR REPLACE INTO detalhes VALUES(?,?,?,?,?,0,?)",
                         (*chave, db.agora(), json.dumps(dados, ensure_ascii=False)))
        self.con.commit()

    def completar(self, p):
        """Volta, bagagem e vendedores da passagem recém-confirmada. Gasta até 2 buscas."""
        chave, rota = (p["origem"], p["destino"], p["ida"], p["volta"]), f"{p['origem']}-{p['destino']}"
        dados = dict(p["detalhes"])
        r = self.pagar("detalhe", rota, self.serp.volta)
        if r and r[0]:
            dados["volta"] = r[0]
            v = self.pagar("detalhe", rota, lambda: self.serp.vendedores(r[1])) if r[1] else None
            if v:
                dados["vendedores"], dados["bagagem"] = v[0], v[1] or dados["bagagem"]
        self.anotar(chave, dados)

    def terrestre(self, passagens):
        """Preço do ônibus e do avião até a outra cidade, para as datas em jogo."""
        casa = self.aj["casa"]
        if not self.buser or casa not in catalogo.BUSER:
            return
        tps = {o["codigo"]: o["tp"] for o in self.origens}
        pedidos = []
        h = self.t.date()
        for p in passagens:
            tp = tps.get(p["origem"])
            if tp == casa or tp not in catalogo.BUSER:
                continue
            pedidos += [(casa, tp, date.fromisoformat(p["ida"]) - timedelta(days=1)),
                        (tp, casa, date.fromisoformat(p["volta"]) + timedelta(days=1))]
        for o in self.origens:      # amostra diária: base da estimativa para datas distantes
            if o["tp"] != casa and o["tp"] in catalogo.BUSER:
                pedidos += [(casa, o["tp"], h + timedelta(days=45)), (o["tp"], casa, h + timedelta(days=60))]
        for de, para, dia in dict.fromkeys(pedidos):
            if self.con.execute("SELECT 1 FROM terrestre WHERE dia=? AND de=? AND para=? AND data=?",
                                (db.hoje(), de, para, dia.isoformat())).fetchone():
                continue
            try:
                onibus, aviao = self.buser.precos(de, para, dia.isoformat())
            except fontes.ErroFonte as e:
                self.falha(self.buser.nome, e)
                return
            self.con.execute("INSERT OR REPLACE INTO terrestre VALUES(?,?,?,?,?,?)",
                             (db.hoje(), de, para, dia.isoformat(), onibus, aviao))
            self.con.commit()
            self.ok(self.buser.nome)

    # ---------- emails ----------
    def avisar(self, boas):
        novas = [(p, m) for p, m in boas if not analise.ja_avisado(self.con, p, self.aj)][:MAX_POR_EMAIL]
        if not novas:
            return
        self.terrestre([p for p, _ in novas])
        self.enviar(*correio.aviso(self.con, novas))
        for p, m in novas:
            self.con.execute("INSERT INTO avisos(quando,origem,destino,ida,volta,preco,motivo) VALUES(?,?,?,?,?,?,?)",
                             (db.agora(), p["origem"], p["destino"], p["ida"], p["volta"], p["preco"], "; ".join(m)))
        self.n["avisos"] = len(novas)
        self.con.commit()

    def ler_blogs(self):
        """Promoções publicadas: avisa as novas que falam dos lugares escolhidos."""
        if not self.blogs or not self.aj["sites_promo"]:
            return
        try:
            itens = self.blogs.ler()
        except fontes.ErroFonte as e:
            self.falha(self.blogs.nome, e)
            return
        self.ok(self.blogs.nome)
        ontem = (datetime.now() - timedelta(hours=36)).isoformat(timespec="seconds")
        novas = []
        for url, quando, titulo, site in itens:
            if self.con.execute("SELECT 1 FROM publicacoes WHERE url=?", (url,)).fetchone():
                continue
            serve = quando >= ontem and self.blogs.serve(titulo, self.destinos, self.aj["milhas"])
            novas.append((url, quando, titulo, site, int(serve)))
        boas = [dict(url=u, quando=q, titulo=t, site=s) for u, q, t, s, serve in novas if serve]
        if boas:
            self.enviar(*correio.publicadas(boas))
        # só marca como vista depois do email sair
        self.con.executemany("INSERT INTO publicacoes VALUES(?,?,?,?,?)", novas)
        self.n["publicacoes"] = len(boas)
        self.con.commit()

    def avisar_falhas(self):
        ruins = [dict(r) for r in self.con.execute("SELECT * FROM saude WHERE falhas>=3 AND avisado=0")]
        if ruins:
            self.enviar(*correio.falha(ruins))
            self.con.execute("UPDATE saude SET avisado=1 WHERE falhas>=3")
            self.con.commit()

    def resumo_semanal(self):
        """Domingo à noite, ou na primeira rodada depois dele se o servidor estava desligado."""
        if not self.aj["resumo_semanal"]:
            return
        dia = self.t.date()
        domingo = dia - timedelta(days=(dia.weekday() + 1) % 7)
        if domingo == dia and self.t.hour < 18:
            domingo -= timedelta(days=7)
        ultimo = db.ler(self.con, "_resumo")
        if ultimo is None:      # recém-instalado: espera o próximo domingo
            db.gravar(self.con, "_resumo", domingo.isoformat())
        elif ultimo < domingo.isoformat():
            msg = correio.resumo(self.con)
            if msg:
                self.enviar(*msg)
            db.gravar(self.con, "_resumo", domingo.isoformat())
        self.con.commit()

    def rota_ligada(self, o, d):
        desligado = self.con.execute("SELECT 1 FROM destinos WHERE codigo=? AND ativo=0", (d,)).fetchone()
        return o in {x["codigo"] for x in self.origens} and not desligado

    def conferir(self, p):
        """Pedido pelo painel, fora da cota do dia. Devolve 'ok' ou 'sem_voo'."""
        if not self.serp:
            raise fontes.ErroFonte("Falta a chave da SerpApi. Rode ./configurar.sh no servidor.")
        self.cota()
        if not self.serp:
            raise fontes.ErroFonte("A SerpApi recusou a chave. Rode ./configurar.sh no servidor.")
        if self.resta < 1:
            raise fontes.ErroFonte("As consultas do mês acabaram.")
        self.saldo, self.pedida = min(3, self.resta), True
        r = self.confirmar(p)
        if r is False:
            e = self.con.execute("SELECT erro FROM saude WHERE fonte=?", (fontes.SerpApi.nome,)).fetchone()
            raise fontes.ErroFonte(e["erro"] if e and e["erro"] else "O Google não respondeu.")
        if r:
            self.completar(r)
            self.terrestre([r])
        db.gravar(self.con, "_cota", {**db.ler(self.con, "_cota", {}), "resta": self.resta - self.n["consultas"]})
        self.con.commit()
        return "ok" if r else "sem_voo"

    # ---------- tudo junto ----------
    def rodar(self):
        if not self.origens or not self.destinos:
            return "nenhuma rota ligada no painel"
        if not self.serp and not self.tp:
            self.ler_blogs()        # não depende de chave
            raise fontes.ErroFonte("Nenhuma fonte de voos configurada: falta a chave da SerpApi ou o token da Travelpayouts")
        self.saldo = self.cota()
        self.radar()
        self.promocoes()
        self.estreia()

        # 1. Sinais fortes gastam consulta a qualquer hora, sem comer as próximas buscas de promoção
        boas = []
        for p in self.candidatas():
            r = self.confirmar(p) if self.saldo > self.faltam_promocoes() else False
            if r and self.saldo >= self.faltam_promocoes() + 2 and analise.motivos(self.con, r, self.aj):
                self.completar(r)       # vai virar email: vale saber bagagem e quem vende
            if r is False:      # sem saldo ou consulta falhou: melhor avisar com ressalva do que calar
                m = analise.motivos(self.con, p, self.aj)
                if m:
                    boas.append((p, m))

        # 2. O calendário anda no ritmo do dia; na última rodada usa o que sobrou
        ultima = self.t.hour >= 24 - INTERVALO
        livre = self.saldo - self.faltam_promocoes()
        if ultima:
            self.calendarios(livre)
        else:
            meta = plano(self.por_dia)["calendario"] * (self.t.hour // INTERVALO + 1) / (24 / INTERVALO)
            self.calendarios(min(livre, math.ceil(meta) - self.usadas("calendario")))
            for p in self.candidatas():     # o calendário pode ter achado algo agora
                if self.saldo <= self.faltam_promocoes():
                    break
                self.confirmar(p)

        # 3. Olha tudo que foi confirmado hoje, não só agora: se um email falhou,
        #    a rodada seguinte ainda consegue avisar.
        confirmadas = set()
        for r in self.con.execute("SELECT * FROM precos WHERE dia=? AND fonte='google' ORDER BY preco", (db.hoje(),)).fetchall():
            rota = (r["origem"], r["destino"])
            if rota in confirmadas or not self.rota_ligada(*rota):
                continue
            m = analise.motivos(self.con, dict(r), self.aj)
            if m:
                confirmadas.add(rota)       # uma por rota: a mais barata que passou na regra
                boas = [x for x in boas if (x[0]["origem"], x[0]["destino"]) != rota] + [(dict(r), m)]
        self.terrestre([])
        self.avisar(sorted(boas, key=lambda x: x[0]["preco"]))
        self.ler_blogs()
        self.resumo_semanal()
        self.avisar_falhas()
        db.limpar(self.con)
        self.con.commit()
        return "{precos} preços, {consultas} consultas ao Google, {avisos} avisos, {publicacoes} promoções de blogs".format(**self.n)


def montar(con, manual=False):
    s = config.segredos()
    return Rodada(con,
                  fontes.SerpApi(s["SERPAPI_KEY"]) if s.get("SERPAPI_KEY") else None,
                  fontes.Travelpayouts(s["TRAVELPAYOUTS_TOKEN"]) if s.get("TRAVELPAYOUTS_TOKEN") else None,
                  fontes.Buser(), fontes.Blogs(), manual=manual)


def rodar(manual=False):
    """Ponto de entrada do agendador. Só uma rodada por vez."""
    config.DADOS.mkdir(parents=True, exist_ok=True)
    with open(config.DADOS / "rodada.lock", "w") as trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise EmAndamento("Já existe uma busca em andamento") from None
        con = db.abrir()
        # sobra de uma rodada interrompida (queda de energia, por exemplo)
        con.execute("UPDATE buscas SET situacao='erro', resumo='interrompida' WHERE situacao='rodando'")
        i = con.execute("INSERT INTO buscas(inicio,situacao) VALUES(?,'rodando')", (db.agora(),)).lastrowid
        con.commit()
        try:
            resumo, sit = montar(con, manual).rodar(), "ok"
        except Exception as e:
            con.rollback()
            resumo, sit = fontes._sem_chave(e)[:300], "erro"
            log.exception("A busca falhou")
            _avisar_quebra(con, resumo)
        con.execute("UPDATE buscas SET fim=?, situacao=?, resumo=? WHERE id=?", (db.agora(), sit, resumo, i))
        con.commit()
        con.close()
        log.info("%s: %s", sit, resumo)
        return sit == "ok"


def conferir(origem, destino, ida, volta):
    """Pedido do painel: olha uma passagem ao vivo, com volta, bagagem e vendedores."""
    config.DADOS.mkdir(parents=True, exist_ok=True)
    with open(config.DADOS / "rodada.lock", "w") as trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise EmAndamento("Há uma busca em andamento. Tente de novo quando ela terminar.") from None
        con = db.abrir()
        try:
            return montar(con).conferir(dict(origem=origem, destino=destino, ida=ida, volta=volta))
        finally:
            con.close()


def _avisar_quebra(con, erro):
    """Email quando a rodada inteira quebra, no máximo um por dia."""
    if db.ler(con, "_quebra") == db.hoje():
        return
    try:
        correio.enviar(*correio.falha([{"fonte": "Busca", "erro": erro, "ultimo_ok": None}]))
        db.gravar(con, "_quebra", db.hoje())
    except Exception as e:
        log.error("Também não consegui mandar o email: %s", e)
