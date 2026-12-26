#!/usr/bin/env bash
# Pergunta as chaves e guarda em ~/.config/passagens/segredos.env (só você lê).
set -euo pipefail
umask 077
ARQ="$HOME/.config/passagens/segredos.env"; mkdir -p "$(dirname "$ARQ")"
atual() { [ -f "$ARQ" ] && sed -n "s/^$1=//p" "$ARQ" | tail -n1 || true; }
perguntar() { # variável, texto, secreto?
  local velho novo; velho="$(atual "$1")"
  local dica=""; [ -z "$velho" ] || dica=" [Enter mantém o atual]"
  if [ "${3:-}" = s ]; then read -rsp "$2$dica: " novo; echo; else read -rp "$2$dica: " novo; fi
  printf -v "$1" '%s' "${novo:-$velho}"
}
echo "Deixe em branco o que ainda não tiver; dá para rodar de novo depois."
perguntar SERPAPI_KEY "Chave da SerpApi" s
perguntar TRAVELPAYOUTS_TOKEN "Token da Travelpayouts (gratuito, faz o radar a cada 2 horas)" s
perguntar SMTP_USUARIO "Gmail que envia os avisos"
perguntar SMTP_SENHA "Senha de app do Gmail (16 letras, não é a senha normal)" s
perguntar EMAIL_PARA "Email que recebe (em branco: o mesmo)"
HOST="$(atual SMTP_HOST)"; PORTA="$(atual SMTP_PORTA)"
TMP="$(mktemp "$ARQ.XXXX")"
for k in SERPAPI_KEY TRAVELPAYOUTS_TOKEN SMTP_USUARIO SMTP_SENHA EMAIL_PARA; do printf '%s=%s\n' "$k" "${!k}"; done > "$TMP"
printf 'SMTP_HOST=%s\nSMTP_PORTA=%s\n' "${HOST:-smtp.gmail.com}" "${PORTA:-465}" >> "$TMP"
mv "$TMP" "$ARQ"
echo "Guardado em $ARQ"
if [ "${1:-}" != --sem-teste ] && [ -n "$SMTP_SENHA" ]; then
  cd "$HOME/.local/opt/passagens" && ./venv/bin/python -m passagens email-teste
fi
