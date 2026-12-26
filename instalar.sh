#!/usr/bin/env bash
# Instala ou atualiza o monitor de passagens para o seu usuário (sem root).
# --auto: chamado pelo atualizar.sh; não pergunta nada.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[ "$(id -u)" -ne 0 ] || { echo "Rode com o seu usuário, sem sudo."; exit 1; }
AUTO=0; [ "${1:-}" != --auto ] || AUTO=1

APP="$HOME/.local/opt/passagens"; CONF="$HOME/.config/passagens"; UNITS="$HOME/.config/systemd/user"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Precisa de Python 3.10 ou mais novo."; exit 1; }
[ "$PWD" != "$APP" ] || { echo "Rode a partir da pasta clonada do GitHub, não de $APP."; exit 1; }

echo "Copiando para $APP"
mkdir -p "$APP" "$CONF" "$UNITS"; chmod 700 "$CONF"
if [ ! -x "$APP/venv/bin/pip" ]; then
  python3 -c 'import ensurepip, venv' 2>/dev/null || { echo "Falta o venv. Rode: sudo apt install python3-venv"; exit 1; }
  python3 -m venv "$APP/venv"
fi
"$APP/venv/bin/pip" install -q --disable-pip-version-check -r requirements.txt
rm -rf "$APP/passagens"
cp -r passagens tests systemd requirements.txt README.md ./*.sh "$APP/"

if [ ! -f "$CONF/painel.env" ]; then
  IP="$(tailscale ip -4 2>/dev/null | head -n1 || true)"
  [ -n "$IP" ] || echo "Não achei o IP do Tailscale; o painel vai abrir só neste computador (127.0.0.1)."
  printf 'PASSAGENS_HOST=%s\nPASSAGENS_PORTA=8090\n' "${IP:-127.0.0.1}" > "$CONF/painel.env"
fi
if [ "$AUTO" = 0 ]; then
  [ -f "$CONF/segredos.env" ] || "$APP/configurar.sh" --sem-teste
  grep -q '^TRAVELPAYOUTS_TOKEN=.' "$CONF/segredos.env" || echo "Atenção: sem o token da Travelpayouts não há radar a cada 2 horas. Para incluir: $APP/configurar.sh"
  loginctl enable-linger "$USER" 2>/dev/null || sudo loginctl enable-linger "$USER"
fi

cp "$APP"/systemd/passagens-* "$UNITS/"
systemctl --user daemon-reload
systemctl --user enable passagens-busca.timer passagens-painel.service
systemctl --user restart passagens-busca.timer passagens-painel.service
if git rev-parse HEAD >/dev/null 2>&1; then
  pwd > "$CONF/repositorio"
  git rev-parse HEAD > "$APP/VERSAO"
  systemctl --user enable --now passagens-atualiza.timer
elif [ "$AUTO" = 0 ]; then
  echo "Esta pasta não é um clone do GitHub: sem atualização automática."
fi

. "$CONF/painel.env"
echo
echo "Pronto. Painel: http://$PASSAGENS_HOST:$PASSAGENS_PORTA"
[ "$AUTO" = 1 ] || echo "Abra o painel, mande o email de teste em Regras e clique em Buscar agora."
