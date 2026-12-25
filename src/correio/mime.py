"""MIME do Correio, sem Qt: ler mensagens (cabeçalhos com encoded-words, texto, HTML, anexos e as seções IMAP de
cada parte), prévia de duas linhas, a chave da conversa, a categoria (Principal, Transações, Atualizações,
Promoções), e montar mensagens novas (respostas, encaminhar, anexos, texto simples ou formatado) e links mailto:.

Só a biblioteca padrão (pacote email).
"""
import base64
import email
import email.errors
import email.policy
import hashlib
import html as H
import mimetypes
import os
import quopri
import re
import time
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, format_datetime, getaddresses, make_msgid, parseaddr, parsedate_to_datetime
from urllib.parse import parse_qs, unquote

POLITICA = email.policy.default.clone(raise_on_defect=False)
PREFIXOS = re.compile(r'^\s*((re|res|fw|fwd|enc|tr|aw|wg|sv|rv)\s*(\[\d+\])?\s*:\s*)+', re.I)


# ---------------------------------------------------------------- cabeçalhos

def decodificar(valor):
    """'=?UTF-8?Q?Promo=C3=A7=C3=A3o?=' → 'Promoção' (tolera charsets errados e cabeçalhos quebrados)."""
    if valor is None:
        return ''
    if isinstance(valor, bytes):
        valor = valor.decode('utf-8', 'replace')
    valor = str(valor)
    try:
        return str(make_header(decode_header(valor))).replace('\r', '').replace('\n', ' ').strip()
    except (UnicodeError, LookupError, ValueError, email.errors.HeaderParseError):
        partes = []
        for t, cs in decode_header(valor):
            if isinstance(t, bytes):
                try:
                    t = t.decode(cs or 'utf-8', 'replace')
                except LookupError:
                    t = t.decode('latin-1', 'replace')
            partes.append(t)
        return ''.join(partes).strip()


def enderecos(valor):
    """Lista de (nome, email) de um cabeçalho To/Cc/From."""
    if not valor:
        return []
    r = []
    for nome, end in getaddresses([decodificar(valor) if '=?' in str(valor) else str(valor)]):
        nome = decodificar(nome)
        if end and '@' in end:
            r.append((nome.strip('"\' '), end.strip().lower()))
    return r


def endereco(valor):
    l = enderecos(valor)
    if l:
        return l[0]
    n, e = parseaddr(decodificar(valor))
    return (n, e.lower())


def formatar_enderecos(lista):
    return ', '.join(formataddr((n, e)) if n else e for n, e in lista)


def assunto_normal(s):
    """Assunto sem 'Re:', 'Fwd:', 'Enc:'... (para agrupar conversas)."""
    return PREFIXOS.sub('', s or '').strip().lower()


def data_epoch(valor, padrao=None):
    try:
        return parsedate_to_datetime(valor).timestamp()
    except (TypeError, ValueError, IndexError):
        return padrao if padrao is not None else time.time()


def ids_referencia(valor):
    return re.findall(r'<[^<>\s]+>', valor or '')


def chave_conversa(msgid, in_reply_to, references, assunto):
    """A conversa: o primeiro Message-ID de References (a raiz), senão o In-Reply-To, senão a própria mensagem.
    Respostas sem cabeçalhos de referência ('Re: ...' sem References) caem no assunto normalizado."""
    refs = ids_referencia(references)
    if refs:
        raiz = refs[0]
    elif ids_referencia(in_reply_to):
        raiz = ids_referencia(in_reply_to)[0]
    elif PREFIXOS.match(assunto or '') and assunto_normal(assunto):
        raiz = 'assunto:' + assunto_normal(assunto)
    else:
        raiz = (msgid or '').strip() or 'assunto:' + assunto_normal(assunto)
    return hashlib.sha1(raiz.lower().encode('utf-8', 'replace')).hexdigest()[:16]


TRANSACOES = re.compile(r'(pedido|compra|recibo|fatura|boleto|pagamento|nota fiscal|nf-e|entrega|envio|rastreio|'
                        r'reserva|ingresso|order|receipt|invoice|payment|shipping|delivery|booking|extrato|pix)', re.I)
ATUALIZACOES = re.compile(r'(senha|c[oó]digo de verifica|verification code|login|seguran[cç]a|security|conta|'
                          r'account|alerta|alert|aviso|notifica|lembrete|reminder|atualiza|update|confirm)', re.I)
PROMOCOES = re.compile(r'(promo|oferta|desconto|liquida|cupom|% off|black friday|sale|deal|newsletter|frete gr[aá]tis|'
                       r'aproveite|exclusiv|imperd[ií]vel|últimos dias|ultimos dias)', re.I)


