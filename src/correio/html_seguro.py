"""HTML de mensagens, seguro para mostrar (sem Qt).

Como a Proteção de Privacidade do Mail: nada de JavaScript, formulários, iframes, objetos, meta refresh nem
pedidos externos. Imagens e folhas de estilo remotas ficam bloqueadas até o "Carregar Conteúdo Remoto";
liberadas, viram endereços 'remoto:N' que o app baixa ele mesmo (nunca o motor de HTML).
Imagens embutidas (cid:) viram 'cid:...' resolvidas pelos anexos; data: viram 'dados:N'.

limpar(html, remoto=False) → (html_limpo, n_bloqueados, urls_remotas)
"""
import html as H
import re
from html.parser import HTMLParser

PERMITIDAS = {
    'a', 'abbr', 'address', 'b', 'big', 'blockquote', 'body', 'br', 'center', 'cite', 'code', 'dd', 'del', 'div',
    'dl', 'dt', 'em', 'font', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'i', 'img', 'ins', 'kbd', 'li', 'ol', 'p',
    'pre', 'q', 's', 'small', 'span', 'strike', 'strong', 'sub', 'sup', 'table', 'tbody', 'td', 'tfoot', 'th',
    'thead', 'tr', 'tt', 'u', 'ul', 'caption', 'col', 'colgroup', 'html', 'head', 'style', 'section', 'article',
    'header', 'footer', 'main', 'nav', 'figure', 'figcaption', 'mark', 'label'}
# Some com todo o conteúdo
PROIBIDAS = {'script', 'iframe', 'frame', 'frameset', 'object', 'embed', 'applet', 'form', 'input', 'button',
             'select', 'textarea', 'link', 'meta', 'base', 'svg', 'math', 'audio', 'video', 'source', 'track',
             'noscript', 'template', 'title', 'canvas', 'portal', 'xml'}
VAZIAS = {'br', 'hr', 'img', 'col'}
ATRIBUTOS = {'href', 'src', 'alt', 'title', 'width', 'height', 'align', 'valign', 'bgcolor', 'color', 'face',
             'size', 'border', 'cellpadding', 'cellspacing', 'colspan', 'rowspan', 'style', 'dir', 'lang', 'start',
             'type', 'nowrap', 'class'}
REMOTO = re.compile(r'^\s*(https?:)?//', re.I)
URL_CSS = re.compile(r'url\s*\(\s*([\'"]?)(.*?)\1\s*\)', re.I | re.S)
IMPORT_CSS = re.compile(r'@import[^;]*;?', re.I)
PERIGO_CSS = re.compile(r'expression\s*\(|behavio(u)?r\s*:|-moz-binding|javascript:', re.I)


def _esc(v):
    return H.escape(v, quote=True)


class _Limpador(HTMLParser):
    def __init__(self, remoto):
        super().__init__(convert_charrefs=True)
        self.remoto = remoto
        self.saida = []
        self.pular = 0                 # dentro de uma tag proibida
        self.no_estilo = False
        self.bloqueados = 0
        self.urls = []
        self.dados = []                # imagens data: (tipo, base64)

    def _remota(self, url):
        if not self.remoto:
            self.bloqueados += 1
            return None
        if url.startswith('//'):
            url = 'https:' + url
        if url not in self.urls:
            self.urls.append(url)
        return f'remoto:{self.urls.index(url)}'

    def _css(self, css):
        css = IMPORT_CSS.sub(lambda m: (self._contar(), '')[1], css)
        css = PERIGO_CSS.sub('', css)

        def troca(m):
            u = m.group(2).strip()
            if REMOTO.match(u):
                novo = self._remota(u)
                return f'url({novo})' if novo else 'none'
            if u.lower().startswith('cid:'):
                return f'url({u})'
            return 'none'
        return URL_CSS.sub(troca, css)

    def _contar(self):
        self.bloqueados += 1

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.pular or tag in PROIBIDAS:
            if tag not in VAZIAS and tag not in ('meta', 'link', 'base', 'input', 'source', 'track'):
                self.pular += 1
            if tag in ('link',) and any(k == 'href' and REMOTO.match(v or '') for k, v in attrs):
                self.bloqueados += 1
            return
        if tag not in PERMITIDAS:
            return
        if tag == 'style':
            self.no_estilo = True
        partes = [tag]
        for k, v in attrs:
            k = (k or '').lower()
            v = v or ''
            if k not in ATRIBUTOS or k.startswith('on'):
                continue
            if k == 'href':
                if not re.match(r'^\s*(https?:|mailto:|#)', v, re.I):
                    continue
            elif k == 'src':
                if tag != 'img':
                    continue
                if REMOTO.match(v):
                    novo = self._remota(v.strip())
                    v = novo or 'bloqueado:'
                elif v.lower().startswith('cid:'):
                    v = 'cid:' + v[4:].strip().strip('<>')
                elif v.lower().startswith('data:image/'):
                    self.dados.append(v)
                    v = f'dados:{len(self.dados) - 1}'
                else:
                    continue
            elif k == 'style':
                v = self._css(v)
            elif k == 'class':
                k = 'class'
            partes.append(f'{k}="{_esc(v)}"')
        if tag == 'a':
            partes.append('target="_blank"')
        self.saida.append('<' + ' '.join(partes) + '>')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.pular:
            if tag in PROIBIDAS:
                self.pular -= 1
            return
        if tag in PERMITIDAS and tag not in VAZIAS:
            if tag == 'style':
                self.no_estilo = False
            self.saida.append(f'</{tag}>')

    def handle_data(self, data):
        if self.pular:
            return
        if self.no_estilo:
            self.saida.append(self._css(data).replace('<', ''))
        else:
            self.saida.append(_esc(data).replace('&#x27;', "'").replace('&quot;', '"'))

    def handle_comment(self, data):
        pass


def limpar(html, remoto=False):
    """(html limpo, quantos pedidos remotos foram bloqueados, urls remotas liberadas, imagens data:)."""
    p = _Limpador(remoto)
    try:
        p.feed(html or '')
        p.close()
    except Exception:              # HTML muito quebrado: vira texto
        return '<pre>' + _esc(re.sub(r'<[^>]+>', ' ', html or '')) + '</pre>', 0, [], []
    return ''.join(p.saida), p.bloqueados, p.urls, p.dados


def tem_remoto(html):
    return limpar(html, False)[1] > 0


def texto_para_html(texto):
    """Texto simples → HTML: links clicáveis e citações '>' com a barra lateral azul do Mail."""
    linhas = []
    nivel_ant = 0
    for l in (texto or '').splitlines():
        n = len(re.match(r'^(>\s?)*', l).group(0).replace(' ', ''))
        conteudo = re.sub(r'^(>\s?)*', '', l) if n else l
        while nivel_ant < n:
            linhas.append('<blockquote type="cite" style="margin:0 0 0 4px; padding-left:10px; '
                          'border-left:2px solid #0a84ff; color:#3478c8;">')
            nivel_ant += 1
        while nivel_ant > n:
            linhas.append('</blockquote>')
            nivel_ant -= 1
        e = _esc(conteudo)
        e = re.sub(r'(https?://[^\s<>&]+(?:&amp;[^\s<>&]+)*)', r'<a href="\1">\1</a>', e)
        linhas.append((e or '&nbsp;') + '<br>')
    linhas += ['</blockquote>'] * nivel_ant
    return '<div style="white-space:pre-wrap">' + ''.join(linhas) + '</div>'
