"""Uso: python -m passagens {buscar,web,email-teste,saude,demo}"""
import argparse
import logging
import os
import sys


def main():
    ap = argparse.ArgumentParser(prog="passagens", description="Monitor de preços de passagens")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("buscar", help="faz uma rodada de busca agora")
    b.add_argument("--manual", action="store_true", help="consulta as promoções do Google mesmo fora da hora")
    sub.add_parser("email-teste", help="manda um email para conferir a configuração")
    z = sub.add_parser("saude", help="registra se algo está funcionando (usado pelo atualizar.sh)")
    z.add_argument("fonte")
    z.add_argument("erro", nargs="?")
    for n, h in (("web", "abre o painel"), ("demo", "abre o painel com preços simulados, em base separada")):
        w = sub.add_parser(n, help=h)
        w.add_argument("--host", default=os.environ.get("PASSAGENS_HOST", "127.0.0.1"))
        w.add_argument("--porta", type=int, default=int(os.environ.get("PASSAGENS_PORTA", "8090")))
    x = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if x.cmd == "buscar":
        from . import robo
        try:
            sys.exit(0 if robo.rodar(x.manual) else 1)
        except robo.EmAndamento as e:
            print(e)
    elif x.cmd == "saude":
        from . import db, robo
        r = robo.Rodada(db.abrir())
        r.falha(x.fonte, x.erro) if x.erro else r.ok(x.fonte)
    elif x.cmd == "email-teste":
        from . import correio
        correio.teste()
        print("Email enviado.")
    else:
        from pathlib import Path

        from waitress import serve

        from . import config
        if x.cmd == "demo":
            import tempfile
            config.DADOS = Path(tempfile.mkdtemp(prefix="passagens-demo-"))
            from . import demo
            demo.criar().close()
        from .web import app
        print(f"Painel em http://{x.host}:{x.porta}")
        # 127.0.0.1 também, para o `tailscale serve` do atalho.sh alcançar o painel
        serve(app, listen=" ".join(f"{h}:{x.porta}" for h in dict.fromkeys((x.host, "127.0.0.1"))), threads=6)


if __name__ == "__main__":
    main()
