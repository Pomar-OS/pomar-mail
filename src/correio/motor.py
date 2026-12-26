"""Motor do Correio (sem Qt): IMAP (imaplib), IMAP IDLE (conexão própria numa linha de execução), SMTP (smtplib).

- Contas IMAP/SMTP com TLS: 'ssl' (TLS direto, 993/465) ou 'starttls' (143/587). 'nenhuma' só é aceita para
  127.0.0.1/localhost (relés locais e os testes).
- Autenticação por senha (LOGIN / AUTH) ou por OAuth2 (XOAUTH2): o token vem de `registrar_oauth(func, esquecer)`
  (oauth.py: Entrar com a Microsoft / com o Google) ou de um item 'oauth2' no chaveiro. Token recusado pelo
  servidor: esquecer(conta) e uma segunda tentativa com um token renovado.
- Sincronizar: pastas (LIST com SPECIAL-USE, ou pelo nome), novos UIDs, marcadores, apagadas no servidor,
  UIDVALIDITY. Os corpos pequenos vêm junto (a prévia de duas linhas); os outros, ao abrir.
- Mover, Arquivar, Apagar (para o Lixo), Spam, marcadores (\\Seen, \\Flagged e as cores do Mail: $MailFlagBit0-2),
  Rascunhos (APPEND em Rascunhos, trocando o anterior), Enviadas (APPEND, menos Gmail e Outlook, que já guardam).
- Regras (regras.py): nas mensagens novas da Caixa de Entrada, a cada sincronização (IDLE, intervalo, Obter
  Mensagens), e com "Aplicar Agora" numa caixa; as ações vão em lote ao servidor (STORE, MOVE).
- Apagar Todas as Mensagens de uma caixa (para o Lixo) e Esvaziar o Lixo (de vez), em lotes por UID, sem baixar nada.
- Trabalhador: uma fila por conta, numa linha de execução; o resultado volta por uma função (o app usa um sinal Qt).

A senha só passa pela memória: vem do chaveiro na hora de conectar e não é guardada nem impressa.
"""
import imaplib
import queue
import re
import select
import smtplib
import socket
import ssl
import threading
import time
import traceback

import chaveiro
import diario
import mime
import regras as R
from banco import Banco, flags_set

TEMPO = 30                       # segundos de espera da rede
LIMITE_INICIAL = {'inbox': 1500}  # quantas mensagens trazer na primeira vez (por pasta)
LIMITE_PADRAO = 400
PREVIA_MAX = 200 * 1024          # corpos até este tamanho vêm junto com o cabeçalho
PREVIA_N = 60                    # quantos corpos por pasta em cada sincronização
PARCIAL = 64 * 1024              # prévia das mensagens sem corpo: os primeiros 64 KB bastam para o texto/HTML
GRANDE = 8 * 1024 * 1024         # acima disso, só baixa com o botão "Baixar Mensagem Completa"
CAMPOS = 'FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES REPLY-TO CONTENT-TYPE LIST-UNSUBSCRIBE LIST-ID'

# Cores das bandeiras do Mail: os bits $MailFlagBit0..2 (sem bits e com \Flagged = vermelho)
CORES_BANDEIRA = [('vermelho', 'Vermelho', '#ff453a', 0), ('laranja', 'Laranja', '#ff9f0a', 1),
                  ('amarelo', 'Amarelo', '#ffd60a', 2), ('verde', 'Verde', '#32d74b', 3),
                  ('azul', 'Azul', '#0a84ff', 4), ('roxo', 'Roxo', '#bf5af2', 5), ('cinza', 'Cinza', '#98989d', 6)]
BITS = ['$MailFlagBit0', '$MailFlagBit1', '$MailFlagBit2']

PROVEDORES = {
    'icloud': dict(nome='iCloud', imap=('imap.mail.me.com', 993, 'ssl'), smtp=('smtp.mail.me.com', 587, 'starttls'),
                   usuario='email', salvar_enviadas=True,
                   ajuda='Use uma senha de app criada em appleid.apple.com ▸ Iniciar Sessão e Segurança.'),
    'gmail': dict(nome='Google', imap=('imap.gmail.com', 993, 'ssl'), smtp=('smtp.gmail.com', 465, 'ssl'),
                  usuario='email', salvar_enviadas=False,
                  ajuda='A entrada é pela página do Google, no navegador. A sua senha fica só com o Google.'),
    'outlook': dict(nome='Outlook.com', imap=('outlook.office365.com', 993, 'ssl'),
                    smtp=('smtp-mail.outlook.com', 587, 'starttls'), usuario='email', salvar_enviadas=False,
                    ajuda='Outlook.com, Hotmail e Live: a entrada é pela página da Microsoft, no navegador. A sua '
                          'senha fica só com a Microsoft.'),
    'yahoo': dict(nome='Yahoo!', imap=('imap.mail.yahoo.com', 993, 'ssl'), smtp=('smtp.mail.yahoo.com', 465, 'ssl'),
                  usuario='email', salvar_enviadas=True,
                  ajuda='Use uma senha de app (Segurança da Conta ▸ Gerar senha de app).'),
    'outra': dict(nome='Outra Conta de Mail…', imap=('', 993, 'ssl'), smtp=('', 587, 'starttls'), usuario='email',
                  salvar_enviadas=True, ajuda=''),
}

NOMES_ESPECIAIS = {
    'sent': ('sent', 'sent items', 'sent messages', 'sent mail', 'enviados', 'enviadas', 'itens enviados',
             'mensagens enviadas', '[gmail]/sent mail', '[gmail]/e-mails enviados'),
    'drafts': ('drafts', 'draft', 'rascunhos', 'rascunho', '[gmail]/drafts', '[gmail]/rascunhos'),
    'trash': ('trash', 'deleted items', 'deleted messages', 'lixeira', 'lixo', 'itens excluídos',
              '[gmail]/trash', '[gmail]/lixeira'),
    'junk': ('junk', 'spam', 'junk e-mail', 'junk email', 'bulk mail', 'lixo eletrônico', '[gmail]/spam'),
    'archive': ('archive', 'archives', 'arquivo', 'arquivos', 'arquivadas'),
}
USO_ESPECIAL = {'\\sent': 'sent', '\\drafts': 'drafts', '\\trash': 'trash', '\\junk': 'junk', '\\archive': 'archive',
                '\\all': 'all', '\\flagged': 'flaggedvirtual'}

_oauth = []

# ordem das caixas especiais na barra lateral (a do Mail do macOS)
ORDEM_ESPECIAL = ['inbox', 'drafts', 'sent', 'junk', 'trash', 'archive', 'all']


def chave_natural(texto):
    """Ordem "natural": sem acento e sem caixa, e os números pelo valor (2 antes de 10)."""
    import unicodedata
    t = ''.join(c for c in unicodedata.normalize('NFKD', texto or '') if not unicodedata.combining(c)).casefold()
    return [(0, int(x), '') if x.isdigit() else (1, 0, x) for x in re.split(r'(\d+)', t) if x != '']


