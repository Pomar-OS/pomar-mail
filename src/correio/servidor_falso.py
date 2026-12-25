"""Servidores falsos de IMAP4rev1 (com IDLE, MOVE, UIDPLUS, SPECIAL-USE, STARTTLS) e SMTP, só em 127.0.0.1,
para os testes do Correio. Nada de rede de verdade, nada de contas reais.

    imap = ImapFalso(usuario, senha, tls=None|'ssl'|'starttls', cert=(crt, key)); imap.iniciar()
    imap.entregar('INBOX', bytes)          # chega mensagem (avisa quem está em IDLE)
    smtp = SmtpFalso(usuario, senha); smtp.iniciar(); smtp.recebidas → [dict(de, para, dados)]
    oa = OAuthFalso(client_id, email); oa.iniciar()   # endpoints de autorização e de token (PKCE S256)
    ImapFalso(token=oa.aceita) / SmtpFalso(token=oa.aceita): XOAUTH2 só com um token de acesso emitido e válido
"""
import base64
import email
import email.policy
import hashlib
import json
import os
import re
import select
import socket
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import mime

CRLF = b'\r\n'


class _Linhas:
    """Leitor de linhas e literais sobre o socket (troca de socket no STARTTLS)."""

    def __init__(self, sock):
        self.sock, self.buf = sock, b''

    def pronto(self, espera):
        if self.buf:
            return True
        if isinstance(self.sock, ssl.SSLSocket) and self.sock.pending():
            return True
        r, _, _ = select.select([self.sock], [], [], espera)
        return bool(r)

    def _encher(self):
        d = self.sock.recv(65536)
        if not d:
            raise EOFError
        self.buf += d

    def linha(self):
        while CRLF not in self.buf:
            self._encher()
        l, _, self.buf = self.buf.partition(CRLF)
        return l

    def bytes(self, n):
        while len(self.buf) < n:
            self._encher()
        d, self.buf = self.buf[:n], self.buf[n:]
        return d


def _tokens(s):
    """Átomos, "strings", (listas) e [seções] de uma linha de comando IMAP (sem literais)."""
    r, i = [], 0
    while i < len(s):
        c = s[i]
        if c == ' ':
            i += 1
        elif c == '"':
            j, v = i + 1, []
            while s[j] != '"':
                if s[j] == '\\':
                    j += 1
                v.append(s[j])
                j += 1
            r.append(''.join(v))
            i = j + 1
        elif c == '(':
            n, j = 0, i
            while True:
                if s[j] == '(':
                    n += 1
                elif s[j] == ')':
                    n -= 1
                    if n == 0:
                        break
                j += 1
            r.append(s[i:j + 1])
            i = j + 1
        else:
            j = i
            prof = 0
            while j < len(s) and (s[j] != ' ' or prof):
                if s[j] in '[(':
                    prof += 1
                elif s[j] in '])':
                    prof -= 1
                j += 1
            r.append(s[i:j])
            i = j
    return r


def _conj(spec, maximo):
    r = set()
    for p in spec.split(','):
        a, _, b = p.partition(':')
        a = maximo if a == '*' else int(a)
        b = a if not b else (maximo if b == '*' else int(b))
        lo, hi = min(a, b), max(a, b)
        r.update(range(lo, hi + 1))
    return r


class Caixa:
    def __init__(self, nome, especial='', noselect=False):
        self.nome, self.especial, self.noselect = nome, especial, noselect
        self.uidvalidity = int(time.time()) % 100000 + 7
        self.uidnext = 1
        self.msgs = []        # dict(uid, flags:set, dados:bytes)

    def pôr(self, dados, flags=()):
        u = self.uidnext
        self.uidnext += 1
        self.msgs.append(dict(uid=u, flags=set(flags), dados=dados))
        return u