def categoria(cab):
    """Categorias do Mail (Principal, Transações, Atualizações, Promoções), por regras simples e locais."""
    assunto = cab.get('assunto') or ''
    de = (cab.get('de_email') or '').lower()
    robo = bool(re.match(r'^(no-?reply|nao-?responda|naoresponda|news|newsletter|marketing|promo|ofertas|info|'
                         r'noticias|mailer|bounce|notifica)', de.split('@')[0]))
    if TRANSACOES.search(assunto) and (robo or cab.get('lista') or 'pedido' in assunto.lower()):
        return 'transacoes'
    if cab.get('lista') or robo:
        if PROMOCOES.search(assunto):
            return 'promocoes'
        if ATUALIZACOES.search(assunto) or TRANSACOES.search(assunto):
            return 'atualizacoes' if not TRANSACOES.search(assunto) else 'transacoes'
        return 'promocoes' if cab.get('lista') else 'atualizacoes'
    return 'principal'


def cabecalhos(bruto):
    """Cabeçalhos principais (bytes de BODY[HEADER.FIELDS ...] ou da mensagem inteira) já decodificados."""
    m = email.message_from_bytes(bruto if isinstance(bruto, bytes) else bruto.encode(), policy=email.policy.compat32)
    assunto = decodificar(m.get('Subject', ''))
    de = endereco(m.get('From', ''))
    msgid = (m.get('Message-ID') or '').strip()
    irt, refs = m.get('In-Reply-To', '') or '', m.get('References', '') or ''
    ct = (m.get('Content-Type') or 'text/plain').lower()
    d = dict(assunto=assunto, de_nome=de[0], de_email=de[1], para=enderecos(m.get('To', '')),
             cc=enderecos(m.get('Cc', '')), data=data_epoch(m.get('Date')), msgid=msgid,
             responder_para=enderecos(m.get('Reply-To', '')),
             fio=chave_conversa(msgid, irt, refs, assunto), referencias=' '.join(refs.split()),
             in_reply_to=irt.strip(),
             talvez_anexo=ct.startswith('multipart/mixed') or ct.startswith('application/'),
             lista=bool(m.get('List-Unsubscribe') or m.get('List-Id')),
             descadastrar=(m.get('List-Unsubscribe') or '').strip())
    d['categoria'] = categoria(d)
    return d


# ---------------------------------------------------------------- corpo

def _texto_da_parte(parte):
    try:
        return parte.get_content()
    except (LookupError, UnicodeError, KeyError, AssertionError):
        dados = parte.get_payload(decode=True) or b''
        return dados.decode('utf-8', 'replace')


def secoes(msg):
    """[(seção IMAP, parte)] de todas as partes folha, na numeração do IMAP (1, 1.1, 2...)."""
    r = []

    def andar(p, pref):
        if p.is_multipart():
            for i, sub in enumerate(p.get_payload(), 1):
                andar(sub, f'{pref}.{i}' if pref else str(i))
        else:
            r.append((pref or '1', p))
    andar(msg, '')
    return r


def html_para_texto(html):
    """Texto corrido de um HTML (prévia e busca)."""
    t = re.sub(r'(?is)<(script|style|head|title)[^>]*>.*?</\1>', ' ', html or '')
    t = re.sub(r'(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>|</li>', '\n', t)
    t = re.sub(r'<[^>]+>', ' ', t)
    t = H.unescape(t).replace('\xa0', ' ').replace('\u200c', '').replace('\u034f', '')
    t = re.sub(r'[ \t\r\f\v]+', ' ', t)
    return re.sub(r'\n\s*\n+', '\n\n', t).strip()


def previa(texto, n=220):
    """As primeiras linhas úteis (sem citações '>' e sem 'Em ... escreveu:'), numa linha só."""
    texto = re.sub('[\u200b\u200c\u200d\u2007\u00ad\ufeff\u034f\u2060]', '', texto or '')   # enchimento invisível
    linhas = []
    for l in (texto or '').splitlines():
        l = l.strip()
        if not l or l.startswith('>'):
            continue
        if re.match(r'^(em|on|le|am)\b.*(escreveu|wrote|a écrit|schrieb)\s*:?$', l, re.I):
            break
        if l in ('--', '-- ') or l.startswith('Início da mensagem encaminhada'):
            break
        linhas.append(l)
        if sum(len(x) for x in linhas) > n:
            break
    return re.sub(r'\s+', ' ', ' '.join(linhas))[:n]