def arvore_pastas(pastas):
    """As caixas de uma conta (linhas da tabela pastas) → árvore para a barra lateral e o menu Mover para.

    Cada nó: dict(caminho, rotulo, pasta (a linha, ou None num pai que não existe como caixa: \\Noselect), filhos).
    Hierarquia pelo delimitador de cada caixa ('Inbox/4 - Linux/Basic Linux' fica dentro de 'Inbox' e de
    '4 - Linux'); pais que faltam entram como grupos (não selecionáveis). Caixas especiais primeiro, na ordem do
    Mail; as especiais que só estão dentro de um grupo (o [Gmail]/… do Google) sobem para a raiz. O resto em ordem
    natural. Caixas parecidas com as especiais (um 'Trash' além do 'Deleted' com \\Trash) ficam com o próprio nome.
    O rótulo das especiais é o nome do Mail (Caixa de Entrada, Enviadas...): quem chama traduz pelo 'especial'."""
    nos = {}
    raiz = []

    def no(caminho, rotulo):
        if caminho not in nos:
            nos[caminho] = dict(caminho=caminho, rotulo=rotulo, pasta=None, filhos=[])
        return nos[caminho]
    for p in pastas:
        d = p.get('delim') or ''
        partes = p['nome'].split(d) if d else [p['nome']]
        n = no(p['nome'], partes[-1])
        n['pasta'] = p
    for p in pastas:
        d = p.get('delim') or ''
        partes = p['nome'].split(d) if d else [p['nome']]
        filho = nos[p['nome']]
        for i in range(len(partes) - 1, 0, -1):
            pai_c = d.join(partes[:i])
            pai = nos.get(pai_c)
            criado = pai is None
            pai = pai or no(pai_c, partes[i - 1])
            if filho not in pai['filhos']:
                pai['filhos'].append(filho)
            if not criado:
                break
            filho = pai
    filhos = {id(f) for n in nos.values() for f in n['filhos']}
    raiz = [n for n in nos.values() if id(n) not in filhos]

    def esp(n):
        return (n['pasta'] or {}).get('especial') or ''
    # especiais dentro de grupos que não são caixas ([Gmail]): sobem para a raiz
    for g in [n for n in nos.values() if n['pasta'] is None]:
        for f in [f for f in g['filhos'] if esp(f) in ORDEM_ESPECIAL]:
            g['filhos'].remove(f)
            raiz.append(f)
    raiz = [n for n in raiz if n['pasta'] is not None or n['filhos']]

    def ordenar(lst):
        lst.sort(key=lambda n: (ORDEM_ESPECIAL.index(esp(n)) if esp(n) in ORDEM_ESPECIAL else 99,
                                chave_natural(n['rotulo'])))
        for n in lst:
            ordenar(n['filhos'])
        return lst
    return ordenar(raiz)


class Interrompido(Exception):
    """O app está fechando: o trabalhador larga a tarefa no meio (sem falar com a janela, que já não existe)."""


class ErroCorreio(Exception):
    """Erro com texto para o usuário (sem senha e sem detalhes de protocolo demais)."""


def registrar_oauth(func, esquecer=None):
    """Gancho OAuth2: func(conta) → token de acesso (str); esquecer(conta) descarta o token que o servidor recusou
    (o próximo func renova). Sem gancho, usa o item 'oauth2' do chaveiro."""
    _oauth[:] = [func, esquecer]


def esquecer_oauth(conta):
    """O servidor recusou o token: avisa o gancho. True se vale tentar de novo (com um token renovado)."""
    if len(_oauth) > 1 and _oauth[1]:
        _oauth[1](conta)
        return True
    return False


def token_oauth(conta):
    if _oauth:
        return _oauth[0](conta)
    t = chaveiro.ler(conta['id'], 'oauth2')
    if not t:
        raise ErroCorreio('Esta conta usa OAuth2, mas não há token. Veja o README (OAuth2).')
    return t


def xoauth2(usuario, token):
    return f'user={usuario}\x01auth=Bearer {token}\x01\x01'


RECUSA_OAUTH = 'O servidor recusou a entrada (OAuth2). Abra Ajustes ▸ Contas e clique em “Entrar de novo”.'


def _oauth_imap(im, usuario, conta):
    """AUTHENTICATE XOAUTH2; recusado, renova o token e tenta mais uma vez. Na recusa o servidor manda um desafio
    com o erro (JSON): a resposta é uma linha vazia (o b'' abaixo), como pede o protocolo."""
    for vez in (0, 1):
        tok = token_oauth(conta)
        try:
            im.authenticate('XOAUTH2', lambda desafio, t=tok: b'' if desafio else xoauth2(usuario, t).encode())
            return
        except imaplib.IMAP4.error as e:
            diario.erro(f"imap: XOAUTH2 recusado (tentativa {vez + 1}): {e}")
            if vez or not esquecer_oauth(conta):
                raise


def _oauth_smtp(s, usuario, conta):
    for vez in (0, 1):
        tok = token_oauth(conta)
        try:
            s.auth('XOAUTH2', lambda desafio=None, t=tok: xoauth2(usuario, t) if desafio is None else '',
                   initial_response_ok=True)
            return
        except smtplib.SMTPAuthenticationError as e:
            diario.erro(f"smtp: XOAUTH2 recusado (tentativa {vez + 1}): {e.smtp_code}")
            if vez or not esquecer_oauth(conta):
                raise


# ---------------------------------------------------------------- UTF-7 modificado (nomes de pastas IMAP)

def utf7_codificar(s):
    import base64
    r, buf = [], []

    def soltar():
        if buf:
            b = ''.join(buf).encode('utf-16-be')
            r.append('&' + base64.b64encode(b).decode().rstrip('=').replace('/', ',') + '-')
            buf.clear()
    for c in s:
        if 0x20 <= ord(c) <= 0x7e:
            soltar()
            r.append('&-' if c == '&' else c)
        else:
            buf.append(c)
    soltar()
    return ''.join(r)


def utf7_decodificar(s):
    import base64

    def troca(m):
        t = m.group(1)
        if not t:
            return '&'
        t = t.replace(',', '/')
        return base64.b64decode(t + '=' * (-len(t) % 4)).decode('utf-16-be', 'replace')
    return re.sub(r'&([A-Za-z0-9+,]*)-', troca, s)


def citar(nome):
    return '"' + utf7_codificar(nome).replace('\\', '\\\\').replace('"', '\\"') + '"'


def conjunto(uids):
    """[1,2,3,7,8] → '1:3,7:8'."""
    uids = sorted(set(int(u) for u in uids))
    partes, i = [], 0
    while i < len(uids):
        j = i
        while j + 1 < len(uids) and uids[j + 1] == uids[j] + 1:
            j += 1
        partes.append(str(uids[i]) if i == j else f'{uids[i]}:{uids[j]}')
        i = j + 1
    return ','.join(partes)


# ---------------------------------------------------------------- respostas IMAP

_LISTA = re.compile(rb'\((?P<flags>[^)]*)\)\s+(?P<delim>"(?:[^"\\]|\\.)*"|NIL)\s+(?P<nome>.+)$')


def ler_list(linha):
    """b'(\\HasNoChildren \\Sent) "/" "Sent"' → (nome, delim, {flags})."""
    if isinstance(linha, tuple):            # nome em literal
        cab, nome = linha[0], linha[1]
        m = _LISTA.match(cab.rstrip() + b' ' + b'"' + nome.replace(b'"', b'\\"') + b'"')
    else:
        m = _LISTA.match(linha)
    if not m:
        return None
    flags = {f.lower() for f in m.group('flags').decode().split()}
    d = m.group('delim').decode()
    delim = '' if d == 'NIL' else d[1:-1].replace('\\\\', '\\')
    nome = m.group('nome').decode().strip()
    if nome.startswith('"'):
        nome = nome[1:-1].replace('\\"', '"').replace('\\\\', '\\')
    return utf7_decodificar(nome), delim, flags


def especial_de(nome, flags):
    if nome.upper() == 'INBOX':
        return 'inbox'
    for f in flags:
        if f in USO_ESPECIAL and USO_ESPECIAL[f] != 'flaggedvirtual':
            return USO_ESPECIAL[f]
    baixo = nome.lower()
    for esp, nomes in NOMES_ESPECIAIS.items():
        if baixo in nomes or baixo.split('/')[-1].split('.')[-1] in nomes:
            return esp
    return ''


