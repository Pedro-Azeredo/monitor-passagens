"""Onde ficam os dados e os segredos (chaves nunca passam pelo painel)."""
import os
from pathlib import Path

DADOS = Path(os.environ.get("PASSAGENS_DADOS", "~/.local/share/passagens")).expanduser()
SEGREDOS = Path(os.environ.get("PASSAGENS_SEGREDOS", "~/.config/passagens/segredos.env")).expanduser()

CHAVES = ["SERPAPI_KEY", "TRAVELPAYOUTS_TOKEN", "SMTP_USUARIO", "SMTP_SENHA",
          "SMTP_HOST", "SMTP_PORTA", "EMAIL_PARA"]


def segredos():
    """Lê o arquivo KEY=valor; variáveis de ambiente têm prioridade."""
    v = {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORTA": "465"}
    if SEGREDOS.exists():
        for linha in SEGREDOS.read_text().splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                k, _, x = linha.partition("=")
                if x.strip():
                    v[k.strip()] = x.strip().strip('"')
    v.update({k: os.environ[k] for k in CHAVES if os.environ.get(k)})
    # O Google mostra a senha de app em 4 blocos com espaço
    if "SMTP_SENHA" in v:
        v["SMTP_SENHA"] = v["SMTP_SENHA"].replace(" ", "")
    v.setdefault("EMAIL_PARA", v.get("SMTP_USUARIO", ""))
    return v
