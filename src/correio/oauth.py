"""Entrar com a Microsoft e com o Google (OAuth2) no Correio, só com a biblioteca padrão do Python.

- Fluxo "Authorization Code" com PKCE (S256), cliente público: o navegador do sistema abre a página de entrada do
  provedor; a resposta volta para um servidor HTTP de uma vez só em 127.0.0.1 (e ::1), numa porta livre
  qualquer, pelo endereço http://localhost:<porta>/. O `state` é conferido; sem ele, o pedido é recusado.
- A senha da conta nunca passa pelo Correio: fica entre a pessoa e o provedor.
- O refresh token vai para o chaveiro (item tipo 'oauth2-refresh', ver chaveiro.py); o token de acesso fica só na
  memória, com a validade. Vencido (ou recusado pelo servidor), é renovado sozinho; se o provedor mandar um refresh
  token novo (rotação), o novo substitui o antigo no chaveiro.
- O endereço e o nome da conta vêm do id_token (só o conteúdo do JWT, para mostrar; não é usado para autorizar).
- Client IDs: /usr/local/share/pomar/correio/oauth.json (instalado pelo sistema) e, por cima,
  ~/.config/macbook-correio/oauth.json. Formato em oauth.json.exemplo. Sem client ID, uma mensagem clara.

Uso: `instalar()` registra o gancho no motor (motor.registrar_oauth). `Entrada(provedor).executar()` faz a entrada
(bloqueia: rode numa linha de execução) e devolve dict(email, nome, refresh, acesso, validade).
"""
import base64
import hashlib
import json
import os
import secrets
import select
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import chaveiro
import diario
import motor

TIPO_REFRESH = 'oauth2-refresh'          # item do chaveiro com o refresh token
TEMPO_ENTRADA = 300                       # segundos esperando a entrada no navegador
TEMPO_REDE = 30
MARGEM = 60                               # renova o token de acesso este tanto antes de vencer

PROVEDORES = {
    'microsoft': dict(
        nome='Microsoft', artigo='a', escopo_mail='imap.accessasuser.all',
        autorizar='https://login.microsoftonline.com/consumers/oauth2/v2.0/authorize',
        token='https://login.microsoftonline.com/consumers/oauth2/v2.0/token',
        escopos='https://outlook.office.com/IMAP.AccessAsUser.All https://outlook.office.com/SMTP.Send '
                'offline_access openid email profile',
        extra={'prompt': 'select_account'}),
    'google': dict(
        nome='Google', artigo='o', escopo_mail='https://mail.google.com/',
        autorizar='https://accounts.google.com/o/oauth2/v2/auth',
        token='https://oauth2.googleapis.com/token',
        escopos='https://mail.google.com/ openid email profile',
        extra={'access_type': 'offline', 'prompt': 'consent'},
        # o Google só troca o código pelo token com o client_secret do app (cliente "App para computador"); ele não
        # vai para o código público: sem ele, o Mail esconde "Entrar com o Google" e oferece a senha de app
        exige_segredo=True),
}
# provedor de conta (motor.PROVEDORES) → provedor OAuth
DA_CONTA = {'outlook': 'microsoft', 'gmail': 'google'}

ARQUIVOS_CONFIG = ['/usr/local/share/pomar/correio/oauth.json',
                   os.path.join(os.path.dirname(os.path.abspath(__file__)), 'oauth.json'),
                   os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'),
                                'macbook-correio', 'oauth.json')]

PAGINA = '''<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>{titulo}</title>
<style>body{{font-family:system-ui,sans-serif;background:#f5f5f7;color:#1d1d1f;display:flex;align-items:center;
justify-content:center;height:90vh;margin:0}}div{{text-align:center}}h1{{font-size:24px;font-weight:600}}
p{{color:#6e6e73}}@media(prefers-color-scheme:dark){{body{{background:#1e1e1e;color:#f5f5f7}}}}</style></head>
<body><div><h1>{titulo}</h1><p>{texto}</p></div></body></html>'''


def _o(nome):
    """'a Microsoft' / 'o Google' (o artigo certo nas mensagens)."""
    p = next((p for p in PROVEDORES.values() if p['nome'] == nome), None)
    return f"{p['artigo'] if p else 'o'} {nome}"


def _O(nome):
    t = _o(nome)
    return t[0].upper() + t[1:]


