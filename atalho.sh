#!/usr/bin/env bash
# Dá um endereço curto ao painel dentro da sua rede Tailscale, sem IP e sem porta.
#   ./atalho.sh             usa o nome atual desta máquina, por exemplo http://pop-os
#   ./atalho.sh passagens   renomeia a máquina no Tailscale e abre em http://passagens
set -euo pipefail
command -v tailscale >/dev/null || { echo "O Tailscale não está instalado aqui."; exit 1; }
PORTA="$(sed -n 's/^PASSAGENS_PORTA=//p' "$HOME/.config/passagens/painel.env" 2>/dev/null || true)"; PORTA="${PORTA:-8090}"
NOME="${1:-}"
if [ -n "$NOME" ]; then
  [[ "$NOME" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || { echo "Use só letras minúsculas, números e hífen."; exit 1; }
fi
curl -fsS -o /dev/null -m 5 "http://127.0.0.1:$PORTA/" || { echo "O painel não respondeu em 127.0.0.1:$PORTA. Atualize com ~/.local/opt/passagens/atualizar.sh e tente de novo."; exit 1; }

# Não passa por cima de outra coisa que já esteja publicada na porta 80
ATUAL="$(sudo tailscale serve status --json 2>/dev/null || echo '{}')"
python3 - "$PORTA" "$ATUAL" <<'P' || exit 1
import json, sys
porta, atual = sys.argv[1], json.loads(sys.argv[2] or "{}") or {}
for host, web in (atual.get("Web") or {}).items():
    alvo = ((web.get("Handlers") or {}).get("/") or {}).get("Proxy", "outra coisa")
    if host.endswith(":80") and not alvo.endswith(":" + porta):
        sys.exit(f"A porta 80 do Tailscale já aponta para {alvo}. Não mexi em nada.")
P
[ -z "$NOME" ] || { sudo tailscale set --hostname="$NOME"; sleep 3; }
sudo tailscale serve --bg --http=80 "http://127.0.0.1:$PORTA"
DNS="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
echo
echo "Pronto: http://${DNS%%.*}"
echo "Se o nome curto não abrir em algum aparelho, use http://$DNS"
