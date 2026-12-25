"""Cache local do Correio (sem Qt): SQLite em WAL em ~/.local/share/pomar/correio/correio.db.

- pastas: as caixas de cada conta (com o uso especial: inbox, drafts, sent, trash, junk, archive).
- msgs: os cabeçalhos (assunto, remetente, destinatários, data, marcadores, tamanho, anexo, prévia, conversa,
  categoria) e o que é só local: "Lembrar-me" (lembrar) e o "Enviar Depois" (tabela agendadas).
- corpos: texto e HTML baixados sob demanda (e o bruto comprimido das mensagens pequenas, para anexos sem rede).
- busca: índice FTS5 (assunto, de, para, texto), sem acentos.
- enderecos: o histórico de endereços para completar Para/Cc/Cco.

Cada linha de execução abre a sua conexão (Banco(caminho)); o SQLite cuida da concorrência.
"""
import json
import os
import re
import sqlite3
import time
import unicodedata
import zlib

ESQUEMA = """
CREATE TABLE IF NOT EXISTS pastas(conta TEXT, nome TEXT, delim TEXT, especial TEXT, uidvalidity INTEGER,
    max_uid INTEGER DEFAULT 0, nao_lidas INTEGER DEFAULT 0, total INTEGER DEFAULT 0, PRIMARY KEY(conta, nome));
CREATE TABLE IF NOT EXISTS msgs(id INTEGER PRIMARY KEY, conta TEXT, pasta TEXT, uid INTEGER, msgid TEXT, fio TEXT,
    assunto TEXT, de_nome TEXT, de_email TEXT, para TEXT, cc TEXT, data REAL, flags TEXT DEFAULT '',
    tamanho INTEGER DEFAULT 0, anexo INTEGER DEFAULT 0, previa TEXT DEFAULT '', categoria TEXT DEFAULT 'principal',
    lista INTEGER DEFAULT 0, tem_corpo INTEGER DEFAULT 0, referencias TEXT DEFAULT '', in_reply_to TEXT DEFAULT '',
    responder_para TEXT DEFAULT '[]', descadastrar TEXT DEFAULT '', lembrar REAL, UNIQUE(conta, pasta, uid));
CREATE INDEX IF NOT EXISTS msgs_pasta ON msgs(conta, pasta, data);
CREATE INDEX IF NOT EXISTS msgs_fio ON msgs(conta, fio);
CREATE INDEX IF NOT EXISTS msgs_msgid ON msgs(msgid);
CREATE TABLE IF NOT EXISTS corpos(id INTEGER PRIMARY KEY, texto TEXT, html TEXT, anexos TEXT, bruto BLOB);
CREATE VIRTUAL TABLE IF NOT EXISTS busca USING fts5(assunto, de, para, texto, tokenize='unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS enderecos(email TEXT PRIMARY KEY, nome TEXT, usos INTEGER DEFAULT 0, ultimo REAL);
CREATE TABLE IF NOT EXISTS agendadas(id INTEGER PRIMARY KEY, conta TEXT, quando REAL, bruto BLOB, assunto TEXT,
    para TEXT);
CREATE TABLE IF NOT EXISTS lembretes(msgid TEXT PRIMARY KEY, quando REAL);
"""
LIMITE_BRUTO = 1024 * 1024        # mensagens até 1 MB guardam o bruto (anexos abrem sem rede)


def dir_dados():
    d = os.environ.get('POMAR_CORREIO_DADOS')
    if not d:
        base = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
        d = os.path.join(base, 'pomar', 'correio')
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def flags_set(s):
    return set((s or '').split())


