"""Gráfico de pontos que vai no email."""
import io
from datetime import date, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import FuncFormatter, MaxNLocator

from .analise import data_curta, reais

ESTATICO = Path(__file__).parent / "static"
for _p in ("Overpass-400.ttf", "Overpass-700.ttf"):
    font_manager.fontManager.addfont(str(ESTATICO / _p))
TINTA, CINZA, GRADE, AZUL, VERDE = "#191919", "#666666", "#e7e7e7", "#257de0", "#008a17"


def pontos(serie, preco_hoje, faixa=None, dias=30):
    """PNG com um ponto por dia. `serie` = [(dia ISO, preço)], `faixa` = (baixo, alto)."""
    hoje = date.today()
    s = [(date.fromisoformat(d), p) for d, p in serie if date.fromisoformat(d) < hoje]
    with plt.rc_context({"font.family": "Overpass", "font.size": 15}):
        fig, ax = plt.subplots(figsize=(8, 4), dpi=150)
        valores = [p for _, p in s] + [preco_hoje]
        if faixa and faixa[0] and faixa[1]:
            ax.axhspan(faixa[0], faixa[1], color="#efefef", lw=0, zorder=0)
            valores += list(faixa)
        lo, hi = min(valores), max(valores)
        folga = max((hi - lo) * .16, hi * .04)
        ax.set_ylim(lo - folga * 1.5, hi + folga)
        ax.set_xlim(hoje - timedelta(days=dias + 1), hoje + timedelta(days=2))
        if faixa and faixa[0] and faixa[1]:
            ax.text(hoje - timedelta(days=dias), faixa[1], " faixa normal", va="top", ha="left",
                    color=CINZA, fontsize=13, linespacing=1.6)
        if s:
            ax.scatter([d for d, _ in s], [p for _, p in s], s=62, color=AZUL, edgecolor="white", linewidth=1.2, zorder=3)
            topo = max(s, key=lambda x: x[1])
            if topo[1] > preco_hoje * 1.03:
                ax.annotate(reais(topo[1]), topo, xytext=(0, 9), textcoords="offset points",
                            ha="center", color=CINZA, fontsize=13)
        ax.scatter([hoje], [preco_hoje], s=190, color=VERDE, edgecolor="white", linewidth=2, zorder=4)
        ax.annotate(f"hoje {reais(preco_hoje)}", (hoje, preco_hoje), xytext=(6, -15), textcoords="offset points",
                    ha="right", va="top", color=TINTA, fontsize=17, fontweight="bold")
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: reais(v)))
        ax.yaxis.set_major_locator(MaxNLocator(6, steps=[1, 2, 5, 10]))
        passo = 7 if dias > 15 else 5
        marcas = [hoje - timedelta(days=k) for k in range(0, dias + 1, passo)]
        ax.set_xticks(marcas, [data_curta(m.isoformat()) for m in marcas])
        ax.tick_params(length=0, colors=CINZA, labelsize=13)
        ax.grid(axis="y", color=GRADE, lw=1)
        ax.set_axisbelow(True)
        for lado in ("top", "right", "left"):
            ax.spines[lado].set_visible(False)
        ax.spines["bottom"].set_color("#c2c2c2")
        fig.tight_layout(pad=.6)
        b = io.BytesIO()
        fig.savefig(b, format="png", facecolor="white")
        plt.close(fig)
    return b.getvalue()