def ler(bruto):
    """Mensagem inteira (bytes) → dict com cabeçalhos, texto, html, anexos [{nome, tipo, tamanho, secao, cid,
    inline, cte}], a prévia e o texto para a busca."""
    m = email.message_from_bytes(bruto, policy=POLITICA)
    cab = cabecalhos(bruto)
    texto, html, anexos = None, None, []
    for sec, p in secoes(m):
        tipo = p.get_content_type()
        disp = (p.get_content_disposition() or '').lower()
        nome = p.get_filename()
        nome = decodificar(nome) if nome else None
        cid = (p.get('Content-ID') or '').strip().strip('<>')
        if tipo == 'text/plain' and disp != 'attachment' and not nome and texto is None:
            texto = _texto_da_parte(p)
        elif tipo == 'text/html' and disp != 'attachment' and not nome and html is None:
            html = _texto_da_parte(p)
        else:
            dados = p.get_payload(decode=True) or b''
            if not nome:
                ext = mimetypes.guess_extension(tipo) or '.bin'
                nome = ('imagem' if tipo.startswith('image/') else 'anexo') + ext
            anexos.append(dict(nome=nome_seguro(nome), tipo=tipo, tamanho=len(dados), secao=sec, cid=cid,
                               inline=bool(cid) and disp != 'attachment' and tipo.startswith('image/'),
                               cte=(p.get('Content-Transfer-Encoding') or '7bit').lower()))
    # text/plain vazio (só espaços) com HTML ao lado: a prévia e a busca vêm do HTML, como no Mail
    texto_busca = html_para_texto(html) if (html and not (texto or '').strip()) else (texto or '')
    cab.update(texto=texto, html=html, anexos=anexos, previa=previa(texto_busca), texto_busca=texto_busca,
               talvez_anexo=any(not a['inline'] for a in anexos))
    return cab


def parte_bruta(bruto, secao):
    """Os bytes decodificados de uma seção (do bruto inteiro)."""
    m = email.message_from_bytes(bruto, policy=POLITICA)
    for sec, p in secoes(m):
        if sec == secao:
            return p.get_payload(decode=True) or b''
    return None


def decodificar_secao(dados, cte):
    """BODY[sec] vem codificado como na mensagem (base64, quoted-printable)."""
    cte = (cte or '').lower()
    if cte == 'base64':
        limpo = re.sub(rb'[^A-Za-z0-9+/]', b'', dados)
        return base64.b64decode(limpo + b'=' * (-len(limpo) % 4))
    if cte == 'quoted-printable':
        return quopri.decodestring(dados)
    return dados


def nome_seguro(nome):
    """Nome de arquivo de anexo sem caminho nem caracteres de controle."""
    nome = os.path.basename((nome or '').replace('\\', '/')).strip().lstrip('.')
    nome = re.sub(r'[\x00-\x1f/]', '_', nome)
    return nome[:180] or 'anexo'


# ---------------------------------------------------------------- composição

def _lista(v):
    if isinstance(v, str):
        return enderecos(v)
    return list(v or [])


def montar(de, para, assunto, texto, html=None, cc=(), cco=(), anexos=(), responder_a=None, em_resposta=None,
           referencias=None, dominio=None, data=None):
    """EmailMessage pronto para enviar. de/para/cc/cco: listas de (nome, email) ou 'a@b, c@d'.
    anexos: caminhos ou (nome, tipo, bytes). html: versão formatada (multipart/alternative)."""
    m = EmailMessage(policy=email.policy.SMTP)
    de = _lista(de)
    m['From'] = formatar_enderecos(de)
    if _lista(para):
        m['To'] = formatar_enderecos(_lista(para))
    if _lista(cc):
        m['Cc'] = formatar_enderecos(_lista(cc))
    if _lista(cco):
        m['Bcc'] = formatar_enderecos(_lista(cco))
    m['Subject'] = assunto or ''
    m['Date'] = format_datetime(data) if data else email.utils.formatdate(localtime=True)
    m['Message-ID'] = make_msgid(domain=dominio or (de[0][1].split('@')[-1] if de else 'localhost'))
    if em_resposta:
        m['In-Reply-To'] = em_resposta
    if referencias:
        m['References'] = referencias
    if responder_a:
        m['Reply-To'] = formatar_enderecos(_lista(responder_a))
    m['MIME-Version'] = '1.0'
    m.set_content(texto or '', cte='quoted-printable' if _precisa_qp(texto) else '7bit')
    if html:
        m.add_alternative(html, subtype='html', cte='quoted-printable')
    for a in anexos or ():
        if isinstance(a, (tuple, list)):
            nome, tipo, dados = a
        else:
            nome = os.path.basename(a)
            tipo = mimetypes.guess_type(a)[0] or 'application/octet-stream'
            with open(a, 'rb') as f:
                dados = f.read()
        mai, _, sub = (tipo or 'application/octet-stream').partition('/')
        m.add_attachment(dados, maintype=mai, subtype=sub or 'octet-stream', filename=nome)
    return m


