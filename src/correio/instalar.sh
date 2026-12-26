#!/usr/bin/env bash
# Correio do Pomar OS (o Mail do macOS). Idempotente.
#   /usr/local/bin/macbook-correio                                   o app (macbook-correio mailto:... / --nova)
#   /usr/local/share/pomar/correio/*.py                              motor, MIME, HTML seguro, chaveiro, janelas
#   /usr/local/share/applications/macbook-correio.desktop            x-scheme-handler/mailto
#   /usr/local/share/icons/hicolor/scalable/apps/macbook-correio.svg o ícone (desenho próprio)
#   /usr/local/share/pomar/correio/oauth.json                       client IDs do "Entrar com a Microsoft/Google"
#                                                                    (o correio/oauth.json juntado ao instalado)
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
MODULOS="motor mime banco html_seguro chaveiro visual leitor compor ajustes oauth diario regras editor_regras"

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
# Client IDs do OAuth2 (Microsoft, Google): o correio/oauth.json do repositório (o .exemplo vem vazio) é JUNTADO ao
# já instalado: só os valores preenchidos do repositório entram; os que já estão no computador e o repositório não
# tem (por exemplo um client_secret colocado à mão) ficam. Sem oauth.json, o Correio explica que falta configurar.
if [ -f "$AQUI/oauth.json" ]; then
  python3 - "$AQUI/oauth.json" "$LIB/oauth.json" <<'PY' && echo "correio: oauth.json atualizado (juntado ao instalado)"
import json, os, sys
novo, dest = sys.argv[1], sys.argv[2]
try:
    atual = json.load(open(dest))
except (OSError, ValueError):
    atual = {}
atual = atual if isinstance(atual, dict) else {}
mudou = False
for prov, v in json.load(open(novo)).items():
    if not isinstance(v, dict):
        continue
    # um client_secret já instalado (posto à mão: o do dono ou o cliente próprio de quem instalou) e nenhum no
    # repositório: o par ID + segredo do computador fica inteiro (trocar só o ID quebraria a entrada)
    instalado = atual.get(prov) if isinstance(atual.get(prov), dict) else {}
    if str(instalado.get('client_secret') or '').strip() and not str(v.get('client_secret') or '').strip():
        continue
    for k, x in v.items():
        if isinstance(x, str) and x.strip() and atual.setdefault(prov, {}).get(k) != x.strip():
            atual[prov][k] = x.strip()
            mudou = True
if not mudou:
    sys.exit(1)
os.makedirs(os.path.dirname(dest), exist_ok=True)
tmp = dest + '.tmp'
with open(tmp, 'w') as f:
    json.dump(atual, f, indent=1)
os.chmod(tmp, 0o644)
os.replace(tmp, dest)
PY
fi
install -Dm644 "$AQUI/macbook-correio.desktop" "$APPS/macbook-correio.desktop"
install -Dm644 "$AQUI/macbook-correio.svg" "$ICO/macbook-correio.svg"
python3 -m py_compile /usr/local/bin/macbook-correio
python3 -m compileall -q "$LIB"
rm -rf /usr/local/bin/__pycache__
gtk-update-icon-cache -q /usr/local/share/icons/hicolor 2>/dev/null || true
update-desktop-database "$APPS" 2>/dev/null || true
padrao macbook-correio.desktop x-scheme-handler/mailto
echo "correio: instalado${U:+ (padrão de mailto: para $U)}"
