"""De onde vêm os preços: SerpApi (Google Flights), Travelpayouts e Buser."""
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

import requests

from . import analise, catalogo


class ErroFonte(Exception):
    """A fonte falhou (chave errada, limite, site fora do ar, página mudou)."""


def _sem_chave(texto):
    # Mensagens do requests trazem a URL inteira; a chave não pode ir para log ou email
    return re.sub(r"((?:api_key|token)=)[^&\s]+", r"\1***", str(texto))


def _json(fonte, url, params=None, headers=None, espera=60):
    try:
        r = requests.get(url, params=params, headers=headers, timeout=espera)
    except requests.RequestException as e:
        raise ErroFonte(f"{fonte}: sem conexão ({_sem_chave(e)[:160]})") from None
    if r.status_code == 401:
        raise ErroFonte(f"{fonte}: chave recusada (401)")
    if r.status_code == 429:
        raise ErroFonte(f"{fonte}: limite de uso atingido (429)")
    try:
        corpo = r.json()
    except ValueError:
        raise ErroFonte(f"{fonte}: resposta inesperada (HTTP {r.status_code})") from None
    if r.status_code >= 400 and not (isinstance(corpo, dict) and corpo.get("error")):
        raise ErroFonte(f"{fonte}: HTTP {r.status_code}")
    return corpo


