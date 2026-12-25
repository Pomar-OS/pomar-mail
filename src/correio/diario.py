"""Diário do Correio: ~/.local/state/pomar/correio.log (0600, até 2 × 256 KB, girando).

Registra cada passo da entrada OAuth2 e das conexões IMAP/SMTP, e os erros, para diagnosticar o que a janela não
mostra. NUNCA leva tokens, códigos, segredos ou senhas: tudo passa por `limpar()` antes de ir para o arquivo, e
quem chama já evita mandar valores secretos. Uso: diario.info('oauth: ...'), diario.erro('imap: ...', exc=True).
"""
import logging
import logging.handlers
import os
import re
import threading

TAMANHO = 256 * 1024
_trava = threading.Lock()
_log = []

# valores secretos que possam escapar numa mensagem de erro ou numa URL
_PADROES = [
    (re.compile(r'(?i)(bearer\s+)[^\s\x01"\']+'), r'\1***'),
    (re.compile(r'(?i)((?:access_token|refresh_token|id_token|client_secret|code_verifier|code|password|senha)'
                r'["\']?\s*[=:]\s*["\']?)[^\s&"\',}]+'), r'\1***'),
    (re.compile(r'eyJ[A-Za-z0-9_\-]{10,}(?:\.[A-Za-z0-9_\-]*){0,2}'), '***jwt***'),   # JWT / desafios XOAUTH2
    (re.compile(r'[A-Za-z0-9+/_\-]{40,}={0,2}'), '***'),                              # blocos longos (tokens)
]


def caminho():
    base = os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state')
    return os.path.join(base, 'pomar', 'correio.log')


def limpar(texto):
    t = str(texto)
    for p, r in _PADROES:
        t = p.sub(r, t)
    return t


class _Limpo(logging.Formatter):
    def format(self, registro):
        return limpar(super().format(registro))


def _girar(origem, destino):
    os.replace(origem, destino)
    try:
        os.chmod(destino, 0o600)
    except OSError:
        pass


def _logger():
    with _trava:
        if _log:
            return _log[0]
        lg = logging.getLogger('pomar.correio')
        lg.setLevel(logging.INFO)
        lg.propagate = False
        try:
            arq = caminho()
            os.makedirs(os.path.dirname(arq), mode=0o700, exist_ok=True)
            os.close(os.open(arq, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600))
            os.chmod(arq, 0o600)
            h = logging.handlers.RotatingFileHandler(arq, maxBytes=TAMANHO, backupCount=1, encoding='utf-8')
            h.rotator = _girar
            h.setFormatter(_Limpo('%(asctime)s %(levelname)s %(threadName)s %(message)s', '%Y-%m-%d %H:%M:%S'))
            lg.addHandler(h)
        except OSError:
            lg.addHandler(logging.NullHandler())
        _log.append(lg)
        return lg


def info(msg):
    try:
        _logger().info(msg)
    except Exception:
        pass


def erro(msg, exc=False):
    try:
        _logger().error(msg, exc_info=exc)
    except Exception:
        pass
