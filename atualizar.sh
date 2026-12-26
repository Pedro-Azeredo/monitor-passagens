#!/usr/bin/env bash
# Baixa a versão nova do GitHub, testa e só então instala. Roda de hora em hora
# pelo passagens-atualiza.timer; pode ser chamado à mão também.
set -euo pipefail

# Dentro de uma função porque a instalação substitui este arquivo enquanto ele roda
main() {
  local app="$HOME/.local/opt/passagens" conf="$HOME/.config/passagens" dados="$HOME/.local/share/passagens"
  local repo py saida novo atual
  repo="$(cat "$conf/repositorio" 2>/dev/null || true)"; py="$app/venv/bin/python"
  [ -d "$repo/.git" ] || { echo "Não sei onde está o clone. Rode ./instalar.sh dentro dele."; exit 1; }
  export GIT_TERMINAL_PROMPT=0
  problema() { echo "$1"; (cd "$app" && "$py" -m passagens saude "Atualização" "$1") || true; exit 1; }

  saida="$(git -C "$repo" pull --ff-only --quiet 2>&1)" || problema "git pull falhou: $(tail -n 2 <<<"$saida" | tr '\n' ' ')"
  novo="$(git -C "$repo" rev-parse HEAD)"; atual="$(cat "$app/VERSAO" 2>/dev/null || true)"
  if [ "$novo" = "$atual" ]; then
    (cd "$app" && "$py" -m passagens saude "Atualização")
    echo "Já está na versão mais nova (${novo:0:7})."; exit 0
  fi

  "$py" -m pip install -q --disable-pip-version-check -r "$repo/requirements.txt" || problema "pip não instalou as dependências da versão ${novo:0:7}"
  (cd "$repo" && PYTHONDONTWRITEBYTECODE=1 "$py" -W ignore -m unittest discover tests >/dev/null 2>&1) \
    || problema "A versão ${novo:0:7} não passou nos testes; continua a ${atual:0:7}"

  mkdir -p "$dados"
  exec 9>>"$dados/rodada.lock"      # não troca o programa no meio de uma busca
  flock -w 1800 9 || problema "Uma busca está travada há mais de 30 minutos"
  "$repo/instalar.sh" --auto 9>&- || problema "A instalação da versão ${novo:0:7} falhou"
  flock -u 9
  (cd "$app" && "$py" -m passagens saude "Atualização")
  echo "Atualizado para ${novo:0:7}."
}
main "$@"; exit