def _precisa_qp(texto):
    return any(ord(c) > 127 for c in texto or '') or any(len(l) > 900 for l in (texto or '').splitlines())


def destinatarios(m):
    """Todos os endereços de envio (To, Cc, Bcc)."""
    r = []
    for k in ('To', 'Cc', 'Bcc'):
        for _, e in enderecos(m.get(k, '')):
            if e not in r:
                r.append(e)
    return r


def sem_cco(m):
    """Bytes da mensagem sem o Bcc (o que vai para o servidor SMTP no DATA e para Enviadas)."""
    c = email.message_from_bytes(m.as_bytes(), policy=email.policy.SMTP)
    del c['Bcc']
    return c.as_bytes()


MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']


def data_extenso(ts):
    t = time.localtime(ts)
    return f'{t.tm_mday} de {MESES[t.tm_mon - 1]}. de {t.tm_year}, às {t.tm_hour:02d}:{t.tm_min:02d}'


def citar(texto):
    return '\n'.join('> ' + l if l else '>' for l in (texto or '').splitlines())


def resposta(msg, minhas, todos=False):
    """Campos de uma resposta: (para, cc, assunto, corpo citado, in-reply-to, references).
    msg: dict de ler(); minhas: os meus endereços (não respondo a mim mesmo)."""
    minhas = {e.lower() for e in minhas}
    alvo = msg.get('responder_para') or [(msg.get('de_nome', ''), msg.get('de_email', ''))]
    para = [x for x in alvo if x[1] not in minhas] or alvo
    cc = []
    if todos:
        for x in list(msg.get('para', [])) + list(msg.get('cc', [])):
            if x[1] not in minhas and x[1] not in [p[1] for p in para] + [c[1] for c in cc]:
                cc.append(tuple(x))
    assunto = msg.get('assunto') or ''
    if not re.match(r'^\s*(re|res)\s*:', assunto, re.I):
        assunto = 'Re: ' + assunto
    texto = msg.get('texto') or html_para_texto(msg.get('html') or '')
    quem = msg.get('de_nome') or msg.get('de_email')
    corpo = f"\n\nEm {data_extenso(msg.get('data') or time.time())}, {quem} escreveu:\n\n" + citar(texto)
    refs = ' '.join(x for x in (msg.get('referencias'), msg.get('msgid')) if x).strip()
    return para, cc, assunto, corpo, msg.get('msgid') or None, refs or None


def encaminhar(msg):
    assunto = msg.get('assunto') or ''
    if not re.match(r'^\s*(fwd|enc|fw)\s*:', assunto, re.I):
        assunto = 'Fwd: ' + assunto
    texto = msg.get('texto') or html_para_texto(msg.get('html') or '')
    para = ', '.join(formataddr(tuple(x)) if x[0] else x[1] for x in msg.get('para', []))
    de = formataddr((msg['de_nome'], msg['de_email'])) if msg.get('de_nome') else msg.get('de_email', '')
    corpo = ('\n\nInício da mensagem encaminhada:\n\n'
             f"De: {de}\nAssunto: {msg.get('assunto') or ''}\nData: {data_extenso(msg.get('data') or 0)}\n"
             f"Para: {para}\n\n{texto}")
    return assunto, corpo


def mailto(url):
    """'mailto:a@b?subject=Oi&cc=c@d&body=...' → dict(para, cc, cco, assunto, corpo)."""
    url = (url or '').strip()
    if url.lower().startswith('mailto:'):
        url = url[7:]
    alvo, _, consulta = url.partition('?')
    q = {k.lower(): v for k, v in parse_qs(consulta, keep_blank_values=True).items()}
    para = [unquote(x) for x in alvo.split(',') if x.strip()] + [x for v in q.get('to', []) for x in v.split(',')]

    def um(k):
        return ('\n' if k == 'body' else ', ').join(q.get(k, [])).strip()
    return dict(para=', '.join(p.strip() for p in para if p.strip()), cc=um('cc'), cco=um('bcc'),
                assunto=um('subject'), corpo=um('body'))