def ler_fetch(dados):
    """Resposta de UID FETCH → [{uid, flags, tamanho, corpo(bytes|None)}]."""
    r = []
    itens = list(dados or [])
    i = 0
    while i < len(itens):
        it = itens[i]
        meta, corpo = b'', None
        if isinstance(it, tuple):
            meta, corpo = it[0], it[1]
            if i + 1 < len(itens) and isinstance(itens[i + 1], bytes):
                meta += itens[i + 1]
                i += 1
        elif isinstance(it, bytes):
            meta = it
        i += 1
        mu = re.search(rb'UID (\d+)', meta)
        if not mu:
            continue
        mf = re.search(rb'FLAGS \(([^)]*)\)', meta)
        ms = re.search(rb'RFC822\.SIZE (\d+)', meta)
        r.append(dict(uid=int(mu.group(1)), flags=mf.group(1).decode() if mf else None,
                      tamanho=int(ms.group(1)) if ms else 0, corpo=corpo))
    return r


def bandeira_cor(flags):
    """Índice da cor (0..6) pelas flags, ou None sem bandeira."""
    f = flags_set(flags) if isinstance(flags, str) else set(flags)
    if '\\Flagged' not in f:
        return None
    n = sum(1 << i for i, b in enumerate(BITS) if b in f)
    return n if n < 7 else 0


def flags_cor(indice):
    """Os bits $MailFlagBit de uma cor."""
    return {b for i, b in enumerate(BITS) if indice & (1 << i)}


# ---------------------------------------------------------------- conexões

def contexto_tls(conta):
    ctx = ssl.create_default_context(cafile=conta.get('ca') or None)
    return ctx


def _checar_seguranca(host, seg):
    if seg not in ('ssl', 'starttls') and host not in ('127.0.0.1', 'localhost', '::1'):
        raise ErroCorreio('Conexões sem TLS só são permitidas com este computador (127.0.0.1).')


def senha_de(conta, tipo='imap'):
    s = chaveiro.ler(conta['id'], tipo)
    if s is None and tipo == 'smtp':
        s = chaveiro.ler(conta['id'], 'imap')
    if s is None:
        raise ErroCorreio('Senha não encontrada no chaveiro. Abra Ajustes ▸ Contas e digite a senha de novo.')
    return s


def conectar_imap(conta, senha=None):
    host, porta, seg = conta['imap']
    _checar_seguranca(host, seg)
    diario.info(f"imap: conta {conta.get('id')}: conectando a {host}:{porta} ({seg}, {conta.get('auth') or 'senha'})")
    try:
        if seg == 'ssl':
            im = imaplib.IMAP4_SSL(host, int(porta), ssl_context=contexto_tls(conta), timeout=TEMPO)
        else:
            im = imaplib.IMAP4(host, int(porta), timeout=TEMPO)
            if seg == 'starttls':
                im.starttls(ssl_context=contexto_tls(conta))
    except ssl.SSLCertVerificationError:
        diario.erro(f'imap: certificado inválido em {host}')
        raise ErroCorreio(f'O certificado de {host} não é válido.') from None
    except (OSError, imaplib.IMAP4.error) as e:
        diario.erro(f'imap: sem conexão com {host}:{porta}: {type(e).__name__}: {e}')
        raise ErroCorreio(f'Não foi possível conectar a {host}:{porta} ({type(e).__name__}).') from None
    usuario = conta.get('usuario') or conta['email']
    try:
        if conta.get('auth') == 'oauth2':
            _oauth_imap(im, usuario, conta)
        else:
            im.login(usuario, senha if senha is not None else senha_de(conta, 'imap'))
    except (imaplib.IMAP4.error, ErroCorreio) as e:
        diario.erro(f"imap: conta {conta.get('id')}: entrada recusada: {type(e).__name__}: {e}")
        try:
            im.shutdown()
        except OSError:
            pass
        if isinstance(e, ErroCorreio):
            raise
        raise ErroCorreio(RECUSA_OAUTH if conta.get('auth') == 'oauth2' else
                          'O servidor recusou o nome de usuário ou a senha.') from None
    diario.info(f"imap: conta {conta.get('id')}: entrou")
    return im


def conectar_smtp(conta, senha=None):
    host, porta, seg = conta['smtp']
    _checar_seguranca(host, seg)
    diario.info(f"smtp: conta {conta.get('id')}: conectando a {host}:{porta} ({seg}, {conta.get('auth') or 'senha'})")
    try:
        if seg == 'ssl':
            s = smtplib.SMTP_SSL(host, int(porta), context=contexto_tls(conta), timeout=TEMPO)
        else:
            s = smtplib.SMTP(host, int(porta), timeout=TEMPO)
            s.ehlo()
            if seg == 'starttls':
                s.starttls(context=contexto_tls(conta))
                s.ehlo()
    except ssl.SSLCertVerificationError:
        diario.erro(f'smtp: certificado inválido em {host}')
        raise ErroCorreio(f'O certificado de {host} não é válido.') from None
    except (OSError, smtplib.SMTPException) as e:
        diario.erro(f'smtp: sem conexão com {host}:{porta}: {type(e).__name__}: {e}')
        raise ErroCorreio(f'Não foi possível conectar a {host}:{porta} ({type(e).__name__}).') from None
    usuario = conta.get('usuario_smtp') or conta.get('usuario') or conta['email']
    try:
        if conta.get('auth') == 'oauth2':
            _oauth_smtp(s, usuario, conta)
        elif s.has_extn('auth'):
            s.login(usuario, senha if senha is not None else senha_de(conta, 'smtp'))
    except (smtplib.SMTPAuthenticationError, ErroCorreio) as e:
        diario.erro(f"smtp: conta {conta.get('id')}: entrada recusada: {type(e).__name__}: {e}")
        s.close()
        if isinstance(e, ErroCorreio):
            raise
        raise ErroCorreio(RECUSA_OAUTH if conta.get('auth') == 'oauth2' else
                          'O servidor de envio recusou o nome de usuário ou a senha.') from None
    diario.info(f"smtp: conta {conta.get('id')}: entrou")
    return s


def testar_conta(conta, senha):
    """Entra no IMAP e no SMTP com a senha digitada (antes de gravar no chaveiro)."""
    im = conectar_imap(conta, senha)
    try:
        im.logout()
    except (OSError, imaplib.IMAP4.error):
        pass
    s = conectar_smtp(conta, senha)
    try:
        s.quit()
    except (OSError, smtplib.SMTPException):
        pass
    return True


def enviar(conta, msg, senha=None):
    """Envia (EmailMessage). O Bcc não vai no DATA (o send_message tira) mas recebe a mensagem."""
    s = conectar_smtp(conta, senha)
    try:
        de = mime.endereco(msg['From'])[1] or conta['email']
        recusados = s.send_message(msg, from_addr=de, to_addrs=mime.destinatarios(msg))
    except smtplib.SMTPRecipientsRefused:
        raise ErroCorreio('O servidor recusou todos os destinatários.') from None
    except smtplib.SMTPException as e:
        raise ErroCorreio(f'O servidor não aceitou a mensagem ({type(e).__name__}).') from None
    finally:
        try:
            s.quit()
        except (OSError, smtplib.SMTPException):
            pass
    return recusados


# ---------------------------------------------------------------- sessão IMAP (uma por trabalhador)

