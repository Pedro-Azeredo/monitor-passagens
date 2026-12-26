#!/usr/bin/env bash
# Remove os serviços e o programa. O histórico e as chaves ficam.
set -euo pipefail
systemctl --user disable --now passagens-atualiza.timer passagens-busca.timer passagens-painel.service || true
rm -f "$HOME"/.config/systemd/user/passagens-*
systemctl --user daemon-reload
rm -rf "$HOME/.local/opt/passagens"
echo "Removido. Para apagar também histórico e chaves:"
echo "  rm -r ~/.local/share/passagens ~/.config/passagens"