class SerpApi:
    """Google Flights. Cada consulta fora do cache gasta uma busca do plano."""
    nome = "Google Flights (SerpApi)"
    URL = "https://serpapi.com/search.json"

    def __init__(self, chave):
        self.chave = chave

    def _buscar(self, **p):
        p = {k: v for k, v in p.items() if v is not None}
        corpo = _json(self.nome, self.URL,
                      {**p, "currency": "BRL", "hl": "pt-br", "gl": "br", "api_key": self.chave}, espera=90)
        erro = corpo.get("error")
        if erro:
            if "returned any results" in erro or "no results" in erro.lower():
                return {}          # rota sem voo nas datas: não é falha
            raise ErroFonte(f"{self.nome}: {_sem_chave(erro)[:200]}")
        return corpo

    def saldo(self):
        """(buscas restantes, data de renovação). Consulta gratuita."""
        c = _json(self.nome, "https://serpapi.com/account.json", {"api_key": self.chave})
        if c.get("error"):
            raise ErroFonte(f"{self.nome}: {_sem_chave(c['error'])[:200]}")
        renova = None
        m = re.search(r"\d{4}-\d\d-\d\d", str(c.get("plan_renewal_date") or ""))
        if m:
            renova = date.fromisoformat(m.group())
        resta = c.get("total_searches_left", c.get("plan_searches_left"))
        return (int(resta) if resta is not None else None), renova

    def calendario(self, origem, destino, inicio, fim, duracao):
        """Um preço por data de ida, para uma duração fixa. Até 200 dias por consulta."""
        c = self._buscar(engine="google_flights_calendar", departure_id=origem, arrival_id=destino,
                         type=1, date_range_start=inicio, date_range_end=fim, round_trip_days=duracao)
        return [dict(origem=origem, destino=destino, ida=x["outbound_date"], volta=x["return_date"],
                     preco=x["price"], fonte="calendario")
                for x in c.get("prices", [])
                if x.get("price") and x.get("outbound_date") and x.get("return_date")]

    def promocoes(self, origens, inicio, fim, dias_min, dias_max):
        """Promoções do dia saindo das origens, para qualquer lugar do mundo."""
        c = self._buscar(engine="google_flights_deals", departure_id=",".join(origens), type=1,
                         outbound_date=f"{inicio},{fim}", trip_length=f"{dias_min},{dias_max}")
        saida = []
        for x in c.get("deals", []):
            if not (x.get("price") and x.get("outbound_date") and x.get("return_date")
                    and x.get("arrival_airport_code") and x.get("departure_airport_code")):
                continue
            saida.append(dict(
                origem=x["departure_airport_code"], destino=x["arrival_airport_code"],
                ida=x["outbound_date"], volta=x["return_date"], preco=x["price"], fonte="promocao",
                cia=x.get("airline"), escalas=x.get("stops"), minutos=x.get("flight_duration"),
                link=x.get("flight_link"), cidade=x.get("name"), pais=catalogo.pais_por_nome(x.get("country")), media=x.get("average_price")))
        return saida

    def passagem(self, origem, destino, ida, volta):
        """Preço ao vivo de uma passagem, com a faixa normal e o histórico do Google."""
        c = self._buscar(engine="google_flights", departure_id=origem, arrival_id=destino, type=1,
                         outbound_date=ida, return_date=volta)
        voos = [v for v in c.get("best_flights", []) + c.get("other_flights", []) if v.get("price")]
        if not voos:
            return None
        v = min(voos, key=lambda x: x["price"])
        cias = list(dict.fromkeys(t.get("airline") for t in v.get("flights", []) if t.get("airline")))
        self._ultima = (origem, destino, ida, volta, v.get("departure_token"))
        ins = c.get("price_insights") or {}
        faixa = ins.get("typical_price_range") or [None, None]
        hist = [(datetime.fromtimestamp(t).date().isoformat(), int(p))
                for t, p in ins.get("price_history") or [] if p]
        return dict(origem=origem, destino=destino, ida=ida, volta=volta, preco=v["price"], fonte="google",
                    cia=" + ".join(cias) or None, escalas=len(v.get("layovers") or []),
                    minutos=v.get("total_duration"),
                    link=(c.get("search_metadata") or {}).get("google_flights_url"),
                    baixo=faixa[0], alto=faixa[1], nivel=ins.get("price_level"), historico=hist,
                    detalhes={"ida": self._perna(v), "bagagem": self._bagagem(v.get("extensions"))})

    @staticmethod
    def _perna(v):
        """Um sentido da viagem em campos simples."""
        t = v.get("flights") or []
        if not t:
            return None
        return {"sai": (t[0].get("departure_airport") or {}).get("time"),
                "chega": (t[-1].get("arrival_airport") or {}).get("time"), "minutos": v.get("total_duration"),
                "voos": [f"{x.get('airline') or ''} {x.get('flight_number') or ''}".strip() for x in t],
                "escalas": [{"onde": x.get("name"), "codigo": x.get("id"), "minutos": x.get("duration"),
                             "noite": bool(x.get("overnight"))} for x in v.get("layovers") or []]}

    @staticmethod
    def _bagagem(lista):
        mala = re.compile(r"bag|carry|mala", re.I)
        return [t for t in (analise.bagagem_texto(x) for x in lista or [] if isinstance(x, str) and mala.search(x)) if t]

    def _continuar(self, **token):
        o, d, ida, volta, _ = self._ultima
        return self._buscar(engine="google_flights", departure_id=o, arrival_id=d, type=1,
                            outbound_date=ida, return_date=volta, **token)

    def volta(self):
        """(voo de volta mais barato, token de compra) da última passagem consultada. Gasta uma busca."""
        c = self._continuar(departure_token=self._ultima[4]) if self._ultima[4] else {}
        voos = [v for v in c.get("best_flights", []) + c.get("other_flights", []) if v.get("price")]
        if not voos:
            return None, None
        v = min(voos, key=lambda x: x["price"])
        return self._perna(v), v.get("booking_token")

    def vendedores(self, token):
        """(quem vende e por quanto, bagagem). Gasta uma busca."""
        c = self._continuar(booking_token=token)
        lista = []
        for x in c.get("booking_options") or []:
            j = x.get("together") or {}
            if j.get("price") and j.get("book_with"):
                lista.append({"nome": j["book_with"], "preco": int(j["price"]), "cia": bool(j.get("airline")),
                              "tarifa": j.get("option_title"), "bagagem": self._bagagem(j.get("baggage_prices"))})
        geral = c.get("baggage_prices") or {}
        return (sorted(lista, key=lambda x: x["preco"])[:6],
                self._bagagem(geral.get("together") or geral.get("departing")))


