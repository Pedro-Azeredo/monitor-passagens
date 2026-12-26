"""Rodar com: python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))
os.environ["PASSAGENS_DADOS"] = tempfile.mkdtemp()
os.environ["PASSAGENS_SEGREDOS"] = "/nao/existe"
from passagens import analise, correio, db, fontes, robo  # noqa: E402

H = date.today()
dia = lambda n: (H + timedelta(days=n)).isoformat()
MANHA = datetime.now().replace(hour=8)
NOITE = datetime.now().replace(hour=22)


class Resp:
    def __init__(self, corpo, status=200):
        self.corpo, self.status_code = corpo, status

    def json(self):
        return self.corpo


class FalsaSerp(fontes.SerpApi):
    """Usa o código real de leitura com respostas no formato da documentação."""
    def __init__(self, resta=248, renova=31, preco=3000, faixa=(3900, 4800)):
        super().__init__("k")
        self.resta, self.renova, self.preco, self.fx, self.pedidos, self.deals, self.vazio = resta, renova, preco, faixa, [], [], False

    def saldo(self):
        return self.resta, H + timedelta(days=self.renova)

    def _buscar(self, **p):
        self.pedidos.append(p)
        self.resta -= 1
        if p["engine"] == "google_flights_calendar":
            n = p["round_trip_days"]
            return {"prices": [{"outbound_date": dia(20 + k), "return_date": dia(20 + k + n), "price": 4000 + k} for k in range(60)]
                    + [{"outbound_date": dia(90), "return_date": dia(90 + n)}]}
        if p["engine"] == "google_flights_deals":
            return {"deals": self.deals}
        if self.vazio:
            return {}
        if p.get("departure_token"):
            return {"other_flights": [{"price": 3300, "total_duration": 700, "flights": [], "booking_token": "caro"},
                                      {"price": 3000, "total_duration": 640, "layovers": [], "booking_token": "B", "flights": [
                                          {"airline": "TAP", "flight_number": "TP 87", "departure_airport": {"time": "2027-02-01 12:10"},
                                           "arrival_airport": {"time": "2027-02-01 21:55"}}]}]}
        if p.get("booking_token"):
            assert p["booking_token"] == "B"
            return {"baggage_prices": {"together": ["1 free carry-on", "1st checked bag: 480"]}, "booking_options": [
                {"together": {"book_with": "TAP", "airline": True, "price": 3100, "baggage_prices": ["1 free carry-on"]}},
                {"together": {"book_with": "Gotogate", "price": 3000}}, {"separate_tickets": True, "departing": {}}]}
        return {"best_flights": [{"price": self.preco, "total_duration": 1900, "layovers": [{"id": "MAD", "duration": 130}, {}], "departure_token": "D",
                                  "flights": [{"airline": "TAP"}, {"airline": "TAP"}, {"airline": "Iberia"}]}],
                "other_flights": [{"price": self.preco + 500}, {"flights": []}],
                "price_insights": {"typical_price_range": list(self.fx), "price_level": "low",
                                   "price_history": [[int(datetime.now().timestamp()) - 86400 * k, 4200 + k] for k in range(1, 60)]},
                "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights?x"}}


class FalsaBuser:
    nome = "Buser"

    def __init__(self):
        self.n = 0

    def precos(self, de, para, d):
        self.n += 1
        return (None if d > dia(100) else 80.5), 250.0


class Base(unittest.TestCase):
    def setUp(self):
        self.con = db.abrir(":memory:")
        self.emails = []

    def rodada(self, **k):
        k.setdefault("agora", MANHA)
        return robo.Rodada(self.con, enviar=lambda *a: self.emails.append(a), **k)

    def so_rota(self, o="GRU", d="LIS"):
        self.con.execute("UPDATE origens SET ativo=(codigo=?)", (o,))
        self.con.execute("UPDATE destinos SET ativo=(codigo=?)", (d,))

    def preco(self, n, valor, o="GRU", d="LIS", ida=40, volta=52, fonte="google"):
        db.guardar_preco(self.con, dict(dia=dia(n), visto=dia(n) + "T10:00:00", origem=o, destino=d,
                                        ida=dia(ida), volta=dia(volta), preco=valor, fonte=fonte))
        return dict(origem=o, destino=d, ida=dia(ida), volta=dia(volta), preco=valor, fonte=fonte)


class Regras(Base):
    def test_preco_comum_nao_avisa_e_queda_avisa(self):
        for n in range(-20, 0):
            self.preco(n, 4000 + n)
        self.assertEqual(analise.motivos(self.con, self.preco(0, 3900)), [])
        self.assertIn("abaixo do melhor", analise.motivos(self.con, self.preco(0, 3300))[0])

    def test_pouco_historico_nao_inventa_promocao(self):
        for n in range(-3, 0):
            self.preco(n, 4000)
        self.assertEqual(analise.motivos(self.con, self.preco(0, 2000)), [])

    def test_teto(self):
        self.con.execute("UPDATE destinos SET teto=3500 WHERE codigo='LIS'")
        self.assertIn("teto", analise.motivos(self.con, self.preco(0, 3500))[0])
        self.assertEqual(analise.motivos(self.con, self.preco(0, 3501)), [])

    def test_antispam(self):
        p = self.preco(0, 3000)
        self.con.execute("INSERT INTO avisos(quando,origem,destino,preco) VALUES(?,?,?,?)", (db.agora(), "GRU", "LIS", 3000))
        self.assertTrue(analise.ja_avisado(self.con, p))
        self.assertTrue(analise.ja_avisado(self.con, {**p, "preco": 2900}))
        self.assertFalse(analise.ja_avisado(self.con, {**p, "preco": 2850}))
        self.assertFalse(analise.ja_avisado(self.con, {**p, "origem": "GIG"}))

    def test_melhor_agora_usa_o_preco_mais_novo(self):
        self.preco(-2, 2500)
        self.preco(0, 4100)
        self.preco(0, 3900, ida=41, volta=53)
        self.assertEqual(analise.melhor_agora(self.con, "GRU", "LIS")["preco"], 3900)

    def test_duracao_fora_da_regra_some(self):
        self.preco(0, 1000, ida=40, volta=43)
        self.assertIsNone(analise.melhor_agora(self.con, "GRU", "LIS"))

    def test_onibus_soma_so_saindo_de_sp(self):
        self.con.execute("INSERT INTO terrestre VALUES(?,?,?,?,?,?)", (db.hoje(), "RIO", "SAO", dia(39), 60, 200))
        self.con.execute("INSERT INTO terrestre VALUES(?,?,?,?,?,?)", (db.hoje(), "SAO", "RIO", dia(10), 90, None))
        t = analise.trecho_terrestre(self.con, "GRU", dia(40), dia(52))
        self.assertEqual((t["onibus"], t["aviao"], t["estimado"]), (150, None, True))
        self.assertIsNone(analise.trecho_terrestre(self.con, "GIG", dia(40), dia(52)))


class Rodadas(Base):
    def dia_inteiro(self, s, **k):
        """12 rodadas, com o relógio das chamadas andando junto."""
        for h in range(0, 24, 2):
            t = datetime.now().replace(hour=h, minute=20, second=0, microsecond=0)
            with mock.patch.object(db, "agora", lambda t=t: t.isoformat(timespec="seconds")):
                self.rodada(serp=s, buser=FalsaBuser(), agora=t, **k).rodar()
        q = [r["quando"][11:16] for r in self.con.execute("SELECT quando FROM chamadas WHERE tipo='promocao'")]
        return q

    def test_rota_sem_preco_ganha_uma_varredura_fora_da_cota(self):
        s = FalsaSerp(resta=248)
        self.rodada(serp=s, buser=FalsaBuser()).rodar()
        extras = lambda: self.con.execute("SELECT COUNT(*), COUNT(DISTINCT rota) FROM chamadas WHERE tipo='extra'").fetchone()
        self.assertEqual(tuple(extras()), (8, 8))
        for _ in range(3):
            self.rodada(serp=s, buser=FalsaBuser()).rodar()
        self.assertLessEqual(extras()[0], 16)
        self.assertEqual(extras()[0], extras()[1])      # nunca duas vezes na mesma rota
        o, d = db.origens(self.con), db.destinos(self.con)
        self.assertTrue(all(analise.melhor_agora(self.con, x["codigo"], y["codigo"]) for x in o for y in d))
        s2 = FalsaSerp(resta=35)
        self.setUp()
        self.rodada(serp=s2, buser=FalsaBuser()).rodar()
        self.assertEqual(extras()[0], 0)                # com pouco saldo, não gasta

    def test_conferir_traz_volta_bagagem_e_vendedores(self):
        p = self.preco(0, 3200, fonte="aviasales")
        s = FalsaSerp()
        self.assertEqual(self.rodada(serp=s, buser=FalsaBuser()).conferir(p), "ok")
        self.assertEqual(len(s.pedidos), 3)
        d = analise.detalhes(self.con, p)
        self.assertEqual(d["volta"]["voos"], ["TAP TP 87"])
        self.assertEqual(d["bagagem"], ["1 mala de mão inclusa", "1ª mala despachada: R$ 480"])
        self.assertEqual([(v["nome"], v["preco"]) for v in d["vendedores"]], [("Gotogate", 3000), ("TAP", 3100)])
        self.assertEqual(self.rodada(serp=s).usadas(), 1)       # só a confirmação conta no dia
        m = analise.melhor_agora(self.con, "GRU", "LIS")
        self.assertEqual((m["fonte"], m["preco"]), ("google", 3000))

    def test_conferir_passagem_que_acabou_some_da_lista(self):
        p = self.preco(0, 3200, fonte="aviasales")
        s = FalsaSerp()
        s.vazio = True
        self.assertEqual(self.rodada(serp=s).conferir(p), "sem_voo")
        self.assertIsNone(analise.melhor_agora(self.con, "GRU", "LIS"))
        self.preco(0, 3500, ida=41, volta=53, fonte="aviasales")
        self.assertEqual(analise.melhor_agora(self.con, "GRU", "LIS")["preco"], 3500)

    def test_radar_so_vence_o_google_se_for_bem_mais_barato(self):
        self.preco(0, 4000)
        self.preco(0, 3950, ida=60, volta=70, fonte="aviasales")
        self.assertEqual(analise.melhor_agora(self.con, "GRU", "LIS")["preco"], 4000)
        self.preco(0, 3500, ida=61, volta=71, fonte="aviasales")
        self.assertEqual(analise.melhor_agora(self.con, "GRU", "LIS")["preco"], 3500)

    @mock.patch.object(robo, "MAX_ESTREIA", 0)
    def test_plano_gratuito_le_promocoes_a_cada_6h(self):
        s = FalsaSerp(resta=248, renova=31)
        self.assertEqual(self.dia_inteiro(s), ["00:20", "06:20", "12:20", "18:20"])
        self.assertEqual(len(s.pedidos), 8)
        self.rodada(serp=s, buser=FalsaBuser(), agora=NOITE, manual=True).rodar()
        self.assertEqual(len(s.pedidos), 8)          # "buscar agora" não estoura a cota

    @mock.patch.object(robo, "MAX_ESTREIA", 0)
    def test_plano_pago_le_promocoes_a_cada_2h(self):
        s = FalsaSerp(resta=1000, renova=30)
        self.assertEqual(len(self.dia_inteiro(s)), 12)
        self.assertEqual(len(s.pedidos), 33)

    def test_plano_fecha_a_conta(self):
        for n in (0, 1, 2, 3, 8, 33, 166, 1000):
            p = robo.plano(n)
            self.assertEqual(sum(p.values()), n)
            self.assertGreaterEqual(min(p.values()), 0)

    def test_saldo_zerado(self):
        s = FalsaSerp(resta=0)
        self.rodada(serp=s, buser=FalsaBuser()).rodar()
        self.assertEqual(s.pedidos, [])

    def test_calendario_alterna_rotas_e_duracoes(self):
        s = FalsaSerp(resta=3000)
        r = self.rodada(serp=s)
        r.saldo = 99
        r.calendarios(16)
        self.assertEqual(len({(p["departure_id"], p["arrival_id"]) for p in s.pedidos}), 16)
        r.calendarios(16)
        self.assertEqual({p["round_trip_days"] for p in s.pedidos}, {7, 10})
        ini, fim = (date.fromisoformat(s.pedidos[0][k]) for k in ("date_range_start", "date_range_end"))
        self.assertLessEqual((fim - ini).days, 199)

    def deal(self, preco=3050, media=4300, n=20):
        return dict(name="Lisboa", country="Portugal", arrival_airport_code="LIS", departure_airport_code="GRU",
                    price=preco, average_price=media, outbound_date=dia(n), return_date=dia(n + 7), flight_duration=1900,
                    stops=1, airline="TAP")

    def test_aviso_completo_e_sem_repetir(self):
        self.so_rota()
        s = FalsaSerp(resta=900)
        s.deals = [self.deal()]
        self.rodada(serp=s, buser=FalsaBuser()).rodar()
        self.assertEqual(len(self.emails), 1)
        assunto, texto, html, imgs = self.emails[0]
        self.assertIn("São Paulo → Lisboa por R$ 3.000", assunto)
        self.assertIn("Viagem longa: 31h40", html)      # avisa, mas não bloqueia
        self.assertIn("Porta a porta: R$ 3.161", html)
        self.assertIn("TAP + Iberia, 2 escalas", html)
        self.assertEqual(imgs[0][1][:4], b"\x89PNG")
        self.assertIn("30% abaixo da média do Google", html)
        self.assertGreaterEqual(len(analise.serie_passagem(self.con, "GRU", "LIS", dia(20), dia(27))), 30)
        self.rodada(serp=s, buser=FalsaBuser(), agora=NOITE).rodar()
        self.assertEqual(len(self.emails), 1)

    def test_email_que_falhou_sai_na_rodada_seguinte(self):
        self.so_rota()
        s = FalsaSerp(resta=900)
        s.deals = [self.deal()]
        r = self.rodada(serp=s, buser=FalsaBuser())
        r.enviar = mock.Mock(side_effect=OSError("sem rede"))
        with self.assertRaises(OSError):
            r.rodar()
        self.rodada(serp=s, buser=FalsaBuser(), agora=NOITE).rodar()
        self.assertEqual(len(self.emails), 1)

    def test_promocao_de_pais_escolhido_entra_e_de_outro_nao(self):
        base = dict(outbound_date=dia(50), return_date=dia(60), departure_airport_code="GRU", price=2500)
        s = FalsaSerp(resta=900)
        s.deals = [dict(base, name="Sevilha", country="Espanha", arrival_airport_code="SVQ"),
                   dict(base, name="Paris", country="França", arrival_airport_code="CDG"),
                   dict(base, name="Porto", country="Portugal", arrival_airport_code="OPO")]
        self.con.execute("UPDATE destinos SET ativo=0 WHERE codigo='OPO'")
        r = self.rodada(serp=s)
        r.saldo = 5
        r.promocoes()
        self.assertEqual([x[0] for x in self.con.execute("SELECT destino FROM precos")], ["SVQ"])
        self.assertEqual(db.nome(self.con, "SVQ"), "Sevilha")

    def test_so_travelpayouts_avisa_como_nao_confirmado(self):
        self.so_rota()
        self.con.execute("UPDATE destinos SET teto=3000 WHERE codigo='LIS'")
        corpo = {"success": True, "error": None, "data": {
            dia(30): dict(departure_at=dia(30) + "T10:00:00-03:00", return_at=dia(42) + "T10:00:00Z", price=2800, airline="TP", transfers=1),
            dia(31): dict(departure_at=dia(31) + "T10:00:00-03:00", return_at=dia(33) + "T10:00:00Z", price=900),
            dia(32): dict(departure_at=dia(32) + "T10:00:00-03:00", return_at="", price=700)}}
        with mock.patch("requests.get", return_value=Resp(corpo)) as g:
            self.rodada(tp=fontes.Travelpayouts("t", 0), buser=FalsaBuser()).rodar()
            n = g.call_count
            self.rodada(tp=fontes.Travelpayouts("t", 0), buser=FalsaBuser(), agora=NOITE).rodar()
            self.assertEqual(g.call_count, 2 * n)      # radar em toda rodada
        self.assertEqual(len(self.emails), 1)
        self.assertIn("R$ 2.800", self.emails[0][0])
        self.assertIn("ainda não confirmado", self.emails[0][2])

    def test_promocao_normal_ao_vivo_nao_avisa(self):
        self.so_rota()
        s = FalsaSerp(resta=900, preco=4250)
        s.deals = [self.deal()]
        self.rodada(serp=s, buser=FalsaBuser()).rodar()
        self.assertEqual(self.emails, [])

    def test_sem_cota_avisa_com_ressalva(self):
        self.so_rota()
        s = FalsaSerp(resta=1, renova=1)
        s.deals = [self.deal()]
        self.rodada(serp=s, buser=FalsaBuser()).rodar()
        self.assertEqual(len(s.pedidos), 1)
        self.assertIn("ainda não conferido ao vivo", self.emails[0][2])

    def test_queda_no_radar_dispara_confirmacao(self):
        self.so_rota()
        for n in range(-10, 0):
            self.preco(n, 4000, fonte="aviasales")

        class Radar:
            nome, preco = "Travelpayouts", 3950
            def detalhe(r, p, o, d):
                return {**p, "minutos": 600}
            def radar(r, o, d, *a):
                return [dict(origem="GRU", destino="LIS", ida=dia(40), volta=dia(52), preco=r.preco, fonte="aviasales")]
        s = FalsaSerp(resta=248)
        ao_vivo = lambda: sum(p["engine"] == "google_flights" and not {"departure_token", "booking_token"} & set(p) for p in s.pedidos)
        self.rodada(serp=s, tp=Radar(), buser=FalsaBuser(), agora=MANHA.replace(hour=2)).rodar()
        self.assertEqual((ao_vivo(), len(self.emails)), (0, 0))
        Radar.preco = 3000
        self.rodada(serp=s, tp=Radar(), buser=FalsaBuser(), agora=MANHA.replace(hour=4)).rodar()
        self.assertEqual((ao_vivo(), len(self.emails)), (1, 1))
        self.rodada(serp=s, tp=Radar(), buser=FalsaBuser(), agora=MANHA.replace(hour=6)).rodar()
        self.assertEqual((ao_vivo(), len(self.emails)), (1, 1))      # não gasta de novo com a mesma

    def test_promocao_da_madrugada_fica_no_historico(self):
        self.preco(-1, 2500)
        self.preco(-1, 4000)
        self.assertEqual(analise.melhor_por_dia(self.con, "GRU", "LIS"), [(dia(-1), 2500)])
        self.preco(0, 2500)
        self.preco(0, 4000)
        self.assertEqual(analise.melhor_agora(self.con, "GRU", "LIS")["preco"], 4000)

    def test_preco_que_saiu_do_radar_nao_conta(self):
        self.preco(0, 2000, fonte="aviasales")
        db.gravar(self.con, "_radar", dia(0) + "T12:00:00")
        self.assertIsNone(analise.melhor_agora(self.con, "GRU", "LIS"))

    def test_blogs_avisam_uma_vez(self):
        class B:
            nome, serve = "Blogs de promoção", fontes.Blogs.serve
            def ler(s):
                return [("https://b/1", db.agora(), "Voe para Madri por R$ 2.023", "Blog"),
                        ("https://b/2", dia(-5) + "T10:00:00", "Voos para Lisboa a partir de R$ 1.900", "Blog"),
                        ("https://b/3", db.agora(), "Hotel em Orlando a partir de R$ 711", "Blog")]
        for _ in range(2):
            self.rodada(blogs=B()).ler_blogs()
        self.assertEqual([e[0] for e in self.emails], ["Voe para Madri por R$ 2.023"])

    def test_tres_falhas_viram_um_email_e_chave_nao_vaza(self):
        self.so_rota()
        for _ in range(4):
            with mock.patch("requests.get", return_value=Resp({}, 401)):
                self.rodada(serp=fontes.SerpApi("SEGREDO"), tp=None, buser=None).rodar()
        self.assertEqual(len(self.emails), 1)
        self.assertIn("chave recusada", self.emails[0][1])
        self.assertNotIn("SEGREDO", str(self.emails))
        self.assertNotIn("SEGREDO", fontes._sem_chave("GET https://x/?q=1&api_key=SEGREDO&b=2"))

    def test_resumo_semanal(self):
        self.preco(0, 4000)
        dom = datetime(2027, 1, 3, 19, 20)
        self.rodada(agora=dom).resumo_semanal()
        self.assertEqual(self.emails, [])           # primeira vez só marca
        self.rodada(agora=dom + timedelta(days=6)).resumo_semanal()
        self.rodada(agora=dom + timedelta(days=7, hours=-12)).resumo_semanal()
        self.assertEqual(self.emails, [])
        self.rodada(agora=dom + timedelta(days=8)).resumo_semanal()   # servidor desligado no domingo
        self.rodada(agora=dom + timedelta(days=9)).resumo_semanal()
        self.assertEqual(len(self.emails), 1)


class Fontes(unittest.TestCase):
    def test_bagagem_em_portugues(self):
        for en, pt in (("1st checked bag up to 23 kg free", "1ª mala despachada inclusa, até 23 kg"), ("1st checked bag: 99-187", "1ª mala despachada: R$ 99 a R$ 187"),
                       ("Checked baggage for a fee", "Mala despachada paga à parte"), ("1 bagagem de mão gratuita", "1 bagagem de mão gratuita")):
            self.assertEqual(analise.bagagem_texto(en), pt)
        self.assertEqual([analise.bagagem_resumo(x) for x in (["1ª mala despachada inclusa"], ["1ª mala despachada: R$ 480"], ["1 mala de mão inclusa"], None)],
                         ["mala inclusa", "mala à parte", None, None])

    def test_detalhe_do_radar(self):
        p = dict(ida=dia(30), volta=dia(40), preco=3000, fonte="aviasales", cia=None)
        o, d = dict(tp="SAO"), dict(tp="LIS")
        def com(**x):
            with mock.patch("requests.get", return_value=Resp({"success": True, "data": [dict(price=3010, airline="TP", transfers=1, duration_to=640, link="/search/x?t=1", **x)]})):
                return fontes.Travelpayouts("t", 0).detalhe(p, o, d)
        self.assertEqual((com()["minutos"], com()["link"]), (640, "https://www.aviasales.com/search/x?t=1"))
        with mock.patch("requests.get", return_value=Resp({"success": True, "data": [dict(price=9000, link="//mal.com")]})):
            self.assertEqual(fontes.Travelpayouts("t", 0).detalhe(p, o, d), p)

    def test_todo_pais_tem_cor_e_bandeira(self):
        from passagens import catalogo
        pasta = Path(__file__).parents[1] / "passagens/static/bandeiras"
        for pais in catalogo.PAISES:
            self.assertTrue((pasta / f"{catalogo.VISUAL[pais][1]}.svg").exists(), pais)

    def test_filtro_dos_blogs(self):
        d = [dict(cidade="Porto", pais="Portugal"), dict(cidade="Madri", pais="Espanha"), dict(cidade="Miami", pais="Estados Unidos")]
        ok = lambda t, **k: fontes.Blogs.serve(t, d, **k)
        for t in ("Decolar oferece cupom de 15% de desconto em passagens para Portugal + 4 pontos Livelo", "Trecho para Miami a partir de 89 mil pontos Azul ou R$ 1.184 + taxas",
                  "Voos para a Europa a partir de R$ 2.500 ida e volta", "Passagens para o Porto por R$ 2.100"):
            self.assertTrue(ok(t), t)
        for t in ("Passagens para Porto Seguro a partir de R$ 300", "TAP terá 15 voos semanais entre o Rio de Janeiro e Lisboa em 2027",
                  "Hotel da Universal em Orlando com diárias a partir de R$ 711", "Voos para Paris a partir de R$ 2.500",
                  "Smiles tem passagens para Miami a partir de 71 mil milhas + taxas"):
            self.assertFalse(ok(t), t)
        self.assertTrue(ok("Smiles tem passagens para Miami a partir de 71 mil milhas + taxas", milhas=True))

    def test_base_da_versao_anterior_e_atualizada(self):
        import sqlite3
        arq = os.path.join(tempfile.mkdtemp(), "v1.db")
        c = sqlite3.connect(arq)
        c.execute("""CREATE TABLE precos(dia TEXT, origem TEXT, destino TEXT, ida TEXT, volta TEXT, fonte TEXT, preco INTEGER,
                  visto TEXT, cia TEXT, escalas INTEGER, minutos INTEGER, link TEXT, PRIMARY KEY(dia,origem,destino,ida,volta,fonte))""")
        c.execute("INSERT INTO precos VALUES(?,'GRU','LIS',?,?,'google',3000,?,NULL,1,600,NULL)", (dia(0), dia(40), dia(50), dia(0)))
        c.commit(); c.close()
        con = db.abrir(arq)
        db.guardar_preco(con, dict(origem="GRU", destino="LIS", ida=dia(40), volta=dia(50), preco=3500, fonte="google"))
        self.assertEqual(tuple(con.execute("SELECT preco, minimo FROM precos").fetchone()), (3500, 3000))
        con.close()

    def test_pares_de_meses(self):
        p = fontes.pares_de_meses(date(2026, 12, 20), date(2027, 1, 10), 30)
        self.assertEqual(p, [("2026-12", "2026-12"), ("2026-12", "2027-01"), ("2027-01", "2027-01"),
                             ("2027-01", "2027-02"), ("2027-01", "2027-03")])

    def test_buser_sem_onibus_a_venda(self):
        x = '<span class="rctic-title" data-v>{}</span>{}'
        cap = '<span class="caption" data-v>R$ {} • 6h</span>'
        self.assertEqual(fontes.Buser.ler(x.format(" Ônibus ", cap.format("63,90")) + x.format("Voos", cap.format("1.431,14"))), (63.9, 1431.14))
        self.assertEqual(fontes.Buser.ler(x.format("Ônibus", "<!---->") + x.format("Voos", cap.format("228,80"))), (None, 228.8))
        with self.assertRaises(fontes.ErroFonte):
            fontes.Buser.ler("<html>outra coisa</html>")

    def test_rota_sem_voo_nao_e_falha(self):
        e = {"error": "Google Flights hasn't returned any results for this query."}
        with mock.patch("requests.get", return_value=Resp(e)):
            self.assertIsNone(fontes.SerpApi("k").passagem("GIG", "LIS", dia(1), dia(9)))


class Painel(unittest.TestCase):
    def setUp(self):
        from passagens import web
        self.c = web.app.test_client()

    def test_protecoes(self):
        g = lambda h: self.c.get("/api/estado", headers={"Host": h}).status_code
        self.assertEqual([g(h) for h in ("100.64.0.9:8090", "pop-os:8090", "pop-os.rede.ts.net", "[fd7a::1]:8090")], [200] * 4)
        self.assertEqual(g("mal.example.com"), 403)
        x = {"tipo": "destino", "codigo": "LIS", "ativo": False}
        self.assertEqual(self.c.post("/api/lugar", json=x, headers={"Origin": "https://mal.com"}).status_code, 403)
        self.assertEqual(self.c.post("/api/lugar", data=x).status_code, 403)
        atras = {"Host": "127.0.0.1:8090", "X-Forwarded-Host": "passagens", "Origin": "http://passagens"}
        self.assertEqual(self.c.post("/api/lugar", json=x, headers=atras).status_code, 200)
        self.c.post("/api/lugar", json={**x, "ativo": True})

    def test_ligar_desligar_e_regras(self):
        j = lambda: self.c.get("/api/estado").get_json()
        p = lambda u, x: self.c.post(u, json=x).status_code
        self.assertEqual(p("/api/lugar", {"tipo": "destino", "codigo": "LIS", "ativo": False}), 200)
        self.assertNotIn("LIS", [r["destino"]["codigo"] for r in j()["rotas"]])
        self.assertEqual(p("/api/lugar", {"tipo": "destino", "codigo": "LIS", "ativo": True, "teto": 3000}), 200)
        self.assertEqual(p("/api/pais", {"pais": "Itália", "ativo": True}), 200)
        self.assertIn("FCO", [r["destino"]["codigo"] for r in j()["rotas"]])
        self.assertEqual(p("/api/pais", {"pais": "Itália", "ativo": False}), 200)
        self.assertEqual(p("/api/lugar", {"tipo": "destino", "codigo": "XXX", "ativo": True}), 400)
        self.assertEqual(p("/api/regras", {"dias_min": 10, "dias_max": 20}), 200)
        self.assertEqual(p("/api/regras", {"dias_min": 25}), 400)
        self.assertEqual(p("/api/regras", {"dias_min": None}), 400)
        self.assertEqual(p("/api/regras", {"_demo": True}), 400)
        self.assertEqual(j()["ajustes"]["dias_min"], 10)


if __name__ == "__main__":
    unittest.main()