class Sessao:
    """Uma conexão IMAP de uma conta, reaberta quando cai; todas as operações passam por aqui."""

    def __init__(self, conta, banco):
        self.conta, self.banco = conta, banco
        self.im = None
        self.selecionada = None
        self.uidvalidity = 0
        self.caps = set()
        self._novos_todos = []
        self.regras = None           # função () → as regras (regras.py) desta conta; o Controle liga

    @property
    def cid(self):
        return self.conta['id']

    def abrir(self):
        if self.im is not None:
            try:
                self.im.noop()
                return self.im
            except (OSError, imaplib.IMAP4.error, imaplib.IMAP4.abort):
                self.im = None
        self.im = conectar_imap(self.conta)
        self.caps = {c.upper() for c in self.im.capabilities}
        try:
            typ, d = self.im.capability()
            if typ == 'OK' and d and d[0]:
                self.caps = {c.upper() for c in d[0].decode().split()}
        except (imaplib.IMAP4.error, OSError):
            pass
        self.selecionada = None
        return self.im

    def fechar(self):
        if self.im is not None:
            try:
                self.im.logout()
            except Exception:
                pass
        self.im = None

    def selecionar(self, pasta, so_leitura=False):
        im = self.abrir()
        chave = (pasta, so_leitura)
        if self.selecionada == chave:
            return im
        typ, d = im.select(citar(pasta), readonly=so_leitura)
        if typ != 'OK':
            self.selecionada = None
            raise ErroCorreio(f'Não foi possível abrir a caixa “{pasta}”.')
        self.selecionada = chave
        # o UIDVALIDITY só vem na resposta do SELECT (e o imaplib o consome na primeira leitura): fica guardado
        # para a caixa selecionada. Antes, uma segunda sincronização seguida da mesma caixa (dois avisos do IDLE)
        # lia 0, apagava o cache da Caixa de Entrada e baixava tudo de novo.
        uv = im.response('UIDVALIDITY')[1]
        self.uidvalidity = int(uv[-1]) if uv and uv[-1] else 0
        return im

    def _uid(self, *args):
        typ, d = self.abrir().uid(*args)
        if typ != 'OK':
            raise ErroCorreio(f'O servidor recusou {args[0]}.')
        return d

    # ---------- pastas
    def listar_pastas(self):
        im = self.abrir()
        usa = 'SPECIAL-USE' in self.caps
        typ, d = im.list('""', '*')
        if typ != 'OK':
            raise ErroCorreio('Não foi possível listar as caixas.')
        vistas = []
        for linha in d or []:
            if linha is None:
                continue
            l = ler_list(linha)
            if not l:
                continue
            nome, delim, flags = l
            if '\\noselect' in flags or '\\nonexistent' in flags:
                continue
            esp = especial_de(nome, flags if usa or any(f in USO_ESPECIAL for f in flags) else set())
            vistas.append((nome, delim, esp))
        # um uso especial por conta (o primeiro, preferindo o do SPECIAL-USE)
        usados = set()
        antigas = {p['nome'] for p in self.banco.pastas(self.cid)}
        for nome, delim, esp in vistas:
            if esp in usados:
                esp = ''
            if esp:
                usados.add(esp)
            self.banco.gravar_pasta(self.cid, nome, delim, esp)
        for nome in antigas - {v[0] for v in vistas}:
            self.banco.apagar_pasta(self.cid, nome)
        return self.banco.pastas(self.cid)

    def pasta_para(self, especial, criar=None):
        nome = self.banco.pasta_especial(self.cid, especial)
        if not nome and especial == 'archive':
            nome = self.banco.pasta_especial(self.cid, 'all')     # Gmail: arquivar = tirar da Caixa de Entrada
        if not nome and criar:
            im = self.abrir()
            typ, _ = im.create(citar(criar))
            if typ == 'OK':
                try:
                    im.subscribe(citar(criar))
                except imaplib.IMAP4.error:
                    pass
            self.banco.gravar_pasta(self.cid, criar, '/', especial)
            nome = criar
        return nome

    def subpastas(self, nome):
        """A caixa e as subpastas dela (as do cache), das mais fundas para a de cima."""
        p = self.banco.pasta(self.cid, nome) or {}
        d = p.get('delim') or '/'
        r = [x['nome'] for x in self.banco.pastas(self.cid) if x['nome'] == nome or x['nome'].startswith(nome + d)]
        return sorted(r, key=lambda n: (-n.count(d), n))

    def _protegida(self, nome):
        e = (self.banco.pasta(self.cid, nome) or {}).get('especial') or ''
        if e or nome.upper() == 'INBOX':
            raise ErroCorreio(f'“{nome}” é uma caixa especial da conta (Caixa de Entrada, Enviadas, Rascunhos, Lixo, '
                              'Lixo Eletrônico ou Arquivo) e não pode ser apagada nem renomeada.')

    def contar_caixas(self, nome):
        """Para a confirmação de "Apagar Caixa de Correio…": mensagens no servidor (a caixa e as subpastas) e
        quantas subpastas."""
        caixas = self.subpastas(nome) or [nome]
        im = self.abrir()
        n = 0
        for c in caixas:
            try:
                typ, d = im.status(citar(c), '(MESSAGES)')
                m = re.search(rb'MESSAGES\s+(\d+)', (d or [b''])[0] or b'') if typ == 'OK' else None
            except imaplib.IMAP4.error:
                m = None
            n += int(m.group(1)) if m else (self.banco.pasta(self.cid, c) or {}).get('total', 0)
        return dict(mensagens=n, subpastas=len(caixas) - 1)

    def apagar_pasta(self, nome):
        """Apaga a caixa e as subpastas, das mais fundas para cima: TODAS as mensagens de cada uma (as do servidor,
        não só as do cache) vão antes para o Lixo da conta, e só então vem o DELETE. Caixas especiais: recusa."""
        self._protegida(nome)
        caixas = self.subpastas(nome) or [nome]
        for c in caixas:
            self._protegida(c)
        lixo = self.pasta_para('trash', criar='Trash')
        if lixo in caixas:
            raise ErroCorreio('O Lixo não pode ficar dentro da caixa que vai ser apagada.')
        im = self.abrir()
        movidas = 0
        for c in caixas:
            self.selecionar(c)
            d = self._uid('SEARCH', None, 'ALL')
            uids = (d[0] or b'').split() if d else []
            if uids:
                todos = b','.join(uids).decode()
                if 'MOVE' in self.caps:
                    self._uid('MOVE', todos, citar(lixo))
                else:
                    self._uid('COPY', todos, citar(lixo))
                    self._uid('STORE', todos, '+FLAGS.SILENT', '(\\Deleted)')
                    im.expunge()
                movidas += len(uids)
            # a caixa sai da seleção antes do DELETE (sem apagar nada: as mensagens já foram para o Lixo)
            try:
                im.close()
            except imaplib.IMAP4.error:
                pass
            self.selecionada = None
            typ, r = im.delete(citar(c))
            if typ != 'OK':
                raise ErroCorreio(f'O servidor não apagou a caixa “{c}”: {(r or [b""])[0]!r}'.replace("b'", "'"))
            self.banco.apagar_pasta(self.cid, c)
        self.listar_pastas()
        try:
            self._sincronizar_pasta(lixo, 'trash')
        except ErroCorreio:
            pass
        return dict(movidas=movidas, caixas=len(caixas))

    def renomear_pasta(self, nome, novo):
        """RENAME (o servidor leva as subpastas junto). `novo` é só o último nome: a caixa fica na mesma mãe."""
        self._protegida(nome)
        p = self.banco.pasta(self.cid, nome) or {}
        d = p.get('delim') or '/'
        novo = novo.strip().replace(d, ' ')
        if not novo:
            raise ErroCorreio('Digite um nome.')
        destino = (nome.rsplit(d, 1)[0] + d + novo) if d in nome else novo
        if self.banco.pasta(self.cid, destino):
            raise ErroCorreio(f'Já existe uma caixa “{novo}” aqui.')
        im = self.abrir()
        self.selecionada = None
        try:
            im.close()
        except imaplib.IMAP4.error:
            pass
        typ, r = im.rename(citar(nome), citar(destino))
        if typ != 'OK':
            raise ErroCorreio(f'O servidor não renomeou a caixa “{nome}”.')
        for c in self.subpastas(nome):
            self.banco.apagar_pasta(self.cid, c)      # o cache das antigas sai; as novas sincronizam já
        for c in [x['nome'] for x in self.listar_pastas() if x['nome'] == destino or x['nome'].startswith(destino + d)]:
            try:
                self._sincronizar_pasta(c, '')
            except ErroCorreio:
                pass
        return destino

    def criar_pasta(self, nome, pai=None):
        if pai:
            d = (self.banco.pasta(self.cid, pai) or {}).get('delim') or '/'
            nome = pai + d + nome.strip().replace(d, ' ')
        im = self.abrir()
        typ, _ = im.create(citar(nome))
        if typ != 'OK':
            raise ErroCorreio(f'Não foi possível criar a caixa “{nome}”.')
        try:
            im.subscribe(citar(nome))
        except imaplib.IMAP4.error:
            pass
        self.listar_pastas()
        return nome

    # ---------- sincronizar
    def sincronizar(self, pastas=None, avisar=None):
        """Sincroniza as pastas (todas, ou as dadas). Devolve os ids novos não lidos da Caixa de Entrada."""
        if pastas is None:
            pastas = [p['nome'] for p in self.listar_pastas()]
            pastas.sort(key=lambda n: (self.banco.pasta(self.cid, n) or {}).get('especial') != 'inbox')
            if avisar:
                avisar(None)              # as caixas já aparecem na barra lateral, antes das mensagens
        novos_inbox = []
        for nome in pastas:
            p = self.banco.pasta(self.cid, nome)
            if not p:
                continue
            self._novos_todos = []
            try:
                n = self._sincronizar_pasta(nome, p.get('especial') or '', avisar)
            except ErroCorreio as e:
                diario.erro(f'sincronizar: {self.cid}: pasta pulada: {e}')
                continue
            if p.get('especial') == 'inbox' and p.get('uidvalidity'):
                # as regras: só nas que acabaram de chegar (na primeira sincronização da conta, nenhuma: as antigas
                # ficam para o "Aplicar Agora"), lidas ou não
                if self.regras and self._novos_todos:
                    self._regras_nas_novas(nome, self._novos_todos)
                    n = [i for i in n if (lambda m: m and m['pasta'] == nome and '\\Seen' not in m['flags'])(
                        self.banco.msg(i))]
                novos_inbox += n
            if avisar:
                avisar(nome)
        return novos_inbox

    def _sincronizar_pasta(self, nome, especial, avisar=None):
        self.selecionar(nome, so_leitura=True)
        antes = (self.banco.pasta(self.cid, nome) or {}).get('uidvalidity')
        conhecida = bool(antes) and antes == self.uidvalidity      # o cache desta caixa vale (não é recarga)
        if self.uidvalidity:
            self.banco.validade(self.cid, nome, self.uidvalidity)
        locais = self.banco.uids(self.cid, nome)
        d = self._uid('SEARCH', None, 'ALL')
        todos = sorted(int(x) for x in (d[0] or b'').split()) if d else []
        conj = set(todos)
        sumiram = [u for u in locais if u not in conj]
        if sumiram:
            self.banco.apagar_uids(self.cid, nome, sumiram)
        limite = LIMITE_INICIAL.get(especial, LIMITE_PADRAO) if not locais else 100000
        novos = [u for u in todos if u not in locais][-limite:]
        # marcadores do que já está aqui
        ficam = [u for u in todos if u in locais]
        for i in range(0, len(ficam), 1000):
            for f in ler_fetch(self._uid('FETCH', conjunto(ficam[i:i + 1000]), '(UID FLAGS)')):
                if f['flags'] is not None and flags_set(f['flags']) != flags_set(locais.get(f['uid'])):
                    self.banco.flags_uid(self.cid, nome, f['uid'], f['flags'])
        self.banco.commit()
        ids_novos = []
        for i in range(0, len(novos), 200):
            lote = novos[i:i + 200]
            for f in ler_fetch(self._uid('FETCH', conjunto(lote),
                                         f'(UID FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({CAMPOS})])')):
                cab = mime.cabecalhos(f['corpo'] or b'')
                ident = self.banco.gravar_cabecalho(self.cid, nome, f['uid'], cab, f['flags'] or '', f['tamanho'])
                ids_novos.append((ident, f['uid'], f['tamanho'], f['flags'] or ''))
            self.banco.commit()
            if avisar:
                self.banco.contar(self.cid, nome)
                avisar(nome)              # a lista mostra o que já chegou (a primeira vez pode ser longa)
        # corpos pequenos e recentes (a prévia)
        pequenos = [x for x in reversed(ids_novos) if x[2] <= PREVIA_MAX][:PREVIA_N]
        if pequenos:
            por_uid = {x[1]: x[0] for x in pequenos}
            for f in ler_fetch(self._uid('FETCH', conjunto(por_uid), '(UID BODY.PEEK[])')):
                if f['corpo'] and f['uid'] in por_uid:
                    try:
                        self.banco.gravar_corpo(por_uid[f['uid']], mime.ler(f['corpo']), f['corpo'])
                    except Exception:
                        traceback.print_exc()
        self.banco.contar(self.cid, nome)
        # as que chegaram de verdade (para as regras): na primeira vez da caixa, ou com UIDVALIDITY novo (que obriga
        # a baixar tudo de novo), nenhuma conta como nova
        self._novos_todos = [x[0] for x in ids_novos] if conhecida else []
        return [x[0] for x in ids_novos if '\\Seen' not in x[3]]

    # ---------- corpo e anexos
    def preencher_previas(self, ids):
        """Prévia das mensagens que aparecem na lista sem prévia (o app pede só as visíveis, até 40 por vez): do
        corpo já guardado, se houver; senão, dos primeiros 64 KB da mensagem (BODY.PEEK[]<0.65536>, não marca
        como lida). Mensagem inteira nesses 64 KB: o corpo fica guardado também. Devolve quantas mudaram."""
        por_pasta, feitas = {}, 0
        for i in list(ids)[:40]:
            m = self.banco.msg(i)
            if not m or m['previa'] or m['conta'] != self.cid:
                continue
            c = self.banco.corpo(i) if m['tem_corpo'] else None
            if c:
                t = c.get('texto') or ''
                p = mime.previa(mime.html_para_texto(c['html']) if (c.get('html') and not t.strip()) else t)
                if p:
                    self.banco.gravar_previa(i, p)
                    feitas += 1
                continue
            por_pasta.setdefault(m['pasta'], {})[m['uid']] = m
        for pasta, uids in por_pasta.items():
            try:
                self.selecionar(pasta, so_leitura=True)
                r = ler_fetch(self._uid('FETCH', conjunto(uids), f'(UID BODY.PEEK[]<0.{PARCIAL}>)'))
            except ErroCorreio as e:
                diario.erro(f'previas: {self.cid}: {pasta}: {e}')
                continue
            for f in r:
                m = uids.get(f['uid'])
                if not m or not f['corpo']:
                    continue
                try:
                    lido = mime.ler(f['corpo'])
                except Exception:
                    diario.erro(f'previas: {self.cid}: mensagem {m["id"]} ilegível', exc=True)
                    continue
                if m['tamanho'] and len(f['corpo']) >= m['tamanho']:
                    self.banco.gravar_corpo(m['id'], lido, f['corpo'])
                else:
                    self.banco.gravar_previa(m['id'], lido.get('previa', ''))
                feitas += 1 if lido.get('previa') else 0
        self.banco.commit()
        return feitas

    def baixar_corpo(self, ident, forcar=False):
        m = self.banco.msg(ident)
        if not m:
            raise ErroCorreio('A mensagem não existe mais.')
        if m['tamanho'] > GRANDE and not forcar:
            return 'grande'
        self.selecionar(m['pasta'], so_leitura=True)
        r = ler_fetch(self._uid('FETCH', str(m['uid']), '(UID BODY.PEEK[])'))
        if not r or not r[0]['corpo']:
            raise ErroCorreio('A mensagem não está mais no servidor.')
        bruto = r[0]['corpo']
        self.banco.gravar_corpo(ident, mime.ler(bruto), bruto)
        return bruto

    def baixar_secao(self, ident, anexo):
        m = self.banco.msg(ident)
        self.selecionar(m['pasta'], so_leitura=True)
        r = ler_fetch(self._uid('FETCH', str(m['uid']), f'(UID BODY.PEEK[{anexo["secao"]}])'))
        if not r or r[0]['corpo'] is None:
            raise ErroCorreio('O anexo não está mais no servidor.')
        return mime.decodificar_secao(r[0]['corpo'], anexo.get('cte'))

    # ---------- marcadores e mudanças
    def marcar(self, ids, mais=(), menos=()):
        por_pasta = {}
        for i in ids:
            m = self.banco.msg(i)
            if m:
                por_pasta.setdefault(m['pasta'], []).append(m)
        for pasta, ms in por_pasta.items():
            self.selecionar(pasta)
            uids = conjunto(m['uid'] for m in ms)
            if mais:
                self._uid('STORE', uids, '+FLAGS.SILENT', '(' + ' '.join(sorted(mais)) + ')')
            if menos:
                self._uid('STORE', uids, '-FLAGS.SILENT', '(' + ' '.join(sorted(menos)) + ')')
            for m in ms:
                f = (flags_set(m['flags']) | set(mais)) - set(menos)
                self.banco.mudar_flags(m['id'], f)

    def mover(self, ids, destino, sincronizar_destino=True):
        """Move para a pasta destino (MOVE, ou COPY + \\Deleted + EXPUNGE)."""
        por_pasta = {}
        for i in ids:
            m = self.banco.msg(i)
            if m and m['pasta'] != destino:
                por_pasta.setdefault(m['pasta'], []).append(m)
        for pasta, ms in por_pasta.items():
            im = self.selecionar(pasta)
            uids = conjunto(m['uid'] for m in ms)
            if 'MOVE' in self.caps:
                self._uid('MOVE', uids, citar(destino))
            else:
                self._uid('COPY', uids, citar(destino))
                self._uid('STORE', uids, '+FLAGS.SILENT', '(\\Deleted)')
                if 'UIDPLUS' in self.caps:
                    self._uid('EXPUNGE', uids)
                else:
                    im.expunge()
            self.banco.apagar_uids(self.cid, pasta, [m['uid'] for m in ms])
            self.banco.contar(self.cid, pasta)
        if por_pasta and sincronizar_destino:
            try:
                self._sincronizar_pasta(destino, (self.banco.pasta(self.cid, destino) or {}).get('especial', ''))
            except ErroCorreio:
                pass

    def apagar(self, ids):
        """Para o Lixo; quem já está no Lixo (ou num rascunho substituído) sai de vez."""
        lixo = self.pasta_para('trash', criar='Trash')
        fora, definitivo = [], []
        for i in ids:
            m = self.banco.msg(i)
            if not m:
                continue
            (definitivo if m['pasta'] == lixo else fora).append(i)
        if fora:
            self.mover(fora, lixo)
        if definitivo:
            self.apagar_de_vez(definitivo)

    def apagar_de_vez(self, ids):
        por_pasta = {}
        for i in ids:
            m = self.banco.msg(i)
            if m:
                por_pasta.setdefault(m['pasta'], []).append(m)
        for pasta, ms in por_pasta.items():
            im = self.selecionar(pasta)
            uids = conjunto(m['uid'] for m in ms)
            self._uid('STORE', uids, '+FLAGS.SILENT', '(\\Deleted)')
            if 'UIDPLUS' in self.caps:
                self._uid('EXPUNGE', uids)
            else:
                im.expunge()
            self.banco.apagar_uids(self.cid, pasta, [m['uid'] for m in ms])
            self.banco.contar(self.cid, pasta)

    def arquivar(self, ids):
        self.mover(ids, self.pasta_para('archive', criar='Archive'))

    def spam(self, ids):
        self.mover(ids, self.pasta_para('junk', criar='Junk'))

    # ---------- regras
    def _regras_nas_novas(self, pasta, ids):
        try:
            lst = R.da_conta(self.regras() or [], self.cid)
        except Exception:
            diario.erro(f'regras: {self.cid}: não foi possível ler as regras', exc=True)
            return None
        if not lst:
            return None
        diario.info(f'regras: {self.cid}: {len(ids)} novas em {pasta}, {len(lst)} regras')
        try:
            r = self.aplicar_regras(lst, pasta, ids)
        except ErroCorreio as e:
            diario.erro(f'regras: {self.cid}: {e}')
            return None
        if r['casaram']:
            diario.info(f"regras: {self.cid}: {r['casaram']} de {r['vistas']} novas ({r['movidas']} movidas, "
                        f"{r['lixo']} para o Lixo, {r['marcadas']} marcadas)")
        return r

    def _texto(self, m):
        """O corpo já baixado (para a condição "Corpo contém"), ou a prévia. Nada de rede."""
        c = self.banco.corpo(m['id']) if m.get('tem_corpo') else None
        if c:
            t = c.get('texto') or ''
            if not t.strip() and c.get('html'):
                t = mime.html_para_texto(c['html'])
            return t
        return m.get('previa') or ''

    def aplicar_regras(self, regras=None, pasta=None, ids=None, avisar=None, parar=None, lote=200):
        """Aplica as regras (as dadas, ou as da conta) às mensagens `ids` (ou a todas as do cache da caixa `pasta`;
        sem pasta, a Caixa de Entrada). Bandeiras em lote (UID STORE) e depois os destinos (UID MOVE, ou COPY +
        \\Deleted + EXPUNGE). avisar(feitas, total) a cada lote; parar: threading.Event (o botão Parar).
        Devolve dict(vistas, casaram, movidas, lixo, marcadas, erros, parado)."""
        if regras is None:
            regras = self.regras() if self.regras else []
        regras = R.da_conta(regras, self.cid) if regras else []
        pasta = pasta or self.banco.pasta_especial(self.cid, 'inbox') or 'INBOX'
        if ids is None:
            msgs = self.banco.listar('conta=? AND pasta=?', (self.cid, pasta), 1000000)
        else:          # só as que ainda estão na caixa (outra regra, ou outro aparelho, pode tê-las tirado)
            msgs = [m for m in (self.banco.msg(i) for i in ids) if m and m['conta'] == self.cid and m['pasta'] == pasta]
        res = dict(vistas=len(msgs), casaram=0, movidas=0, lixo=0, marcadas=0, erros=[], parado=False)
        if not regras or not msgs:
            return res
        pl = R.plano(regras, msgs, self._texto)
        res['casaram'] = len(pl)
        por_id = {m['id']: m for m in msgs}
        # 1) marcadores: só o que falta em cada uma, agrupado pelo conjunto de bandeiras
        grupos = {}
        for i, a in pl.items():
            falta = a['mais'] - flags_set(por_id[i]['flags'])
            if falta:
                if '\\Flagged' in falta:          # cor nova: tira os bits da cor antiga
                    falta = falta | (a['mais'] & set(BITS))
                grupos.setdefault(frozenset(falta), []).append(i)
        # 2) destinos (o Lixo é o mesmo do Apagar; caixa que não existe mais: erro e fica)
        destinos = {}
        lixo = None
        for i, a in pl.items():
            d = a['destino']
            if not d:
                continue
            if d[0] == 'lixo':
                lixo = lixo or self.pasta_para('trash', criar='Trash')
                alvo = lixo
            else:
                alvo = d[1]
                if not self.banco.pasta(self.cid, alvo):
                    msg = f'A caixa “{alvo}” não existe mais nesta conta.'
                    if msg not in res['erros']:
                        res['erros'].append(msg)
                    continue
            if alvo != por_id[i]['pasta']:
                destinos.setdefault(alvo, []).append(i)
        total = sum(len(v) for v in grupos.values()) + sum(len(v) for v in destinos.values())
        feitas = 0
        if avisar:
            avisar(0, total)
        for fl, lst in grupos.items():
            for k in range(0, len(lst), lote):
                if parar is not None and parar.is_set():
                    res['parado'] = True
                    return res
                parte = lst[k:k + lote]
                menos = (set(BITS) - fl) if '\\Flagged' in fl else ()
                self.marcar(parte, mais=fl, menos=menos)
                self.banco.commit()
                res['marcadas'] += len(parte)
                feitas += len(parte)
                if avisar:
                    avisar(feitas, total)
        for alvo, lst in destinos.items():
            for k in range(0, len(lst), lote):
                if parar is not None and parar.is_set():
                    res['parado'] = True
                    return res
                parte = lst[k:k + lote]
                self.mover(parte, alvo, sincronizar_destino=k + lote >= len(lst))
                res['lixo' if alvo == lixo else 'movidas'] += len(parte)
                feitas += len(parte)
                if avisar:
                    avisar(feitas, total)
        return res

    # ---------- apagar todas as mensagens de uma caixa / esvaziar o Lixo
    def contar_pasta(self, nome):
        """Quantas mensagens a caixa tem no servidor (STATUS), sem as subpastas; e se ela é o Lixo da conta."""
        im = self.abrir()
        n = None
        try:
            typ, d = im.status(citar(nome), '(MESSAGES)')
            m = re.search(rb'MESSAGES\s+(\d+)', (d or [b''])[0] or b'') if typ == 'OK' else None
            n = int(m.group(1)) if m else None
        except imaplib.IMAP4.error:
            pass
        if n is None:
            n = (self.banco.pasta(self.cid, nome) or {}).get('total', 0)
        p = self.banco.pasta(self.cid, nome) or {}
        return dict(mensagens=n, lixo=p.get('especial') == 'trash', especial=p.get('especial') or '',
                    subpastas=len(self.subpastas(nome)) - 1 if self.subpastas(nome) else 0)

    def esvaziar_pasta(self, nome, avisar=None, parar=None, lote=500):
        """Apagar Todas as Mensagens: TODAS as mensagens da caixa no servidor (não só as do cache) vão para o Lixo
        da conta, em lotes de UIDs (UID SEARCH ALL e UID MOVE, ou COPY + \\Deleted + UID EXPUNGE), sem baixar
        nada. Se a caixa É o Lixo, apaga de vez (\\Deleted + EXPUNGE): Esvaziar o Lixo. As subpastas não mudam.
        Devolve dict(feitas, total, definitivo, parado)."""
        p = self.banco.pasta(self.cid, nome)
        if not p:
            raise ErroCorreio(f'A caixa “{nome}” não existe nesta conta.')
        definitivo = p.get('especial') == 'trash'
        lixo = None if definitivo else self.pasta_para('trash', criar='Trash')
        if not definitivo and lixo == nome:
            definitivo = True
        im = self.selecionar(nome)
        d = self._uid('SEARCH', None, 'ALL')
        uids = sorted(int(x) for x in (d[0] or b'').split()) if d else []
        res = dict(feitas=0, total=len(uids), definitivo=definitivo, parado=False)
        if avisar:
            avisar(0, len(uids))
        for k in range(0, len(uids), lote):
            if parar is not None and parar.is_set():
                res['parado'] = True
                break
            parte = uids[k:k + lote]
            cj = conjunto(parte)
            if definitivo:
                self._uid('STORE', cj, '+FLAGS.SILENT', '(\\Deleted)')
                if 'UIDPLUS' in self.caps:
                    self._uid('EXPUNGE', cj)
                else:
                    im.expunge()
            elif 'MOVE' in self.caps:
                self._uid('MOVE', cj, citar(lixo))
            else:
                self._uid('COPY', cj, citar(lixo))
                self._uid('STORE', cj, '+FLAGS.SILENT', '(\\Deleted)')
                if 'UIDPLUS' in self.caps:
                    self._uid('EXPUNGE', cj)
                else:
                    im.expunge()
            self.banco.apagar_uids(self.cid, nome, parte)
            res['feitas'] += len(parte)
            if avisar:
                avisar(res['feitas'], len(uids))
        self.banco.contar(self.cid, nome)
        if lixo and res['feitas']:
            try:
                self._sincronizar_pasta(lixo, 'trash')
            except ErroCorreio:
                pass
        return res

    def anexar(self, pasta, bruto, flags='(\\Seen)'):
        """APPEND; devolve o UID novo (APPENDUID) ou None."""
        im = self.abrir()
        self.selecionada = None
        typ, d = im.append(citar(pasta), flags, imaplib.Time2Internaldate(time.time()), bruto)
        if typ != 'OK':
            raise ErroCorreio(f'Não foi possível gravar em “{pasta}”.')
        m = re.search(rb'APPENDUID \d+ (\d+)', d[0] or b'') if d else None
        return int(m.group(1)) if m else None

    def salvar_rascunho(self, bruto, anterior=None):
        """Grava o rascunho em Rascunhos e apaga a versão anterior (id local)."""
        pasta = self.pasta_para('drafts', criar='Drafts')
        uid = self.anexar(pasta, bruto, '(\\Draft \\Seen)')
        if anterior:
            try:
                self.apagar_de_vez([anterior])
            except ErroCorreio:
                pass
        self._sincronizar_pasta(pasta, 'drafts')
        if uid:
            m = self.banco.msg_uid(self.cid, pasta, uid)
            return m['id'] if m else None
        r = self.banco.caixa(self.cid, pasta, 1)
        return r[0]['id'] if r else None

    def guardar_enviada(self, bruto):
        if not self.conta.get('salvar_enviadas', True):
            return None
        pasta = self.pasta_para('sent', criar='Sent')
        uid = self.anexar(pasta, bruto, '(\\Seen)')
        try:
            self._sincronizar_pasta(pasta, 'sent')
        except ErroCorreio:
            pass
        return uid