class Travelpayouts:
    """Preços que outros usuários do Aviasales viram há poucos dias. Gratuito."""
    nome = "Travelpayouts"
    URL = "https://api.travelpayouts.com/aviasales/v3/grouped_prices"

    def __init__(self, token, pausa=0.25):
        self.token, self.pausa = token, pausa

    def radar(self, origem, destino, meses, dias_min, dias_max):
        """Mais barato por data de ida. `origem` e `destino` são linhas do banco."""
        achados = {}
        for ida, volta in meses:
            c = _json(self.nome, self.URL, {
                "origin": origem["tp"], "destination": destino["tp"], "group_by": "departure_at",
                "departure_at": ida, "return_at": volta, "min_trip_duration": dias_min,
                "max_trip_duration": dias_max, "currency": "brl", "market": "br"},
                headers={"X-Access-Token": self.token}, espera=30)
            if c.get("error") or c.get("success") is False:
                raise ErroFonte(f"{self.nome}: {_sem_chave(c.get('error'))[:200]}")
            for x in (c.get("data") or {}).values():
                i, v = (x.get("departure_at") or "")[:10], (x.get("return_at") or "")[:10]
                if not (i and v and x.get("price")):
                    continue
                dias = (date.fromisoformat(v) - date.fromisoformat(i)).days
                if not dias_min <= dias <= dias_max:
                    continue
                p = dict(origem=origem["codigo"], destino=destino["codigo"], ida=i, volta=v,
                         preco=x["price"], fonte="aviasales", cia=x.get("airline"),
                         escalas=x.get("transfers"), minutos=None)
                if (i, v) not in achados or p["preco"] < achados[(i, v)]["preco"]:
                    achados[(i, v)] = p
            time.sleep(self.pausa)
        return list(achados.values())

    def detalhe(self, p, origem, destino):
        """Duração, escalas e link da oferta. Também gratuito."""
        c = _json(self.nome, self.URL.replace("grouped_prices", "prices_for_dates"), {
            "origin": origem["tp"], "destination": destino["tp"], "departure_at": p["ida"], "return_at": p["volta"],
            "one_way": "false", "sorting": "price", "limit": 5, "currency": "brl", "market": "br"},
            headers={"X-Access-Token": self.token}, espera=30)
        time.sleep(self.pausa)
        dados = c.get("data") if isinstance(c.get("data"), list) else []
        itens = [x for x in dados if x.get("price")]
        if not itens:
            return p
        x = min(itens, key=lambda y: abs(y["price"] - p["preco"]))
        if abs(x["price"] - p["preco"]) > p["preco"] * .05:
            return p        # é outra oferta: não mistura os dados
        link = x.get("link") or ""
        return {**p, "cia": x.get("airline") or p.get("cia"), "escalas": x.get("transfers", p.get("escalas")),
                "minutos": x.get("duration_to") or None,
                "link": "https://www.aviasales.com" + link if re.match(r"/[^/]", link) else p.get("link")}


def pares_de_meses(inicio, fim, dias_max):
    """[(mês da ida, mês da volta)] cobrindo a janela."""
    pares, m = [], date(inicio.year, inicio.month, 1)
    while m <= fim:
        prox = (m + timedelta(days=32)).replace(day=1)
        v, limite = m, prox + timedelta(days=dias_max - 1)
        while v <= limite:
            pares.append((m.strftime("%Y-%m"), v.strftime("%Y-%m")))
            v = (v + timedelta(days=32)).replace(day=1)
        m = prox
    return pares