def _do(nome):
    return 'd' + _o(nome)


def _no(nome):
    return 'n' + _o(nome)


class ErroOAuth(motor.ErroCorreio):
    """Erro na entrada ou na renovação (texto para o usuário, sem tokens)."""


class SemClientId(ErroOAuth):
    """Não há client ID configurado para o provedor."""


class Revogado(ErroOAuth):
    """O refresh token não vale mais (revogado, senha trocada, expirado): é preciso entrar de novo."""


class Cancelado(ErroOAuth):
    """A pessoa cancelou a entrada (ou o tempo acabou)."""


# ---------------------------------------------------------------- configuração

def ler_config():
    """Junta os arquivos de ARQUIVOS_CONFIG (os últimos valem mais). Só client_id e client_secret."""
    cfg = {}
    for arq in ARQUIVOS_CONFIG:
        try:
            with open(arq, encoding='utf-8') as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict):
            continue
        for prov, v in d.items():
            if prov in PROVEDORES and isinstance(v, dict):
                for k in ('client_id', 'client_secret'):
                    if isinstance(v.get(k), str) and v[k].strip():
                        cfg.setdefault(prov, {})[k] = v[k].strip()
    return cfg


def client(provedor):
    """(client_id, client_secret ou None). Sem client ID: SemClientId com a explicação."""
    c = ler_config().get(provedor, {})
    if not c.get('client_id'):
        nome = PROVEDORES[provedor]['nome']
        raise SemClientId(f'A entrada com {_o(nome)} ainda não foi configurada neste computador: falta o '
                          f'identificador do app (client ID) {_do(nome)}. Quem cuida do sistema deve colocá-lo em '
                          f'/usr/local/share/pomar/correio/oauth.json (veja o README do Correio).')
    if PROVEDORES[provedor].get('exige_segredo') and not c.get('client_secret'):
        nome = PROVEDORES[provedor]['nome']
        raise SemClientId(f'A entrada com {_o(nome)} não está disponível neste computador: falta o segredo do app '
                          f'(client_secret) {_do(nome)}. Use uma senha de app, ou coloque o seu próprio cliente OAuth '
                          f'em /usr/local/share/pomar/correio/oauth.json (veja o README do Correio).')
    return c['client_id'], c.get('client_secret')


def configurado(provedor):
    try:
        client(provedor)
        return True
    except SemClientId:
        return False


def provedor_de(conta):
    """O provedor OAuth de uma conta (pela chave 'oauth' ou pelo provedor da conta), ou None."""
    p = conta.get('oauth') or (DA_CONTA.get(conta.get('provedor')) if conta.get('auth') == 'oauth2' else None)
    return p if p in PROVEDORES else None


# ---------------------------------------------------------------- utilidades

def _b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')


def pkce():
    """(verificador, desafio S256)."""
    v = _b64url(secrets.token_bytes(48))
    return v, _b64url(hashlib.sha256(v.encode('ascii')).digest())


def ler_id_token(id_token):
    """O conteúdo (payload) do JWT, sem verificar a assinatura: só para mostrar o endereço e o nome."""
    try:
        p = id_token.split('.')[1]
        d = json.loads(base64.urlsafe_b64decode(p + '=' * (-len(p) % 4)))
        return d if isinstance(d, dict) else {}
    except (AttributeError, IndexError, ValueError):
        return {}