# ---------------------------------------------------------------- IMAP IDLE (conexão própria)

class Idle(threading.Thread):
    """Fica em IDLE na Caixa de Entrada e chama mudou() quando chega ou sai mensagem.
    Conexão própria, com leitura por select() (o imaplib não tem IDLE no Python 3.12). Refaz o IDLE a cada
    25 min (RFC 2177) e reconecta com espera crescente se a rede cair."""

    def __init__(self, conta, mudou, pasta='INBOX', renovar=25 * 60):
        super().__init__(daemon=True, name=f'idle-{conta["id"]}')
        self.conta, self.mudou, self.pasta, self.renovar = conta, mudou, pasta, renovar
        self.parar_ev = threading.Event()
        self.sock = None
        self.buf = b''
        self.n = 0
        self.ativo = False
        self.sem_idle = False

    def parar(self):
        self.parar_ev.set()
        s = self.sock
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    # leitura de linhas com espera
    def _linha(self, espera=TEMPO):
        fim = time.time() + espera
        while b'\r\n' not in self.buf:
            if self.parar_ev.is_set():
                raise EOFError
            pend = self.sock.pending() if isinstance(self.sock, ssl.SSLSocket) else 0
            if not pend:
                resto = fim - time.time()
                if resto <= 0:
                    return None
                r, _, _ = select.select([self.sock], [], [], min(resto, 1.0))
                if not r:
                    continue
            d = self.sock.recv(65536)
            if not d:
                raise EOFError
            self.buf += d
        l, _, self.buf = self.buf.partition(b'\r\n')
        m = re.search(rb'\{(\d+)\}$', l)
        if m:                               # literal: junta ao resto da linha
            n = int(m.group(1))
            while len(self.buf) < n:
                r, _, _ = select.select([self.sock], [], [], TEMPO)
                if not r:
                    raise EOFError
                self.buf += self.sock.recv(65536)
            l += self.buf[:n]
            self.buf = self.buf[n:]
            resto = self._linha(espera)
            l += resto or b''
        return l

    def _cmd(self, texto, segredo=False):
        self.n += 1
        tag = f'P{self.n}'.encode()
        self.sock.sendall(tag + b' ' + texto + b'\r\n')
        while True:
            l = self._linha()
            if l is None:
                raise EOFError
            if l.startswith(tag + b' '):
                if not l[len(tag) + 1:].upper().startswith(b'OK'):
                    raise ErroCorreio('O servidor recusou a entrada.' if segredo else 'Comando recusado.')
                return l
            if l.startswith(b'* CAPABILITY'):
                self.caps = set(l.upper().split()[2:])
            elif l.startswith(b'+') and segredo:
                self.sock.sendall(b'\r\n')     # XOAUTH2 recusado: o desafio traz o erro; responde vazio

    @staticmethod
    def _str(s):
        b = s.encode('utf-8')
        if re.fullmatch(rb'[\x20-\x7e]*', b) and len(b) < 900:
            return b'"' + b.replace(b'\\', b'\\\\').replace(b'"', b'\\"') + b'"'
        return None

    def _conectar(self):
        host, porta, seg = self.conta['imap']
        _checar_seguranca(host, seg)
        s = socket.create_connection((host, int(porta)), timeout=TEMPO)
        if seg == 'ssl':
            s = contexto_tls(self.conta).wrap_socket(s, server_hostname=host)
        self.sock, self.buf, self.caps = s, b'', set()
        if self._linha() is None:
            raise EOFError
        if seg == 'starttls':
            self._cmd(b'STARTTLS')
            self.sock = contexto_tls(self.conta).wrap_socket(self.sock, server_hostname=host)
            self.buf = b''
        usuario = self.conta.get('usuario') or self.conta['email']
        if self.conta.get('auth') == 'oauth2':
            import base64
            t = base64.b64encode(xoauth2(usuario, token_oauth(self.conta)).encode())
            try:
                self._cmd(b'AUTHENTICATE XOAUTH2 ' + t, segredo=True)
            except ErroCorreio:
                esquecer_oauth(self.conta)       # na próxima volta, um token renovado
                raise
        else:
            senha = senha_de(self.conta, 'imap')
            u, p = self._str(usuario), self._str(senha)
            if u is None or p is None:
                raise ErroCorreio('Usuário ou senha com caracteres que o IDLE não envia; fica a verificação periódica.')
            self._cmd(b'LOGIN ' + u + b' ' + p, segredo=True)
            del senha, p
        self._cmd(b'CAPABILITY')
        if b'IDLE' not in self.caps:
            self.sem_idle = True
            raise ErroCorreio('O servidor não tem IDLE.')
        self._cmd(b'SELECT ' + citar(self.pasta).encode())

    def run(self):
        espera = 15
        while not self.parar_ev.is_set():
            try:
                self._conectar()
                espera = 15
                while not self.parar_ev.is_set():
                    if self._idle_uma_vez():
                        self.mudou()
            except ErroCorreio as e:
                diario.erro(f"idle: {self.conta['id']}: {e}")
                if self.sem_idle:
                    break
            except (OSError, EOFError, ssl.SSLError) as e:
                diario.info(f"idle: {self.conta['id']}: reconectando ({type(e).__name__})")
            finally:
                self.ativo = False
                try:
                    self.sock and self.sock.close()
                except OSError:
                    pass
                self.sock = None
            if self.parar_ev.wait(espera):
                break
            espera = min(espera * 2, 300)

    def _idle_uma_vez(self):
        """Um ciclo de IDLE: True se algo mudou."""
        self.n += 1
        tag = f'P{self.n}'.encode()
        self.sock.sendall(tag + b' IDLE\r\n')
        l = self._linha()
        if l is None or not l.startswith(b'+'):
            raise EOFError
        self.ativo = True
        mudou = False
        fim = time.time() + self.renovar
        while not self.parar_ev.is_set() and time.time() < fim:
            l = self._linha(min(5.0, max(0.1, fim - time.time())))
            if l is None:
                if mudou:
                    break
                continue
            if re.match(rb'\* \d+ (EXISTS|EXPUNGE|FETCH|RECENT)', l):
                mudou = True
                # junta rajadas: espera um instante por mais linhas e sai
                fim = min(fim, time.time() + 0.4)
        self.ativo = False
        self.sock.sendall(b'DONE\r\n')
        while True:
            l = self._linha()
            if l is None:
                raise EOFError
            if l.startswith(tag + b' '):
                break
            if re.match(rb'\* \d+ (EXISTS|EXPUNGE|FETCH)', l):
                mudou = True
        return mudou