class Buser:
    """Ônibus (e avião) entre Rio e São Paulo, na página pública de cada rota."""
    nome = "Buser"
    _PRECO = re.compile(r'rctic-title"[^>]*>\s*([^<]+?)\s*</span>\s*<span class="caption"[^>]*>\s*R\$\s*([\d.]+,\d\d)')

    def __init__(self, pausa=1.5):
        self.pausa = pausa

    @staticmethod
    def endereco(de, para, dia):
        return f"https://www.buser.com.br/onibus/{catalogo.BUSER[de]}/{catalogo.BUSER[para]}?ida={dia}"

    def precos(self, de, para, dia):
        """(ônibus, avião) mais baratos do dia; None quando ainda não está à venda."""
        try:
            r = requests.get(self.endereco(de, para, dia), timeout=40,
                             headers={"User-Agent": "monitor-passagens/1.0 (uso pessoal)"})
        except requests.RequestException as e:
            raise ErroFonte(f"Buser: sem conexão ({str(e)[:120]})") from None
        if r.status_code != 200:
            raise ErroFonte(f"Buser: HTTP {r.status_code}")
        r.encoding = "utf-8"
        time.sleep(self.pausa)
        return self.ler(r.text)

    @classmethod
    def ler(cls, html):
        if "rctic-title" not in html:
            raise ErroFonte("Buser: a página mudou de formato")
        v = {t.lower(): float(p.replace(".", "").replace(",", ".")) for t, p in cls._PRECO.findall(html)}
        return v.get("ônibus"), v.get("voos")


def _plano(t):
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()


class Blogs:
    """Promoções achadas por gente, em blogs que permitem leitura automática."""
    nome = "Blogs de promoção"
    FEEDS = (("Passageiro de Primeira", "https://passageirodeprimeira.com/categorias/promocoes/feed/"),
             ("Pontos pra Voar", "https://pontospravoar.com/feed/"))
    _VOO = re.compile(r"\b(passage(m|ns)( aereas?)?|voos?|voe|trechos?|bilhetes?|tarifas?|ida e volta)\b")
    _OFERTA = re.compile(r"r\$|\d+ ?%|a partir de|promoca|desconto|cupom|oferta|alerta|mil (milhas|pontos)")
    _MILHAS = re.compile(r"\b(milhas|pontos|smiles|latam pass|azul fidelidade|livelo|esfera)\b")
    EUROPA = {"Portugal", "Espanha", "Irlanda", "Reino Unido", "França", "Itália", "Alemanha", "Holanda", "Suíça"}

    def ler(self):
        """[(url, quando ISO, título, site)] dos itens atuais. Um site fora do ar não derruba o outro."""
        itens, erros = [], []
        for site, url in self.FEEDS:
            try:
                r = requests.get(url, timeout=30, headers={"User-Agent": "monitor-passagens/1.1 (uso pessoal)"})
                r.raise_for_status()
                itens += self.itens(site, r.content)
            except (requests.RequestException, ET.ParseError) as e:
                erros.append(f"{site}: {str(e)[:120]}")
        if erros and not itens:
            raise ErroFonte("Blogs: " + "; ".join(erros))
        return itens

    @staticmethod
    def itens(site, xml):
        # feed nunca precisa de DTD; recusar evita bomba de entidades
        if b"<!DOCTYPE" in xml[:2000] or b"<!ENTITY" in xml:
            raise ET.ParseError("DTD não permitido")
        saida = []
        for i in ET.fromstring(xml).iter("item"):
            url, titulo = (i.findtext("link") or "").strip(), (i.findtext("title") or "").strip()
            try:
                quando = parsedate_to_datetime(i.findtext("pubDate")).astimezone().replace(tzinfo=None)
            except (TypeError, ValueError):
                continue
            if url.startswith("https://") and titulo:
                saida.append((url, quando.isoformat(timespec="seconds"), titulo, site))
        return saida

    @classmethod
    def serve(cls, titulo, destinos, milhas=False):
        """O título fala de voo em oferta para algum lugar escolhido?"""
        t = _plano(titulo)
        if not (cls._VOO.search(t) and cls._OFERTA.search(t)):
            return False
        if not milhas and cls._MILHAS.search(t) and not re.search(r"r\$|cupom|desconto", t):
            return False
        termos = set()
        for d in destinos:
            termos |= {_plano(d["cidade"]), _plano(d["pais"]), *map(_plano, catalogo.PAISES[d["pais"]][0])}
            if d["pais"] in cls.EUROPA:
                termos.add("europa")
        for x in termos:
            # "Porto" também é banco, cidade no RS, na Bahia...
            fim = r"(?! (alegre|seguro|velho|bank|de galinhas|rico))" if x == "porto" else ""
            if re.search(rf"\b{re.escape(x)}\b{fim}", t):
                return True
        return False