def _post(url, campos, nome, troca=False):
    """POST de formulário no endpoint de token; devolve o JSON. Erros viram ErroOAuth/Revogado.
    troca=True: é a troca do código da entrada (um invalid_grant ali não é acesso revogado)."""
    diario.info(f"oauth: {nome}: pedindo token ({campos.get('grant_type')})")
    dados = urllib.parse.urlencode(campos).encode('ascii')
    pedido = urllib.request.Request(url, data=dados, headers={'Content-Type': 'application/x-www-form-urlencoded',
                                                              'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(pedido, timeout=TEMPO_REDE) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read().decode('utf-8'))
        except (ValueError, OSError):
            d = {}
        erro = d.get('error', '') if isinstance(d, dict) else ''
        desc = (d.get('error_description') or '') if isinstance(d, dict) else ''
        diario.erro(f"oauth: {nome}: {campos.get('grant_type')} recusado: HTTP {e.code} {erro} {desc[:300]}")
        if erro == 'invalid_grant' and troca:
            raise ErroOAuth(f'{_O(nome)} recusou o código da entrada (invalid_grant: ele vale uma vez só e por '
                            'poucos minutos). Tente entrar de novo.') from None
        if erro == 'invalid_grant':
            raise Revogado(f'{_O(nome)} não aceitou mais a entrada desta conta (acesso revogado ou vencido). Abra '
                           'Ajustes ▸ Contas e clique em “Entrar de novo”.') from None
        if erro in ('invalid_client', 'unauthorized_client'):
            raise ErroOAuth(f'{_O(nome)} recusou o identificador do app (client ID). Confira o oauth.json.') from None
        raise ErroOAuth(f'{_O(nome)} recusou o pedido ({erro or e.code}{": " + desc[:160] if desc else ""}).') \
            from None
    except (OSError, ValueError) as e:
        diario.erro(f'oauth: {nome}: sem conexão com o endpoint de token: {type(e).__name__}: {e}')
        raise ErroOAuth(f'Sem conexão com {_o(nome)} ({type(e).__name__}).') from None


# ---------------------------------------------------------------- entrada no navegador

def _abrir_navegador(url):
    subprocess.Popen(['xdg-open', url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


class Entrada:
    """Uma entrada: Entrada('microsoft').executar() → dict(email, nome, refresh, acesso, validade).

    abrir(url): abre o navegador (padrão: xdg-open). dica: o endereço já conhecido (login_hint, em Entrar de novo).
    cancelar() de outra linha de execução interrompe a espera."""

    def __init__(self, provedor, abrir=None, tempo=TEMPO_ENTRADA, dica=None):
        if provedor not in PROVEDORES:
            raise ErroOAuth('Provedor sem entrada OAuth.')
        self.provedor = provedor
        self.p = PROVEDORES[provedor]
        self.client_id, self.client_secret = client(provedor)      # SemClientId antes de abrir qualquer coisa
        self.abrir = abrir or _abrir_navegador
        self.tempo = tempo
        self.dica = dica
        self._parar = threading.Event()
        self.socks = []
        self.porta = None
        self.url = None

    def cancelar(self):
        self._parar.set()

    def _escutar(self):
        s4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s4.bind(('127.0.0.1', 0))
        s4.listen(8)
        self.porta = s4.getsockname()[1]
        self.socks = [s4]
        try:                       # o navegador pode resolver localhost para ::1 primeiro
            s6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            s6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            s6.bind(('::1', self.porta))
            s6.listen(8)
            self.socks.append(s6)
        except OSError:
            pass
        self.redirect = f'http://localhost:{self.porta}/'

    def _fechar(self):
        for s in self.socks:
            try:
                s.close()
            except OSError:
                pass
        self.socks = []

    def montar_url(self, state, desafio):
        q = dict(client_id=self.client_id, response_type='code', redirect_uri=self.redirect,
                 scope=self.p['escopos'], state=state, code_challenge=desafio, code_challenge_method='S256',
                 **self.p.get('extra', {}))
        if self.dica:
            q['login_hint'] = self.dica
        return self.p['autorizar'] + '?' + urllib.parse.urlencode(q)

    @staticmethod
    def _responder(c, codigo, titulo, texto):
        corpo = PAGINA.format(titulo=titulo, texto=texto).encode('utf-8')
        cab = (f'HTTP/1.1 {codigo}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(corpo)}\r\n'
               'Cache-Control: no-store\r\nConnection: close\r\n\r\n').encode('ascii')
        try:
            c.sendall(cab + corpo)
        except OSError:
            pass

    def _esperar_codigo(self, state):
        """Atende o navegador até chegar a resposta com o state certo. Devolve (code, conexão): a página final só
        é mandada depois da troca do código (assim o navegador também mostra se deu errado)."""
        fim = time.monotonic() + self.tempo
        nome = self.p['nome']
        while True:
            if self._parar.is_set():
                raise Cancelado('Entrada cancelada.')
            resta = fim - time.monotonic()
            if resta <= 0:
                raise Cancelado('O tempo para entrar no navegador acabou. Tente de novo.')
            prontos, _, _ = select.select(self.socks, [], [], min(0.25, resta))
            for s in prontos:
                try:
                    c, end = s.accept()
                except OSError:
                    continue
                guardar = False
                try:
                    c.settimeout(5)
                    dados = b''
                    while b'\r\n\r\n' not in dados and len(dados) < 16384:
                        b = c.recv(4096)
                        if not b:
                            break
                        dados += b
                    linha = dados.split(b'\r\n', 1)[0].decode('latin-1').split(' ')
                    if len(linha) < 2 or linha[0] != 'GET':
                        self._responder(c, '405 Method Not Allowed', 'Pedido inválido', '')
                        continue
                    url = urllib.parse.urlsplit(linha[1])
                    q = dict(urllib.parse.parse_qsl(url.query))
                    diario.info(f"oauth: {nome}: navegador voltou ({end[0]}, {url.path}, campos "
                                f"{sorted(q)})")
                    if url.path != '/' or not q:
                        self._responder(c, '404 Not Found', 'Não encontrado', '')
                        continue
                    if not secrets.compare_digest(q.get('state', ''), state):
                        diario.erro(f'oauth: {nome}: resposta com state errado (recusada)')
                        self._responder(c, '400 Bad Request', 'Pedido recusado',
                                        'Esta resposta não pertence a esta entrada. Volte ao Mail e tente de novo.')
                        continue
                    if q.get('error'):
                        diario.erro(f"oauth: {nome}: o provedor devolveu erro {q['error']} "
                                    f"{q.get('error_description', '')[:200]}")
                        self._responder(c, '200 OK', 'Entrada não concluída', 'Pode voltar ao Mail.')
                        if q['error'] == 'access_denied':
                            raise Cancelado(f'A entrada {_no(nome)} foi cancelada ou o acesso foi negado.')
                        raise ErroOAuth(f'{_O(nome)} não concluiu a entrada ({q["error"]}).')
                    if not q.get('code'):
                        self._responder(c, '400 Bad Request', 'Pedido recusado', 'Resposta sem código.')
                        continue
                    guardar = True
                    return q['code'], c
                except (OSError, UnicodeError, ValueError) as e:
                    diario.info(f'oauth: {nome}: conexão do navegador ignorada ({type(e).__name__})')
                    continue
                finally:
                    if not guardar:
                        try:
                            c.close()
                        except OSError:
                            pass

    def executar(self):
        nome = self.p['nome']
        verificador, desafio = pkce()
        state = secrets.token_urlsafe(24)
        self._escutar()
        c = None
        try:
            self.url = self.montar_url(state, desafio)
            diario.info(f'oauth: {nome}: entrada iniciada (retorno em {self.redirect}, '
                        f'{"também" if len(self.socks) > 1 else "sem"} ::1)')
            try:
                self.abrir(self.url)
            except OSError as e:
                diario.erro(f'oauth: {nome}: não abriu o navegador: {e}')
                raise ErroOAuth('Não foi possível abrir o navegador.') from None
            code, c = self._esperar_codigo(state)
            self._fechar()                     # mais ninguém entra; a conexão do navegador segue aberta
            try:
                res = self._trocar(code, verificador)
            except ErroOAuth as e:
                self._responder(c, '200 OK', 'Não deu certo', f'{e} Volte ao Mail.')
                raise
            self._responder(c, '200 OK', 'Pronto, pode voltar ao Mail',
                            'A sua conta foi conectada. Esta aba já pode ser fechada.')
            diario.info(f'oauth: {nome}: entrada concluída')
            return res
        except Cancelado as e:
            diario.info(f'oauth: {nome}: {e}')
            raise
        finally:
            self._fechar()
            if c is not None:
                try:
                    c.close()
                except OSError:
                    pass

    def _trocar(self, code, verificador):
        nome = self.p['nome']
        campos = dict(grant_type='authorization_code', code=code, redirect_uri=self.redirect,
                      client_id=self.client_id, code_verifier=verificador)
        if self.client_secret:
            campos['client_secret'] = self.client_secret
        r = _post(self.p['token'], campos, nome, troca=True)
        diario.info(f"oauth: {nome}: resposta do token com {sorted(r)}; escopos: {r.get('scope', '?')}")
        if not r.get('access_token'):
            raise ErroOAuth(f'{_O(nome)} não devolveu o token de acesso.')
        if not r.get('refresh_token'):
            raise ErroOAuth(f'{_O(nome)} não devolveu o refresh token (acesso offline). Remova o acesso do app na '
                            'sua conta e entre de novo.')
        escopos = (r.get('scope') or '').lower().split()
        if escopos and self.p['escopo_mail'] not in ' '.join(escopos):
            raise ErroOAuth(f'Faltou permitir o acesso ao e-mail na página {_do(nome)}: marque a caixa “Ler, '
                            'escrever, enviar e excluir…” (acesso ao e-mail) e entre de novo.'
                            if self.provedor == 'google' else
                            f'{_O(nome)} não deu a permissão de acesso ao e-mail (IMAP/SMTP). Entre de novo e '
                            'aceite as permissões.')
        info = ler_id_token(r.get('id_token', ''))
        email_ = info.get('email') or info.get('preferred_username') or ''
        if '@' not in email_:
            diario.erro(f"oauth: {nome}: id_token sem e-mail (campos {sorted(info)})")
            raise ErroOAuth(f'{_O(nome)} não informou o endereço de e-mail da conta.')
        return dict(email=email_.strip(), nome=(info.get('name') or '').strip(), refresh=r['refresh_token'],
                    acesso=r['access_token'], validade=time.time() + int(r.get('expires_in') or 3600))


# ---------------------------------------------------------------- tokens de acesso (memória) e renovação

_trava = threading.Lock()
_cache = {}                 # id da conta → (token de acesso, validade em time.time())


def lembrar(conta_id, acesso, validade):
    """Guarda o token de acesso na memória (depois de uma entrada)."""
    with _trava:
        _cache[conta_id] = (acesso, validade)


def esquecer(conta):
    """Joga fora o token de acesso da memória (o servidor o recusou): o próximo pedido renova."""
    with _trava:
        _cache.pop(conta['id'] if isinstance(conta, dict) else conta, None)


def guardar_refresh(conta, refresh):
    chaveiro.gravar(conta['id'], TIPO_REFRESH, refresh, f"Correio: {conta['email']} (OAuth2)")


def renovar(conta):
    """refresh_token → token de acesso novo (e grava o refresh token novo, se o provedor trocou)."""
    prov = provedor_de(conta)
    nome = PROVEDORES[prov]['nome']
    try:
        refresh = chaveiro.ler(conta['id'], TIPO_REFRESH)
    except chaveiro.SemChaveiro as e:
        raise ErroOAuth(str(e)) from None
    if not refresh:
        diario.erro(f"oauth: {conta['id']}: sem refresh token no chaveiro")
        raise Revogado(f'Falta entrar {_no(nome)} com esta conta. Abra Ajustes ▸ Contas e clique em '
                       '“Entrar de novo”.')
    client_id, segredo = client(prov)
    campos = dict(grant_type='refresh_token', refresh_token=refresh, client_id=client_id)
    if segredo:
        campos['client_secret'] = segredo
    if prov == 'microsoft':
        campos['scope'] = PROVEDORES[prov]['escopos']
    r = _post(PROVEDORES[prov]['token'], campos, nome)
    if not r.get('access_token'):
        raise ErroOAuth(f'{_O(nome)} não devolveu o token de acesso.')
    novo = r.get('refresh_token')
    if novo and novo != refresh:
        try:
            guardar_refresh(conta, novo)
        except chaveiro.SemChaveiro:
            pass
    validade = time.time() + int(r.get('expires_in') or 3600)
    _cache[conta['id']] = (r['access_token'], validade)
    diario.info(f"oauth: {conta['id']}: token renovado{' (refresh token trocado)' if novo and novo != refresh else ''}")
    return r['access_token']


def token_para(conta):
    """O gancho do motor: um token de acesso válido para a conta (renova se preciso)."""
    if not provedor_de(conta):
        # conta OAuth2 "à mão" (Outra Conta): o token de acesso vem de fora, no item 'oauth2' do chaveiro
        t = chaveiro.ler(conta['id'], 'oauth2')
        if not t:
            raise motor.ErroCorreio('Esta conta usa OAuth2, mas não há token. Veja o README (OAuth2).')
        return t
    with _trava:
        t = _cache.get(conta['id'])
        if t and t[1] - MARGEM > time.time():
            return t[0]
        return renovar(conta)


def instalar():
    """Registra o gancho no motor (o app chama ao iniciar)."""
    motor.registrar_oauth(token_para, esquecer)