# ---------------------------------------------------------------- trabalhador por conta

class Trabalhador(threading.Thread):
    """Fila de tarefas de uma conta, numa linha de execução própria (com a sua conexão IMAP e de banco).
    pedir(nome, *args, token=x) → retorno(conta, nome, args, resultado, erro, token) é chamado na linha do trabalhador
    (o app o liga a um sinal Qt, que entrega na linha da janela)."""

    def __init__(self, conta, caminho_banco, retorno, regras=None):
        super().__init__(daemon=True, name=f'correio-{conta["id"]}')
        self.conta, self.caminho_banco, self.retorno = conta, caminho_banco, retorno
        self.regras = regras         # função () → as regras (o Controle); None: sem regras (o das prévias)
        self.fila = queue.Queue()
        self.sessao = None
        self.ocupado = False
        self.parando = False

    def pedir(self, nome, *args, token=None, **kw):
        self.fila.put((nome, args, kw, token))

    def parar(self):
        self.parando = True
        self.fila.put(None)
        # uma leitura de rede em curso (FETCH de 200 cabeçalhos) acaba na hora
        sock = getattr(getattr(self.sessao, 'im', None), 'sock', None)
        if sock is not None and self.ocupado:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def run(self):
        banco = Banco(self.caminho_banco)
        self.sessao = Sessao(self.conta, banco)
        self.sessao.regras = self.regras
        while True:
            t = self.fila.get()
            if t is None or self.parando:
                break
            nome, args, kw, token = t
            self.ocupado = True
            res, erro = None, None
            try:
                if nome == 'enviar':
                    res = self._enviar(*args, **kw)
                else:
                    res = getattr(self.sessao, nome)(*args, **kw)
            except Interrompido:
                break
            except ErroCorreio as e:
                erro = str(e)
                self.sessao.selecionada = None
            except (OSError, imaplib.IMAP4.error, imaplib.IMAP4.abort, ssl.SSLError) as e:
                erro = f'Erro de rede ({type(e).__name__}).'
                self.sessao.im = None
            except Exception as e:
                traceback.print_exc()
                diario.erro(f'trabalhador: {nome}: erro interno', exc=True)
                erro = f'Erro interno ({type(e).__name__}).'
            self.ocupado = False
            if self.parando:
                break
            if erro:
                diario.erro(f"trabalhador: {self.conta['id']}: {nome}: {erro}")
            try:
                self.retorno(self.conta['id'], nome, args, res, erro, token)
            except Exception:
                traceback.print_exc()
        try:
            self.sessao.fechar()
        except Exception:
            pass
        banco.fechar()

    def _enviar(self, msg):
        enviar(self.conta, msg)
        bruto = mime.sem_cco(msg)
        try:
            self.sessao.guardar_enviada(bruto)
        except ErroCorreio:
            pass
        return True
