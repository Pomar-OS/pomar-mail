#!/usr/bin/env bash
# Correio do Pomar OS (o Mail do macOS). Idempotente.
#   /usr/local/bin/macbook-correio                                   o app (macbook-correio mailto:... / --nova)
#   /usr/local/share/pomar/correio/*.py                              motor, MIME, HTML seguro, chaveiro, janelas
#   /usr/local/share/applications/macbook-correio.desktop            x-scheme-handler/mailto
#   /usr/local/share/icons/hicolor/scalable/apps/macbook-correio.svg o ícone (desenho próprio)
# Pacotes: python3-secretstorage (+ python3-jeepney): senhas só no chaveiro (o KWallet responde pelo Secret
# Service); python3-dbus (o número de não lidas na Dock). O resto é a biblioteca padrão do Python.
# Com o usuário, torna o Correio o padrão de mailto: (mimeapps.list). Os dados de cada usuário ficam em
# ~/.local/share/pomar/correio e as senhas no chaveiro (não são apagados ao remover).
# Uso (root): instalar.sh [usuário]        instalar.sh --remover [usuário]
set -euo pipefail
AQUI=$(cd "$(dirname "$0")" && pwd)
remover=0; [ "${1:-}" = --remover ] && { remover=1; shift; }
U=${1:-${DESKTOP_USER:-}}
[ "$(id -u)" = 0 ] || { echo "ERRO: execute como root" >&2; exit 1; }
APPS=/usr/local/share/applications
ICO=/usr/local/share/icons/hicolor/scalable/apps
LIB=/usr/local/share/pomar/correio
MODULOS="motor mime banco html_seguro chaveiro visual leitor compor ajustes"

padrao(){ local app=$1 m; shift
  [ -n "$U" ] || return 0
  local UHOME; UHOME=$(getent passwd "$U" | cut -d: -f6) || return 0
  for m in "$@"; do
    runuser -u "$U" -- env HOME="$UHOME" XDG_CONFIG_HOME="$UHOME/.config" \
      kwriteconfig5 --file mimeapps.list --group 'Default Applications' --key "$m" "$app" 2>/dev/null || true
  done; }

if [ $remover = 1 ]; then
  [ -n "$U" ] && pkill -u "$U" -f '/usr/local/bin/macbook-correio' 2>/dev/null || true
  rm -rf /usr/local/bin/macbook-correio "$LIB" "$APPS/macbook-correio.desktop" "$ICO/macbook-correio.svg"
  update-desktop-database "$APPS" 2>/dev/null || true
  echo "correio: removido (os dados e as senhas no chaveiro dos usuários ficam)"; exit 0
fi

python3 -c 'import secretstorage' 2>/dev/null || \
  apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends python3-secretstorage || \
  echo "correio: aviso: sem python3-secretstorage o app não guarda senhas (pede o pacote ao adicionar conta)"
python3 -c 'import dbus' 2>/dev/null || \
  apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends python3-dbus || true
install -Dm755 "$AQUI/correio.py" /usr/local/bin/macbook-correio
for m in $MODULOS; do install -Dm644 "$AQUI/$m.py" "$LIB/$m.py"; done
# POMAR_CORREIO_DEMO=1 macbook-correio: conta de exemplo em servidores falsos locais (as capturas do projeto)
install -Dm644 "$AQUI/amostras.py" "$LIB/demo/amostras.py"
install -Dm644 "$AQUI/servidor_falso.py" "$LIB/demo/servidor_falso.py"
install -Dm644 "$AQUI/macbook-correio.desktop" "$APPS/macbook-correio.desktop"
install -Dm644 "$AQUI/macbook-correio.svg" "$ICO/macbook-correio.svg"
python3 -m py_compile /usr/local/bin/macbook-correio
python3 -m compileall -q "$LIB"
rm -rf /usr/local/bin/__pycache__
gtk-update-icon-cache -q /usr/local/share/icons/hicolor 2>/dev/null || true
update-desktop-database "$APPS" 2>/dev/null || true
padrao macbook-correio.desktop x-scheme-handler/mailto
echo "correio: instalado${U:+ (padrão de mailto: para $U)}"