class ImapFalso:
    def __init__(self, usuario='ana@exemplo.test', senha='s3nh@-teste', tls=None, cert=None, idle=True,
                 move=True, token=None):
        self.usuario, self.senha, self.tls, self.cert = usuario, senha, tls, cert
        self.token = token
        self.caixas = {}
        for n, e in (('INBOX', ''), ('Sent', '\\Sent'), ('Drafts', '\\Drafts'), ('Trash', '\\Trash'),
                     ('Junk', '\\Junk'), ('Archive', '\\Archive'), ('Notícias', '')):
            self.caixas[n] = Caixa(n, e)
        self.trava = threading.RLock()
        self.mudanca = threading.Condition(self.trava)
        self.versao = 0
        self.log = []
        self.logins = 0
        self.apagadas = []
        self.idles = 0
        self.pedidos_body = []       # os BODY[...] pedidos (os testes conferem o que foi baixado)
        self.tem_idle, self.tem_move = idle, move
        self.sock = None

    # ---------- controle (testes)
    def entregar(self, caixa, dados, flags=()):
        with self.trava:
            u = self.caixas[caixa].pôr(dados, flags)
            self.versao += 1
            self.mudanca.notify_all()
            return u

    def iniciar(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(16)
        self.porta = self.sock.getsockname()[1]
        threading.Thread(target=self._aceitar, daemon=True).start()
        return self

    def parar(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _ctx(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*self.cert)
        return ctx

    def _aceitar(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._atender, args=(c,), daemon=True).start()

    # ---------- uma conexão
    def _atender(self, c):
        try:
            if self.tls == 'ssl':
                c = self._ctx().wrap_socket(c, server_side=True)
            Conexao(self, c).rodar()
        except (EOFError, OSError, ssl.SSLError):
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass

    def caps(self, tls_ativo):
        c = ['IMAP4rev1', 'UIDPLUS', 'SPECIAL-USE', 'AUTH=PLAIN', 'AUTH=XOAUTH2', 'LITERAL+']
        if self.tem_idle:
            c.append('IDLE')
        if self.tem_move:
            c.append('MOVE')
        if self.tls == 'starttls' and not tls_ativo:
            c.append('STARTTLS')
        return ' '.join(c)


class Conexao:
    def __init__(self, srv, sock):
        self.srv, self.sock = srv, sock
        self.l = _Linhas(sock)
        self.auth = False
        self.caixa = None
        self.so_leitura = False
        self.tls_ativo = srv.tls == 'ssl'

    def env(self, b):
        if isinstance(b, str):
            b = b.encode('utf-8')
        self.sock.sendall(b)

    def rodar(self):
        self.env(b'* OK [CAPABILITY ' + self.srv.caps(self.tls_ativo).encode() + b'] Falso pronto\r\n')
        while True:
            linha = self.l.linha()
            # literais {n} / {n+}
            while True:
                m = re.search(rb'\{(\d+)(\+?)\}$', linha)
                if not m:
                    break
                n = int(m.group(1))
                if not m.group(2):
                    self.env(b'+ pronto\r\n')
                dado = self.l.bytes(n)
                linha = linha[:m.start()] + b'"\x01' + base64.b64encode(dado) + b'"'
                linha += self.l.linha()
            texto = linha.decode('utf-8', 'replace')
            tag, _, resto = texto.partition(' ')
            cmd, _, args = resto.partition(' ')
            cmd = cmd.upper()
            self.srv.log.append(cmd if cmd in ('LOGIN', 'AUTHENTICATE') else f'{cmd} {args}'[:200])
            if cmd == 'UID':
                sub, _, args = args.partition(' ')
                cmd = 'UID ' + sub.upper()
            f = getattr(self, 'c_' + cmd.replace(' ', '_'), None)
            if not f:
                self.env(f'{tag} BAD comando desconhecido\r\n')
                continue
            if cmd not in ('CAPABILITY', 'LOGIN', 'AUTHENTICATE', 'STARTTLS', 'LOGOUT', 'NOOP') and not self.auth:
                self.env(f'{tag} NO entre primeiro\r\n')
                continue
            if f(tag, args) == 'fim':
                return

    @staticmethod
    def _arg(v):
        if v.startswith('\x01'):
            return base64.b64decode(v[1:]).decode('utf-8')
        return v

    @staticmethod
    def _arg_bytes(v):
        if v.startswith('\x01'):
            return base64.b64decode(v[1:])
        return v.encode('utf-8')

    # ---------- comandos
    def c_CAPABILITY(self, tag, args):
        self.env(f'* CAPABILITY {self.srv.caps(self.tls_ativo)}\r\n{tag} OK feito\r\n')

    def c_NOOP(self, tag, args):
        self.env(f'{tag} OK feito\r\n')

    def c_LOGOUT(self, tag, args):
        self.env(f'* BYE\r\n{tag} OK feito\r\n')
        return 'fim'

    def c_STARTTLS(self, tag, args):
        if self.srv.tls != 'starttls' or self.tls_ativo:
            self.env(f'{tag} BAD feito\r\n')
            return
        self.env(f'{tag} OK comece o TLS\r\n')
        self.sock = self.srv._ctx().wrap_socket(self.sock, server_side=True)
        self.l = _Linhas(self.sock)
        self.tls_ativo = True

    def c_LOGIN(self, tag, args):
        if self.srv.tls == 'starttls' and not self.tls_ativo:
            self.env(f'{tag} NO use STARTTLS\r\n')
            return
        t = [self._arg(x) for x in _tokens(args)]
        if len(t) == 2 and t[0] == self.srv.usuario and t[1] == self.srv.senha:
            self.auth = True
            self.srv.logins += 1
            self.env(f'{tag} OK [CAPABILITY {self.srv.caps(self.tls_ativo)}] entrou\r\n')
        else:
            self.env(f'{tag} NO [AUTHENTICATIONFAILED] senha errada\r\n')

    def c_AUTHENTICATE(self, tag, args):
        t = args.split()
        if not t or t[0].upper() != 'XOAUTH2':
            self.env(f'{tag} NO feito\r\n')
            return
        if len(t) > 1:
            dado = t[1]
        else:
            self.env(b'+ \r\n')
            dado = self.l.linha().decode()
        try:
            s = base64.b64decode(dado).decode()
        except ValueError:
            s = ''
        if _token_ok(self.srv.token, self.srv.usuario, s):
            self.auth = True
            self.srv.logins += 1
            self.env(f'{tag} OK entrou\r\n')
        else:
            self.env(f'{tag} NO [AUTHENTICATIONFAILED]\r\n')

    def c_LIST(self, tag, args):
        with self.srv.trava:
            for n, cx in self.srv.caixas.items():
                fl = ('\\Noselect' if cx.noselect else '\\HasNoChildren') + (' ' + cx.especial if cx.especial else '')
                from motor import utf7_codificar
                self.env(f'* LIST ({fl}) "/" "{utf7_codificar(n)}"\r\n')
        self.env(f'{tag} OK feito\r\n')

    def c_CREATE(self, tag, args):
        from motor import utf7_decodificar
        n = utf7_decodificar(self._arg(_tokens(args)[0]))
        with self.srv.trava:
            self.srv.caixas.setdefault(n, Caixa(n))
        self.env(f'{tag} OK feito\r\n')

    def c_DELETE(self, tag, args):
        n = self._nome(_tokens(args)[0])
        with self.srv.trava:
            cx = self.srv.caixas.get(n)
            if n.upper() == 'INBOX' or cx is None:
                self.env(f'{tag} NO não dá para apagar\r\n')
                return
            filhos = [k for k in self.srv.caixas if k.startswith(n + '/')]
            if filhos:
                # RFC 3501: com subpastas, a caixa vira \Noselect (não some)
                cx.noselect, cx.msgs = True, []
            else:
                del self.srv.caixas[n]
            if self.caixa is cx:
                self.caixa = None
            self.srv.apagadas.append(n)
            self.srv.versao += 1
        self.env(f'{tag} OK feito\r\n')

    def c_STATUS(self, tag, args):
        t = _tokens(args)
        n = self._nome(t[0])
        with self.srv.trava:
            cx = self.srv.caixas.get(n)
            if cx is None or cx.noselect:
                self.env(f'{tag} NO não existe\r\n')
                return
            q = len(cx.msgs)
            nv = sum(1 for m in cx.msgs if '\\Seen' not in m['flags'])
        self.env(f'* STATUS {t[0]} (MESSAGES {q} UNSEEN {nv} UIDNEXT {cx.uidnext} UIDVALIDITY {cx.uidvalidity})\r\n'
                 f'{tag} OK feito\r\n')

    def c_RENAME(self, tag, args):
        t = _tokens(args)
        velho, novo = self._nome(t[0]), self._nome(t[1])
        with self.srv.trava:
            if velho not in self.srv.caixas or novo in self.srv.caixas or velho.upper() == 'INBOX':
                self.env(f'{tag} NO não dá para renomear\r\n')
                return
            for k in [k for k in list(self.srv.caixas) if k == velho or k.startswith(velho + '/')]:
                cx = self.srv.caixas.pop(k)
                cx.nome = novo + k[len(velho):]
                self.srv.caixas[cx.nome] = cx
            self.srv.versao += 1
        self.env(f'{tag} OK feito\r\n')

    def c_SUBSCRIBE(self, tag, args):
        self.env(f'{tag} OK feito\r\n')

    def _nome(self, v):
        from motor import utf7_decodificar
        return utf7_decodificar(self._arg(v))

    def c_SELECT(self, tag, args, so_leitura=False):
        n = self._nome(_tokens(args)[0])
        with self.srv.trava:
            cx = self.srv.caixas.get(n)
            if not cx:
                self.env(f'{tag} NO não existe\r\n')
                return
            self.caixa, self.so_leitura = cx, so_leitura
            self.env(f'* {len(cx.msgs)} EXISTS\r\n* 0 RECENT\r\n* FLAGS (\\Seen \\Answered \\Flagged \\Deleted '
                     f'\\Draft)\r\n* OK [UIDVALIDITY {cx.uidvalidity}]\r\n* OK [UIDNEXT {cx.uidnext}]\r\n'
                     f'{tag} OK [{"READ-ONLY" if so_leitura else "READ-WRITE"}]\r\n')

    def c_EXAMINE(self, tag, args):
        self.c_SELECT(tag, args, True)

    def c_CLOSE(self, tag, args):
        self.caixa = None
        self.env(f'{tag} OK feito\r\n')

    def _uids(self, spec):
        with self.srv.trava:
            maximo = max([m['uid'] for m in self.caixa.msgs] or [0])
            alvo = _conj(spec, maximo) if maximo else set()
            return [m for m in self.caixa.msgs if m['uid'] in alvo]

    def c_UID_SEARCH(self, tag, args):
        with self.srv.trava:
            us = [str(m['uid']) for m in self.caixa.msgs if '\\Deleted' not in m['flags'] or True]
        self.env(f'* SEARCH {" ".join(us)}\r\n{tag} OK feito\r\n')

    def _campos(self, dados, nomes):
        cab = dados.split(b'\r\n\r\n', 1)[0].split(b'\r\n')
        r, incluir = [], False
        for l in cab:
            if l[:1] in (b' ', b'\t'):
                if incluir:
                    r.append(l)
                continue
            n = l.split(b':', 1)[0].strip().upper().decode('latin-1')
            incluir = n in nomes
            if incluir:
                r.append(l)
        return b'\r\n'.join(r) + b'\r\n\r\n'

    def _secao(self, dados, sec):
        if sec == '':
            return dados
        if sec == 'HEADER':
            return dados.split(b'\r\n\r\n', 1)[0] + b'\r\n\r\n'
        if sec == 'TEXT':
            return dados.split(b'\r\n\r\n', 1)[1] if b'\r\n\r\n' in dados else b''
        m = re.match(r'HEADER\.FIELDS \((.*)\)', sec, re.I)
        if m:
            return self._campos(dados, set(m.group(1).upper().split()))
        msg = email.message_from_bytes(dados, policy=email.policy.compat32)
        for s, p in mime.secoes(msg):
            if s == sec:
                pl = p.get_payload()
                return pl.encode('latin-1', 'replace') if isinstance(pl, str) else bytes(pl)
        return b''

    def c_UID_FETCH(self, tag, args):
        spec, _, itens = args.partition(' ')
        itens = itens.strip()
        if itens.startswith('('):
            itens = itens[1:-1]
        pedidos = _tokens(itens)
        with self.srv.trava:
            seqs = {id(m): i + 1 for i, m in enumerate(self.caixa.msgs)}
            for m in self._uids(spec):
                partes = [f'UID {m["uid"]}']
                literais = []
                for p in pedidos:
                    P = p.upper()
                    if P == 'FLAGS':
                        partes.append(f'FLAGS ({" ".join(sorted(m["flags"]))})')
                    elif P == 'RFC822.SIZE':
                        partes.append(f'RFC822.SIZE {len(m["dados"])}')
                    elif P == 'INTERNALDATE':
                        partes.append('INTERNALDATE "01-Jan-2026 10:00:00 +0000"')
                    elif P.startswith('BODY'):
                        mm = re.match(r'BODY(\.PEEK)?\[(.*?)\](?:<(\d+)\.(\d+)>)?', p, re.I)
                        sec = mm.group(2)
                        dado = self._secao(m['dados'], sec)
                        nome = f'BODY[{sec}]'
                        if mm.group(3) is not None:          # pedaço: BODY[]<início.tamanho>
                            ini, n = int(mm.group(3)), int(mm.group(4))
                            dado = dado[ini:ini + n]
                            nome += f'<{ini}>'
                        if not mm.group(1) and not self.so_leitura:
                            m['flags'].add('\\Seen')
                        self.srv.pedidos_body.append(p.upper())
                        literais.append((nome, dado))
                cab = f'* {seqs[id(m)]} FETCH (' + ' '.join(partes)
                if literais:
                    for nome, dado in literais:
                        cab += f' {nome} {{{len(dado)}}}\r\n'
                        self.env(cab.encode() + dado)
                        cab = ''
                    self.env(b')\r\n')
                else:
                    self.env(cab + ')\r\n')
        self.env(f'{tag} OK feito\r\n')

    def c_UID_STORE(self, tag, args):
        t = _tokens(args)
        spec, modo, fl = t[0], t[1].upper(), t[2].strip('()').split()
        with self.srv.trava:
            seqs = {id(m): i + 1 for i, m in enumerate(self.caixa.msgs)}
            for m in self._uids(spec):
                if modo.startswith('+'):
                    m['flags'] |= set(fl)
                elif modo.startswith('-'):
                    m['flags'] -= set(fl)
                else:
                    m['flags'] = set(fl)
                if 'SILENT' not in modo:
                    self.env(f'* {seqs[id(m)]} FETCH (UID {m["uid"]} FLAGS ({" ".join(sorted(m["flags"]))}))\r\n')
            self.srv.versao += 1
            self.srv.mudanca.notify_all()
        self.env(f'{tag} OK feito\r\n')

    def _copiar(self, spec, destino):
        dest = self.srv.caixas.get(self._nome(destino))
        if dest is None:
            return None, None
        de, para = [], []
        for m in self._uids(spec):
            de.append(m['uid'])
            para.append(dest.pôr(m['dados'], m['flags'] - {'\\Deleted', '\\Recent'}))
        return dest, (de, para)

    def c_UID_COPY(self, tag, args):
        spec, destino = _tokens(args)[:2]
        with self.srv.trava:
            dest, r = self._copiar(spec, destino)
            self.srv.versao += 1
            self.srv.mudanca.notify_all()
        if not dest:
            self.env(f'{tag} NO [TRYCREATE]\r\n')
            return
        self.env(f'{tag} OK [COPYUID {dest.uidvalidity} {",".join(map(str, r[0]))} {",".join(map(str, r[1]))}]\r\n')

    def c_UID_MOVE(self, tag, args):
        if not self.srv.tem_move:
            self.env(f'{tag} BAD feito\r\n')
            return
        spec, destino = _tokens(args)[:2]
        with self.srv.trava:
            dest, r = self._copiar(spec, destino)
            if dest:
                for i in sorted([i for i, m in enumerate(self.caixa.msgs) if m['uid'] in r[0]], reverse=True):
                    del self.caixa.msgs[i]
                    self.env(f'* {i + 1} EXPUNGE\r\n')
            self.srv.versao += 1
            self.srv.mudanca.notify_all()
        if not dest:
            self.env(f'{tag} NO [TRYCREATE]\r\n')
            return
        self.env(f'{tag} OK feito\r\n')

    def _expunge(self, so=None):
        with self.srv.trava:
            for i in sorted([i for i, m in enumerate(self.caixa.msgs) if '\\Deleted' in m['flags']
                             and (so is None or m['uid'] in so)], reverse=True):
                del self.caixa.msgs[i]
                self.env(f'* {i + 1} EXPUNGE\r\n')
            self.srv.versao += 1
            self.srv.mudanca.notify_all()

    def c_EXPUNGE(self, tag, args):
        self._expunge()
        self.env(f'{tag} OK feito\r\n')

    def c_UID_EXPUNGE(self, tag, args):
        with self.srv.trava:
            maximo = max([m['uid'] for m in self.caixa.msgs] or [0])
        self._expunge(_conj(args.strip(), maximo) if maximo else set())
        self.env(f'{tag} OK feito\r\n')

    def c_APPEND(self, tag, args):
        t = _tokens(args)
        nome = self._nome(t[0])
        flags = t[1].strip('()').split() if len(t) > 2 and t[1].startswith('(') else []
        dados = self._arg_bytes(t[-1])
        with self.srv.trava:
            cx = self.srv.caixas.get(nome)
            if not cx:
                self.env(f'{tag} NO [TRYCREATE]\r\n')
                return
            u = cx.pôr(dados, flags)
            self.srv.versao += 1
            self.srv.mudanca.notify_all()
        self.env(f'{tag} OK [APPENDUID {cx.uidvalidity} {u}] gravou\r\n')

    def c_IDLE(self, tag, args):
        if not self.srv.tem_idle:
            self.env(f'{tag} BAD feito\r\n')
            return
        self.srv.idles += 1
        with self.srv.trava:
            n0 = len(self.caixa.msgs) if self.caixa else 0
            v0 = self.srv.versao
        self.env(b'+ idling\r\n')
        while True:
            if self.l.pronto(0.05):
                l = self.l.linha()
                if l.strip().upper() == b'DONE':
                    break
            with self.srv.trava:
                if self.srv.versao != v0 and self.caixa:
                    n = len(self.caixa.msgs)
                    if n != n0:
                        self.env(f'* {n} EXISTS\r\n')
                    n0, v0 = n, self.srv.versao
        self.env(f'{tag} OK IDLE terminado\r\n')


# ---------------------------------------------------------------- SMTP

def _token_ok(token, usuario, s):
    """token: um texto fixo ou uma função token → bool (OAuthFalso.aceita)."""
    m = re.fullmatch(r'user=([^\x01]*)\x01auth=Bearer ([^\x01]*)\x01\x01', s)
    if not token or not m or m.group(1) != usuario:
        return False
    return token(m.group(2)) if callable(token) else m.group(2) == token


class SmtpFalso:
    def __init__(self, usuario='ana@exemplo.test', senha='s3nh@-teste', tls=None, cert=None, token=None):
        self.usuario, self.senha, self.tls, self.cert = usuario, senha, tls, cert
        self.token = token
        self.logins = 0
        self.recebidas = []
        self.log = []

    def iniciar(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(8)
        self.porta = self.sock.getsockname()[1]
        threading.Thread(target=self._aceitar, daemon=True).start()
        return self

    def parar(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _ctx(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*self.cert)
        return ctx

    def _aceitar(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._atender, args=(c,), daemon=True).start()

    def _atender(self, c):
        try:
            if self.tls == 'ssl':
                c = self._ctx().wrap_socket(c, server_side=True)
            self._rodar(c)
        except (EOFError, OSError, ssl.SSLError):
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass

    def _rodar(self, c):
        l = _Linhas(c)
        tls = self.tls == 'ssl'
        auth, de, para = False, None, []
        c.sendall(b'220 falso ESMTP\r\n')
        while True:
            linha = l.linha().decode('utf-8', 'replace')
            cmd = linha[:4].upper()
            self.log.append(cmd)
            if cmd in ('EHLO', 'HELO'):
                ext = ['250-falso', '250-8BITMIME', '250-SMTPUTF8']
                if self.tls == 'starttls' and not tls:
                    ext.append('250-STARTTLS')
                ext.append('250 AUTH PLAIN LOGIN XOAUTH2')
                c.sendall(('\r\n'.join(ext) + '\r\n').encode())
            elif linha.upper().startswith('STARTTLS'):
                c.sendall(b'220 vai\r\n')
                c = self._ctx().wrap_socket(c, server_side=True)
                l = _Linhas(c)
                tls = True
            elif linha.upper().startswith('AUTH PLAIN'):
                p = linha.split(' ', 2)
                if len(p) < 3:
                    c.sendall(b'334 \r\n')
                    dado = l.linha().decode()
                else:
                    dado = p[2]
                _, u, s = base64.b64decode(dado).decode('utf-8').split('\x00')
                ok = u == self.usuario and s == self.senha
                auth = auth or ok
                c.sendall(b'235 ok\r\n' if ok else b'535 senha errada\r\n')
            elif linha.upper().startswith('AUTH XOAUTH2'):
                p = linha.split(' ', 2)
                if len(p) < 3:
                    c.sendall(b'334 \r\n')
                    dado = l.linha().decode()
                else:
                    dado = p[2]
                try:
                    s = base64.b64decode(dado).decode('utf-8')
                except ValueError:
                    s = ''
                ok = _token_ok(self.token, self.usuario, s)
                if ok:
                    auth = True
                    self.logins += 1
                    c.sendall(b'235 ok\r\n')
                else:          # como o Gmail: desafio com o erro em JSON, o cliente responde vazio, e 535
                    c.sendall(b'334 ' + base64.b64encode(b'{"status":"401"}') + b'\r\n')
                    l.linha()
                    c.sendall(b'535 token recusado\r\n')
            elif linha.upper().startswith('AUTH LOGIN'):
                c.sendall(b'334 VXNlcm5hbWU6\r\n')
                u = base64.b64decode(l.linha()).decode()
                c.sendall(b'334 UGFzc3dvcmQ6\r\n')
                s = base64.b64decode(l.linha()).decode()
                ok = u == self.usuario and s == self.senha
                auth = auth or ok
                c.sendall(b'235 ok\r\n' if ok else b'535 senha errada\r\n')
            elif linha.upper().startswith('MAIL FROM:'):
                if not auth:
                    c.sendall(b'530 entre primeiro\r\n')
                    continue
                de = re.search(r'<([^>]*)>', linha).group(1)
                para = []
                c.sendall(b'250 ok\r\n')
            elif linha.upper().startswith('RCPT TO:'):
                para.append(re.search(r'<([^>]*)>', linha).group(1))
                c.sendall(b'250 ok\r\n')
            elif cmd == 'DATA':
                c.sendall(b'354 mande\r\n')
                corpo = []
                while True:
                    x = l.linha()
                    if x == b'.':
                        break
                    corpo.append(x[1:] if x.startswith(b'..') else x)
                self.recebidas.append(dict(de=de, para=para, dados=b'\r\n'.join(corpo) + b'\r\n'))
                c.sendall(b'250 aceita\r\n')
            elif cmd == 'RSET':
                de, para = None, []
                c.sendall(b'250 ok\r\n')
            elif cmd == 'NOOP':
                c.sendall(b'250 ok\r\n')
            elif cmd == 'QUIT':
                c.sendall(b'221 tchau\r\n')
                return
            else:
                c.sendall(b'502 nao\r\n')


# ---------------------------------------------------------------- OAuth2 falso (autorização + token)

def _b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')


class OAuthFalso:
    """Provedor OAuth2 falso em 127.0.0.1: GET /authorize aprova na hora (ou nega, com negar=True) e redireciona
    para o redirect_uri com code e state; POST /token troca o code (confere PKCE S256, redirect_uri, client_id e
    client_secret, se houver) e renova (refresh_token, com rotação se rotacionar=True). Tokens de acesso valem
    `validade` segundos; aceita(token) diz se um token de acesso está valendo (para o IMAP/SMTP falsos)."""

    def __init__(self, client_id='cliente-teste', email='ana@exemplo.test', nome='Ana Lima', client_secret=None,
                 validade=3600, rotacionar=True):
        self.client_id, self.client_secret, self.email, self.nome = client_id, client_secret, email, nome
        self.validade, self.rotacionar = validade, rotacionar
        self.negar = False
        self.escopos = None          # texto: o campo "scope" da resposta (None: não manda)
        self.codigos = {}          # code → dict(desafio, redirect, client_id)
        self.acessos = {}          # token de acesso → validade (time.time())
        self.refreshs = set()
        self.n = 0
        self.log = []              # (endpoint, grant ou '', resultado)
        self.trava = threading.Lock()

    def iniciar(self):
        dono = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, codigo, d):
                b = json.dumps(d).encode()
                self.send_response(codigo)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                u = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                if u.path != '/authorize':
                    self.send_error(404)
                    return
                destino = dono.autorizar(q)
                if destino is None:
                    self.send_error(400)
                    return
                self.send_response(302)
                self.send_header('Location', destino)
                self.send_header('Content-Length', '0')
                self.end_headers()

            def do_POST(self):
                n = int(self.headers.get('Content-Length') or 0)
                q = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))
                if urllib.parse.urlsplit(self.path).path != '/token':
                    self.send_error(404)
                    return
                self._json(*dono.trocar(q))
        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.srv.daemon_threads = True
        self.porta = self.srv.server_address[1]
        self.base = f'http://127.0.0.1:{self.porta}'
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def parar(self):
        self.srv.shutdown()
        self.srv.server_close()

    # ---------- endpoints
    def autorizar(self, q):
        self.ultimo_pedido = q
        if q.get('client_id') != self.client_id or q.get('response_type') != 'code' or \
                q.get('code_challenge_method') != 'S256' or not q.get('code_challenge') or \
                not q.get('redirect_uri', '').startswith('http://localhost:'):
            return None
        r = q['redirect_uri']
        if self.negar:
            return r + '?' + urllib.parse.urlencode(dict(error='access_denied', state=q.get('state', '')))
        with self.trava:
            self.n += 1
            code = f'code-{self.n}-{_b64url(os.urandom(6))}'
            self.codigos[code] = dict(desafio=q['code_challenge'], redirect=r, client_id=q['client_id'])
        return r + '?' + urllib.parse.urlencode(dict(code=code, state=q.get('state', '')))

    def _emitir(self, com_refresh):
        self.n += 1
        acesso = f'at-{self.n}-{_b64url(os.urandom(8))}'
        self.acessos[acesso] = time.time() + self.validade
        d = dict(access_token=acesso, token_type='Bearer', expires_in=self.validade)
        if com_refresh:
            rt = f'rt-{self.n}-{_b64url(os.urandom(8))}'
            self.refreshs.add(rt)
            d['refresh_token'] = rt
        return d

    def trocar(self, q):
        with self.trava:
            if q.get('client_id') != self.client_id or q.get('client_secret') != self.client_secret:
                self.log.append(('token', q.get('grant_type', ''), 'invalid_client'))
                return 401, dict(error='invalid_client')
            g = q.get('grant_type')
            if g == 'authorization_code':
                c = self.codigos.pop(q.get('code', ''), None)       # o code vale uma vez só
                verif = q.get('code_verifier', '')
                if not c or c['redirect'] != q.get('redirect_uri') or \
                        _b64url(hashlib.sha256(verif.encode()).digest()) != c['desafio']:
                    self.log.append(('token', g, 'invalid_grant'))
                    return 400, dict(error='invalid_grant')
                d = self._emitir(True)
                if self.escopos is not None:
                    d['scope'] = self.escopos
                cab = _b64url(json.dumps(dict(alg='none')).encode())
                corpo = _b64url(json.dumps(dict(email=self.email, name=self.nome, sub='123')).encode())
                d['id_token'] = f'{cab}.{corpo}.'
                self.log.append(('token', g, 'ok'))
                return 200, d
            if g == 'refresh_token':
                rt = q.get('refresh_token', '')
                if rt not in self.refreshs:
                    self.log.append(('token', g, 'invalid_grant'))
                    return 400, dict(error='invalid_grant')
                if self.rotacionar:
                    self.refreshs.discard(rt)
                d = self._emitir(self.rotacionar)
                self.log.append(('token', g, 'ok'))
                return 200, d
            return 400, dict(error='unsupported_grant_type')

    # ---------- controle (testes)
    def aceita(self, token):
        with self.trava:
            v = self.acessos.get(token)
            return bool(v and v > time.time())

    def expirar_acessos(self):
        """O servidor deixa de aceitar os tokens de acesso emitidos (o cliente ainda os acha válidos)."""
        with self.trava:
            self.acessos.clear()

    def revogar(self):
        with self.trava:
            self.acessos.clear()
            self.refreshs.clear()