class Banco:
    def __init__(self, caminho=None):
        self.caminho = caminho or os.path.join(dir_dados(), 'correio.db')
        os.makedirs(os.path.dirname(self.caminho), exist_ok=True)
        self.db = sqlite3.connect(self.caminho, timeout=15, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=NORMAL')
        self.db.executescript(ESQUEMA)
        self.db.commit()
        try:
            os.chmod(self.caminho, 0o600)
        except OSError:
            pass

    def fechar(self):
        self.db.close()

    # ---------- pastas
    def gravar_pasta(self, conta, nome, delim='/', especial=''):
        self.db.execute('INSERT INTO pastas(conta, nome, delim, especial) VALUES(?,?,?,?) '
                        'ON CONFLICT(conta, nome) DO UPDATE SET delim=excluded.delim, especial=excluded.especial',
                        (conta, nome, delim, especial or ''))
        self.db.commit()

    def pastas(self, conta=None):
        q = 'SELECT * FROM pastas' + (' WHERE conta=?' if conta else '') + ' ORDER BY conta, nome'
        return [dict(r) for r in self.db.execute(q, (conta,) if conta else ())]

    def pasta(self, conta, nome):
        r = self.db.execute('SELECT * FROM pastas WHERE conta=? AND nome=?', (conta, nome)).fetchone()
        return dict(r) if r else None

    def pasta_especial(self, conta, especial):
        r = self.db.execute('SELECT nome FROM pastas WHERE conta=? AND especial=?', (conta, especial)).fetchone()
        return r[0] if r else None

    def apagar_pasta(self, conta, nome):
        ids = [r[0] for r in self.db.execute('SELECT id FROM msgs WHERE conta=? AND pasta=?', (conta, nome))]
        self._apagar_ids(ids)
        self.db.execute('DELETE FROM pastas WHERE conta=? AND nome=?', (conta, nome))
        self.db.commit()

    def validade(self, conta, nome, uidvalidity):
        """Troca de UIDVALIDITY: o cache da pasta não vale mais."""
        p = self.pasta(conta, nome)
        if p and p['uidvalidity'] and p['uidvalidity'] != uidvalidity:
            ids = [r[0] for r in self.db.execute('SELECT id FROM msgs WHERE conta=? AND pasta=?', (conta, nome))]
            self._apagar_ids(ids)
            self.db.execute('UPDATE pastas SET max_uid=0 WHERE conta=? AND nome=?', (conta, nome))
        self.db.execute('UPDATE pastas SET uidvalidity=? WHERE conta=? AND nome=?', (uidvalidity, conta, nome))
        self.db.commit()

    def contar(self, conta, nome):
        n, nl = self.db.execute("SELECT count(*), sum(CASE WHEN instr(flags, '\\Seen') THEN 0 ELSE 1 END) FROM msgs "
                                'WHERE conta=? AND pasta=?', (conta, nome)).fetchone()
        self.db.execute('UPDATE pastas SET total=?, nao_lidas=? WHERE conta=? AND nome=?', (n, nl or 0, conta, nome))
        self.db.commit()
        return n, nl or 0

    def max_uid(self, conta, nome):
        r = self.db.execute('SELECT max(uid) FROM msgs WHERE conta=? AND pasta=?', (conta, nome)).fetchone()
        return r[0] or 0

    def uids(self, conta, nome):
        return {r[0]: r[1] for r in self.db.execute('SELECT uid, flags FROM msgs WHERE conta=? AND pasta=?',
                                                    (conta, nome))}

    # ---------- mensagens
    def gravar_cabecalho(self, conta, pasta, uid, cab, flags='', tamanho=0):
        para = json.dumps(cab.get('para', []), ensure_ascii=False)
        cc = json.dumps(cab.get('cc', []), ensure_ascii=False)
        rp = json.dumps(cab.get('responder_para', []), ensure_ascii=False)
        cur = self.db.execute(
            'INSERT INTO msgs(conta, pasta, uid, msgid, fio, assunto, de_nome, de_email, para, cc, data, flags, '
            'tamanho, anexo, previa, categoria, lista, referencias, in_reply_to, responder_para, descadastrar) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(conta, pasta, uid) DO UPDATE SET '
            'flags=excluded.flags RETURNING id',
            (conta, pasta, uid, cab.get('msgid', ''), cab.get('fio', ''), cab.get('assunto', ''),
             cab.get('de_nome', ''), cab.get('de_email', ''), para, cc, cab.get('data') or time.time(), flags,
             tamanho, 1 if cab.get('talvez_anexo') else 0, cab.get('previa', ''), cab.get('categoria', 'principal'),
             1 if cab.get('lista') else 0, cab.get('referencias', ''), cab.get('in_reply_to', ''), rp,
             cab.get('descadastrar', '')))
        ident = cur.fetchone()[0]
        self.db.execute('DELETE FROM busca WHERE rowid=?', (ident,))
        self.db.execute('INSERT INTO busca(rowid, assunto, de, para, texto) VALUES(?,?,?,?,?)',
                        (ident, cab.get('assunto', ''), f"{cab.get('de_nome', '')} {cab.get('de_email', '')}",
                         ' '.join(f'{n} {e}' for n, e in cab.get('para', []) + cab.get('cc', [])),
                         cab.get('previa', '')))
        for n, e in [(cab.get('de_nome', ''), cab.get('de_email', ''))]:
            self._endereco(e, n, 0)
        return ident

    def gravar_corpo(self, ident, lido, bruto=None):
        """lido: dict de mime.ler()."""
        guardar = zlib.compress(bruto) if bruto and len(bruto) <= LIMITE_BRUTO else None
        self.db.execute('INSERT OR REPLACE INTO corpos(id, texto, html, anexos, bruto) VALUES(?,?,?,?,?)',
                        (ident, lido.get('texto'), lido.get('html'), json.dumps(lido.get('anexos', []),
                                                                                ensure_ascii=False), guardar))
        anexo = 1 if any(not a.get('inline') for a in lido.get('anexos', [])) else 0
        self.db.execute('UPDATE msgs SET tem_corpo=1, previa=?, anexo=? WHERE id=?', (lido.get('previa', ''), anexo,
                                                                                      ident))
        r = self.db.execute('SELECT assunto, de_nome, de_email, para, cc FROM msgs WHERE id=?', (ident,)).fetchone()
        if r:
            self.db.execute('DELETE FROM busca WHERE rowid=?', (ident,))
            dest = ' '.join(f'{n} {e}' for n, e in json.loads(r['para'] or '[]') + json.loads(r['cc'] or '[]'))
            self.db.execute('INSERT INTO busca(rowid, assunto, de, para, texto) VALUES(?,?,?,?,?)',
                            (ident, r['assunto'], f"{r['de_nome']} {r['de_email']}", dest,
                             (lido.get('texto_busca') or '')[:200000]))
        self.db.commit()

    def gravar_previa(self, ident, previa):
        """Só a prévia (de um pedaço da mensagem; o corpo inteiro vem ao abrir)."""
        self.db.execute('UPDATE msgs SET previa=? WHERE id=?', (previa or '', ident))

    def corpo(self, ident):
        r = self.db.execute('SELECT * FROM corpos WHERE id=?', (ident,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d['anexos'] = json.loads(d['anexos'] or '[]')
        d['bruto'] = zlib.decompress(d['bruto']) if d['bruto'] else None
        return d

    def commit(self):
        self.db.commit()

    def msg(self, ident):
        r = self.db.execute('SELECT * FROM msgs WHERE id=?', (ident,)).fetchone()
        return self._linha(r) if r else None

    def msg_uid(self, conta, pasta, uid):
        r = self.db.execute('SELECT * FROM msgs WHERE conta=? AND pasta=? AND uid=?', (conta, pasta, uid)).fetchone()
        return self._linha(r) if r else None

    def _linha(self, r):
        d = dict(r)
        for k in ('para', 'cc', 'responder_para'):
            d[k] = [tuple(x) for x in json.loads(d.get(k) or '[]')]
        lb = self.db.execute('SELECT quando FROM lembretes WHERE msgid=?', (d['msgid'],)).fetchone() \
            if d.get('msgid') else None
        d['lembrar'] = lb[0] if lb else None
        return d

    def mudar_flags(self, ident, flags):
        self.db.execute('UPDATE msgs SET flags=? WHERE id=?', (' '.join(sorted(flags)), ident))
        self.db.commit()

    def flags_uid(self, conta, pasta, uid, flags):
        self.db.execute('UPDATE msgs SET flags=? WHERE conta=? AND pasta=? AND uid=?',
                        (' '.join(sorted(flags_set(flags))), conta, pasta, uid))

    def _apagar_ids(self, ids):
        for i in ids:
            self.db.execute('DELETE FROM msgs WHERE id=?', (i,))
            self.db.execute('DELETE FROM corpos WHERE id=?', (i,))
            self.db.execute('DELETE FROM busca WHERE rowid=?', (i,))

    def apagar_uids(self, conta, pasta, uids):
        ids = []
        for u in uids:
            r = self.db.execute('SELECT id FROM msgs WHERE conta=? AND pasta=? AND uid=?', (conta, pasta, u)).fetchone()
            if r:
                ids.append(r[0])
        self._apagar_ids(ids)
        self.db.commit()
        return ids

    def apagar_msg(self, ident):
        self._apagar_ids([ident])
        self.db.commit()

    # ---------- listas
    def listar(self, onde, args=(), limite=2000):
        q = f'SELECT * FROM msgs WHERE {onde} ORDER BY data DESC LIMIT {int(limite)}'
        return [self._linha(r) for r in self.db.execute(q, args)]

    def caixa(self, conta, pasta, limite=2000):
        return self.listar('conta=? AND pasta=?', (conta, pasta), limite)

    def caixas_especiais(self, especial, contas=None, limite=2000):
        """Todas as caixas com o uso especial (a Caixa de Entrada unificada, Enviadas, Rascunhos...)."""
        q = 'EXISTS(SELECT 1 FROM pastas p WHERE p.conta=msgs.conta AND p.nome=msgs.pasta AND p.especial=?)'
        args = [especial]
        if contas is not None:
            q += f" AND conta IN ({','.join('?' * len(contas))})"
            args += list(contas)
        return self.listar(q, args, limite)

    def sinalizadas(self, limite=2000):
        return self.listar("instr(flags, '\\Flagged') AND NOT EXISTS(SELECT 1 FROM pastas p WHERE "
                           "p.conta=msgs.conta AND p.nome=msgs.pasta AND p.especial IN ('trash','junk'))", (), limite)

    def vips(self, emails, limite=2000):
        if not emails:
            return []
        return self.listar(f"lower(de_email) IN ({','.join('?' * len(emails))}) AND EXISTS(SELECT 1 FROM pastas p "
                           "WHERE p.conta=msgs.conta AND p.nome=msgs.pasta AND p.especial='inbox')",
                           [e.lower() for e in emails], limite)

    def com_lembrete(self):
        return self.listar('msgid IN (SELECT msgid FROM lembretes)', ())

    def conversa(self, conta, fio):
        return [self._linha(r) for r in self.db.execute(
            "SELECT * FROM msgs WHERE conta=? AND fio=? AND NOT EXISTS(SELECT 1 FROM pastas p WHERE p.conta=msgs.conta "
            "AND p.nome=msgs.pasta AND p.especial IN ('trash','junk','drafts')) ORDER BY data", (conta, fio))]

    def nao_lidas(self, especial='inbox'):
        r = self.db.execute("SELECT count(*) FROM msgs WHERE NOT instr(flags, '\\Seen') AND EXISTS(SELECT 1 FROM "
                            'pastas p WHERE p.conta=msgs.conta AND p.nome=msgs.pasta AND p.especial=?)',
                            (especial,)).fetchone()
        return r[0]

    # ---------- busca
    @staticmethod
    def consulta_fts(texto):
        """'de:ana assunto:"nota fiscal" boleto' → consulta FTS5 (com prefixo, sem acento)."""
        partes = []
        for campo, entre, solto in re.findall(r'(?:(de|para|assunto|from|to|subject):)?(?:"([^"]*)"|(\S+))',
                                              texto or ''):
            termo = (entre or solto).strip()
            if not termo:
                continue
            campo = {'from': 'de', 'to': 'para', 'subject': 'assunto'}.get(campo, campo)
            palavras = [w for w in re.split(r'[\s"*:()^+\-]+', termo) if w]
            if not palavras:
                continue
            frase = ' '.join('"' + w.replace('"', '""') + '"*' for w in palavras)
            partes.append(f'{campo} : ({frase})' if campo else f'({frase})')
        return ' AND '.join(partes)

    def buscar(self, texto, conta=None, pasta=None, limite=500):
        q = self.consulta_fts(texto)
        if not q:
            return []
        onde, args = 'id IN (SELECT rowid FROM busca WHERE busca MATCH ?)', [q]
        if conta:
            onde += ' AND conta=?'
            args.append(conta)
        if pasta:
            onde += ' AND pasta=?'
            args.append(pasta)
        try:
            return self.listar(onde, args, limite)
        except sqlite3.OperationalError:
            return []

    def sugestoes(self, texto, n=4):
        """Sugestões da busca: pessoas (De:) e assuntos (Assunto:) que começam/contêm o texto."""
        t = (texto or '').strip()
        if len(t) < 1:
            return {'pessoas': [], 'assuntos': []}
        like = f'%{t}%'
        pessoas = [(r[0], r[1]) for r in self.db.execute(
            'SELECT nome, email FROM enderecos WHERE email LIKE ? OR nome LIKE ? ORDER BY usos DESC, ultimo DESC '
            'LIMIT ?', (like, like, n))]
        assuntos = [r[0] for r in self.db.execute(
            'SELECT assunto FROM msgs WHERE assunto LIKE ? GROUP BY lower(assunto) ORDER BY max(data) DESC LIMIT ?',
            (like, n))]
        return {'pessoas': pessoas, 'assuntos': assuntos}

    # ---------- endereços
    def _endereco(self, email_, nome, peso=1):
        if not email_ or '@' not in email_:
            return
        self.db.execute('INSERT INTO enderecos(email, nome, usos, ultimo) VALUES(?,?,?,?) ON CONFLICT(email) DO '
                        "UPDATE SET nome=CASE WHEN excluded.nome!='' THEN excluded.nome ELSE nome END, "
                        'usos=usos+excluded.usos, ultimo=max(ultimo, excluded.ultimo)',
                        (email_.lower(), nome or '', peso, time.time()))

    def usar_enderecos(self, lista):
        """Endereços para quem eu escrevi pesam mais no completar."""
        for n, e in lista:
            self._endereco(e, n, 3)
        self.db.commit()

    def completar(self, texto, n=8):
        """Endereços para o Para/Cc: os do histórico (quem você mais escreve primeiro) e os do app Contatos."""
        t = (texto or '').strip()
        like = f'%{t}%'
        res = [(r[0], r[1]) for r in self.db.execute(
            'SELECT nome, email FROM enderecos WHERE email LIKE ? OR nome LIKE ? ORDER BY usos DESC, ultimo DESC '
            'LIMIT ?', (like, like, n))]
        vistos = {e.lower() for _, e in res}
        if t:
            chave = _sem_acento(t)
            for nome, email in contatos():
                if len(res) >= n:
                    break
                if email.lower() not in vistos and (chave in _sem_acento(nome) or chave in email.lower()):
                    res.append((nome, email))
                    vistos.add(email.lower())
            # o nome do Contatos vale mais que o aprendido do cabeçalho
            nomes = {e.lower(): nm for nm, e in contatos() if nm}
            res = [(nomes.get(e.lower()) or nm, e) for nm, e in res]
        return res[:n]

    # ---------- Lembrar-me e Enviar Depois
    def lembrar(self, msgid, quando):
        if quando:
            self.db.execute('INSERT OR REPLACE INTO lembretes(msgid, quando) VALUES(?,?)', (msgid, quando))
        else:
            self.db.execute('DELETE FROM lembretes WHERE msgid=?', (msgid,))
        self.db.commit()

    def lembretes_vencidos(self, agora=None):
        return [r[0] for r in self.db.execute('SELECT msgid FROM lembretes WHERE quando<=?', (agora or time.time(),))]

    def agendar(self, conta, quando, bruto, assunto, para):
        cur = self.db.execute('INSERT INTO agendadas(conta, quando, bruto, assunto, para) VALUES(?,?,?,?,?)',
                              (conta, quando, bruto, assunto, para))
        self.db.commit()
        return cur.lastrowid

    def agendadas(self, vencidas=False, agora=None):
        q = 'SELECT * FROM agendadas' + (' WHERE quando<=?' if vencidas else '') + ' ORDER BY quando'
        return [dict(r) for r in self.db.execute(q, (agora or time.time(),) if vencidas else ())]

    def desagendar(self, ident):
        self.db.execute('DELETE FROM agendadas WHERE id=?', (ident,))
        self.db.commit()

    def apagar_conta(self, conta):
        ids = [r[0] for r in self.db.execute('SELECT id FROM msgs WHERE conta=?', (conta,))]
        self._apagar_ids(ids)
        self.db.execute('DELETE FROM pastas WHERE conta=?', (conta,))
        self.db.execute('DELETE FROM agendadas WHERE conta=?', (conta,))
        self.db.commit()

    # ---------- Caixas Inteligentes
    CAMPOS = {'de': "(de_nome || ' ' || de_email)", 'para': '(para || cc)', 'assunto': 'assunto',
              'previa': 'previa'}

    def inteligente(self, regras, todas=True, limite=2000):
        """regras: [{campo: de|para|assunto|previa|nao_lida|sinalizada|anexo|dias|conta, op: contem|nao_contem|e,
        valor}]. todas: True = todas as condições; False = qualquer uma. Lixo e Spam ficam de fora."""
        partes, args = [], []
        for r in regras or []:
            c, op, v = r.get('campo'), r.get('op', 'contem'), r.get('valor', '')
            if c in self.CAMPOS:
                expr = f"{self.CAMPOS[c]} LIKE ?"
                partes.append(f'NOT {expr}' if op == 'nao_contem' else expr)
                args.append(f'%{v}%')
            elif c == 'nao_lida':
                partes.append("NOT instr(flags, '\\Seen')")
            elif c == 'sinalizada':
                partes.append("instr(flags, '\\Flagged')")
            elif c == 'anexo':
                partes.append('anexo=1')
            elif c == 'dias':
                partes.append('data>=?')
                args.append(time.time() - float(v or 7) * 86400)
            elif c == 'conta':
                partes.append('conta=?')
                args.append(v)
            elif c == 'categoria':
                partes.append('categoria=?')
                args.append(v)
        if not partes:
            return []
        onde = '(' + (' AND ' if todas else ' OR ').join(partes) + ')'
        onde += (" AND NOT EXISTS(SELECT 1 FROM pastas p WHERE p.conta=msgs.conta AND p.nome=msgs.pasta AND "
                 "p.especial IN ('trash','junk'))")
        return self.listar(onde, args, limite)


# ---------------------------------------------------------------- app Contatos (vCards)

def _sem_acento(t):
    return ''.join(c for c in unicodedata.normalize('NFD', t or '') if unicodedata.category(c) != 'Mn').lower()


def dir_contatos():
    """Um vCard por contato, do app Contatos do Pomar (só leitura)."""
    d = os.environ.get('POMAR_CONTATOS_DADOS')
    if d:
        return d
    return os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'pomar', 'contatos')


def _valor_vcard(v, params):
    if 'ENCODING=QUOTED-PRINTABLE' in params.upper():
        import quopri
        cs = re.search(r'CHARSET=([\w-]+)', params, re.I)
        try:
            v = quopri.decodestring(v.encode('latin-1', 'replace')).decode(cs.group(1) if cs else 'utf-8', 'replace')
        except LookupError:
            pass
    return re.sub(r'\\(.)', lambda m: '\n' if m.group(1) in 'nN' else m.group(1), v).strip()


def ler_vcards(texto):
    """[(nome, email)] de um texto com um ou mais vCards (2.1, 3.0, 4.0)."""
    linhas = []
    for ln in re.split(r'\r\n|\n|\r', texto):
        if ln[:1] in (' ', '\t') and linhas:
            linhas[-1] += ln[1:]
        elif linhas and linhas[-1].endswith('=') and 'QUOTED-PRINTABLE' in linhas[-1].upper():
            linhas[-1] = linhas[-1][:-1] + ln
        else:
            linhas.append(ln)
    saida, nome, n, emails = [], '', '', []
    for ln in linhas:
        if ':' not in ln:
            continue
        cab, v = ln.split(':', 1)
        prop, _, params = cab.partition(';')
        prop = prop.rsplit('.', 1)[-1].upper()          # item1.EMAIL
        if prop == 'BEGIN':
            nome, n, emails = '', '', []
        elif prop == 'FN':
            nome = _valor_vcard(v, params)
        elif prop == 'N':
            partes = [_valor_vcard(x, params) for x in v.split(';')]
            n = ' '.join(x for x in (partes[1:2] + partes[:1]) if x)
        elif prop == 'EMAIL':
            e = _valor_vcard(v, params)
            if e.lower().startswith('mailto:'):
                e = e[7:]
            if '@' in e:
                emails.append(e)
        elif prop == 'END':
            saida += [(nome or n, e) for e in emails]
    return saida


_CONTATOS = {'chave': None, 'lista': []}


def contatos():
    """Os contatos com e-mail, relidos só quando a pasta muda."""
    d = dir_contatos()
    try:
        arqs = sorted((e for e in os.scandir(d) if e.is_file() and e.name.lower().endswith(('.vcf', '.vcard'))),
                      key=lambda e: e.name)
        chave = (d, tuple((e.name, e.stat().st_mtime_ns, e.stat().st_size) for e in arqs))
    except OSError:
        return []
    if chave != _CONTATOS['chave']:
        lista = []
        for e in arqs:
            try:
                with open(e.path, encoding='utf-8', errors='replace') as f:
                    lista += ler_vcards(f.read())
            except OSError:
                continue
        _CONTATOS.update(chave=chave, lista=lista)
    return _CONTATOS['lista']
