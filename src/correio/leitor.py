"""Visualizador de mensagens do Correio: a conversa em cartões (a mais nova aberta, as anteriores recolhidas, como
no Mail), cabeçalho com o avatar, aviso de conteúdo remoto ("Carregar Conteúdo Remoto"), aviso de lista de e-mails
("Cancelar Assinatura"), corpo em QTextBrowser (sem JavaScript e sem rede: só o app baixa, e só se liberado),
texto citado escondido com "Mostrar Mais" e os anexos em cartões (Olhada Rápida, Abrir, Salvar Anexo…)."""
import hashlib
import html as H
import os
import re
import threading
import time
import urllib.request
from datetime import datetime

from PyQt5.QtCore import QByteArray, QObject, QRectF, QSize, QUrl, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
                             QScrollArea, QSizePolicy, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

import html_seguro
import mime
from visual import AZUL, avatar, cores, css, fonte, glifo, simbolo, tema_escuro

MAX_REMOTO = 5 * 1024 * 1024
DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']


def data_lista(ts, agora=None):
    """Como na lista do Mail: 14:05, Ontem, terça-feira, 12/10/26."""
    agora = datetime.fromtimestamp(agora or time.time())
    d = datetime.fromtimestamp(ts or 0)
    dias = (agora.date() - d.date()).days
    if dias == 0:
        return d.strftime('%H:%M')
    if dias == 1:
        return 'Ontem'
    if 1 < dias < 7:
        return DIAS[d.weekday()]
    return d.strftime('%d/%m/%y')


def data_cabecalho(ts):
    d = datetime.fromtimestamp(ts or 0)
    hoje = datetime.now().date()
    if d.date() == hoje:
        return f'Hoje às {d:%H:%M}'
    if (hoje - d.date()).days == 1:
        return f'Ontem às {d:%H:%M}'
    return f'{d.day} de {MESES[d.month - 1]} de {d.year} às {d:%H:%M}'


def tamanho_legivel(n):
    n = float(n or 0)
    for u in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1000 or u == 'GB':
            return f'{n:.0f} {u}' if u == 'bytes' else f'{n:.1f} {u}'.replace('.', ',')
        n /= 1000


def separar_citacao(texto):
    """(texto novo, texto citado) — a citação começa em 'Em ... escreveu:' ou no primeiro bloco de '>'."""
    linhas = (texto or '').splitlines()
    for i, l in enumerate(linhas):
        s = l.strip()
        if re.match(r'^(em|on|le|am)\b.*(escreveu|wrote|a écrit|schrieb)\s*:?$', s, re.I) or \
                s.startswith('Início da mensagem encaminhada') or s.startswith('-----Original Message'):
            if i > 0 and any(x.strip() for x in linhas[:i]):
                return '\n'.join(linhas[:i]).rstrip(), '\n'.join(linhas[i:])
        if s.startswith('>') and i > 0 and any(x.strip() for x in linhas[:i]) and \
                all(x.strip().startswith('>') or not x.strip() for x in linhas[i:]):
            return '\n'.join(linhas[:i]).rstrip(), '\n'.join(linhas[i:])
    return texto, ''


def separar_citacao_html(html):
    """Corta no primeiro gmail_quote / blockquote type=cite / divRplyFwdMsg."""
    m = re.search(r'<(div|blockquote)[^>]*(gmail_quote|type="cite"|divRplyFwdMsg|moz-cite-prefix)', html or '', re.I)
    if m and m.start() > 40 and re.sub(r'<[^>]+>', '', html[:m.start()]).strip():
        return html[:m.start()], html[m.start():]
    return html, ''


class Fundo(QWidget):
    """Conteúdo do leitor (e de outras áreas roláveis): pinta o próprio fundo, opaco, em cada pintura.

    No Plasma com o Kvantum e a composição do KWin, o estilo desliga o preenchimento do fundo dos conteúdos de
    áreas roláveis (autoFillBackground e o fundo da folha de estilo não valem). Sem fundo, o Qt desenhava a mensagem
    nova por cima dos pixels da anterior: cabeçalhos, faixas e corpos sobrepostos. Aqui o fundo não depende do
    estilo: WA_OpaquePaintEvent + fillRect com a cor do papel do tema."""

    def __init__(self, cor=None):
        super().__init__()
        self.setObjectName('leitor')
        self._cor = cor
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(e.rect(), self._cor or cores()['papel'])
        p.end()


def trocar_conteudo(area, w):
    """QScrollArea.setWidget apaga o conteúdo antigo na hora. Se a troca nasce de um evento de um widget de dentro
    (Enter num campo, clique num botão ou cartão), o Qt continua tratando o evento num objeto já apagado e o app cai
    (SIGSEGV). O antigo sai da tela agora e é apagado depois, pelo laço de eventos."""
    # fundo pintado pelo próprio widget (QWidget#leitor no estilo): sem ele, com alguns estilos (Kvantum), sobra na
    # tela o desenho do conteúdo anterior por baixo do novo (textos sobrepostos)
    w.setAttribute(Qt.WA_StyledBackground, True)
    w.setAutoFillBackground(True)
    velho = area.takeWidget()
    area.setWidget(w)
    if velho is not None:
        velho.hide()
        velho.setParent(area)        # takeWidget o deu ao Python; de volta ao Qt, para o deleteLater valer
        velho.deleteLater()


def dir_cache_anexos(chave):
    base = os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache')
    d = os.path.join(base, 'pomar', 'correio', 'anexos', hashlib.sha1(str(chave).encode()).hexdigest()[:12])
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


class Remoto(QObject):
    """Baixa o conteúdo remoto liberado (só imagens, até 5 MB cada), numa linha de execução."""
    chegou = pyqtSignal(str)
    cache = {}

    def baixar(self, urls):
        falta = [u for u in urls if u not in self.cache and u.lower().startswith(('http://', 'https://'))]
        if not falta:
            return False

        def rodar():
            for u in falta[:60]:
                try:
                    req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'image/*'})
                    with urllib.request.urlopen(req, timeout=10) as r:
                        dados = r.read(MAX_REMOTO + 1)
                    self.cache[u] = dados if len(dados) <= MAX_REMOTO else b''
                except Exception:
                    self.cache[u] = b''
            self.chegou.emit('ok')
        threading.Thread(target=rodar, daemon=True).start()
        return True


REMOTO = []


def remoto():
    if not REMOTO:
        REMOTO.append(Remoto())
    return REMOTO[0]


class Corpo(QTextBrowser):
    """O corpo da mensagem. loadResource nunca vai à rede: cid: e data: vêm da mensagem, remoto:N do cache do app
    (só depois de "Carregar Conteúdo Remoto"); o resto (http, file, css externo) fica vazio."""
    pedidos_bloqueados = []          # para os testes: o que o motor de HTML tentou carregar

    def __init__(self, fundo_branco=False):
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.recursos = {}            # 'cid:x' → bytes
        self.dados = []
        self.urls = []
        self.anchorClicked.connect(self._link)
        self.document().contentsChanged.connect(self.ajustar)
        self.fundo_branco = fundo_branco

    def _link(self, url):
        if url.scheme() in ('http', 'https', 'mailto'):
            QDesktopServices.openUrl(url)

    def loadResource(self, tipo, url):
        s = url.toString()
        if s.startswith('cid:'):
            d = self.recursos.get(s[4:])
            if d:
                img = QImage()
                img.loadFromData(d)
                return img
            return QImage()
        if s.startswith('dados:'):
            try:
                cab, _, b64 = self.dados[int(s[6:])].partition(',')
                import base64
                img = QImage()
                img.loadFromData(base64.b64decode(b64))
                return img
            except (ValueError, IndexError):
                return QImage()
        if s.startswith('remoto:'):
            try:
                d = remoto().cache.get(self.urls[int(s[7:])])
            except (ValueError, IndexError):
                d = None
            img = QImage()
            if d:
                img.loadFromData(d)
            return img
        if s.startswith('bloqueado:'):          # espaço vazio no lugar da imagem, como no Mail
            img = QImage(1, 1, QImage.Format_ARGB32)
            img.fill(QColor(128, 128, 128, 22))
            return img
        Corpo.pedidos_bloqueados.append(s)
        return QImage() if tipo == 2 else ''

    def ajustar(self):
        doc = self.document()
        doc.setTextWidth(max(200, self.viewport().width()))
        h = int(doc.size().height()) + 8
        if self.height() != h:
            self.setFixedHeight(min(h, 200000))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.ajustar()

    def wheelEvent(self, e):
        e.ignore()                   # a rolagem é da conversa inteira


class CartaoAnexo(QFrame):
    """Anexo como no Mail: ícone pelo tipo, nome e tamanho; clique = Olhada Rápida; menu com Abrir e Salvar."""

    def __init__(self, leitor, msg, anexo):
        super().__init__()
        self.leitor, self.msg, self.anexo = leitor, msg, anexo
        self.setObjectName('cartao')
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(220, 52)
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 6, 10, 6)
        ic = QLabel()
        ic.setPixmap(self._icone().pixmap(32, 32))
        h.addWidget(ic)
        v = QVBoxLayout()
        v.setSpacing(0)
        n = QLabel(QFontMetrics(fonte(12, QFont.Medium)).elidedText(anexo['nome'], Qt.ElideMiddle, 150))
        n.setFont(fonte(12, QFont.Medium))
        t = QLabel(tamanho_legivel(anexo.get('tamanho')))
        t.setObjectName('sub')
        t.setFont(fonte(11))
        v.addWidget(n)
        v.addWidget(t)
        h.addLayout(v, 1)
        self.setToolTip(anexo['nome'])

    def _icone(self):
        from PyQt5.QtGui import QIcon
        tipo = self.anexo.get('tipo', '')
        nome = {'application/pdf': 'application-pdf'}.get(tipo) or tipo.replace('/', '-')
        ic = QIcon.fromTheme(nome, QIcon.fromTheme(tipo.split('/')[0] + '-x-generic'))
        if ic.isNull():
            return simbolo('documento', cores()['icone'], 32)
        return ic

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.leitor.olhar(self.msg, self.anexo)
        elif e.button() == Qt.RightButton:
            m = QMenu(self)
            m.addAction('Olhada Rápida', lambda: self.leitor.olhar(self.msg, self.anexo))
            m.addAction('Abrir Anexo', lambda: self.leitor.abrir_anexo(self.msg, self.anexo))
            m.addAction('Salvar Anexo…', lambda: self.leitor.salvar_anexo(self.msg, self.anexo))
            m.exec_(e.globalPos())

    def mouseDoubleClickEvent(self, e):
        self.leitor.abrir_anexo(self.msg, self.anexo)


class OlhadaRapida(QDialog):
    """Olhada Rápida de um anexo: imagens e texto aqui mesmo; o resto, botão "Abrir com o app padrão"."""

    def __init__(self, pai, nome, tipo, dados, abrir):
        super().__init__(pai, Qt.Tool)
        self.setWindowTitle(nome)
        self.resize(760, 560)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        img = QImage()
        if tipo.startswith('image/') and img.loadFromData(dados):
            l = QLabel()
            l.setAlignment(Qt.AlignCenter)
            px = QPixmap.fromImage(img)
            if px.width() > 740 or px.height() > 500:
                px = px.scaled(740, 500, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            l.setPixmap(px)
            v.addWidget(l, 1)
        elif tipo.startswith('text/'):
            t = QTextBrowser()
            t.setPlainText(dados[:500000].decode('utf-8', 'replace'))
            v.addWidget(t, 1)
        else:
            l = QLabel(f'<b>{H.escape(nome)}</b><br>{tamanho_legivel(len(dados))}')
            l.setAlignment(Qt.AlignCenter)
            v.addWidget(l, 1)
        b = QPushButton('Abrir com o App Padrão')
        b.clicked.connect(lambda: (abrir(), self.close()))
        v.addWidget(b, 0, Qt.AlignRight)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Space, Qt.Key_Escape):
            self.close()
        else:
            super().keyPressEvent(e)


class Elidido(QLabel):
    def __init__(self, texto='', px=12, peso=QFont.Normal, obj=None):
        super().__init__()
        self._t = texto
        self.setFont(fonte(px, peso))
        if obj:
            self.setObjectName(obj)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(texto)

    def setText(self, t):
        self._t = t
        super().setText(QFontMetrics(self.font()).elidedText(t, Qt.ElideRight, max(40, self.width())))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        super().setText(QFontMetrics(self.font()).elidedText(self._t, Qt.ElideRight, max(40, self.width())))


def lista_nomes(lst):
    return ', '.join(n or e for n, e in lst)


class Avatar(QWidget):
    """O avatar desenhado por nós: o QLabel com pixmap 2x sai cortado no tema claro do Kvantum (MacTahoe)."""

    def __init__(self, px, tam):
        super().__init__()
        self.px = px
        self.setFixedSize(tam, tam)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(self.rect(), self.px)


class CartaoMensagem(QFrame):
    """Uma mensagem da conversa (aberta ou recolhida)."""
    pediu_abrir = pyqtSignal(int)

    def __init__(self, leitor, msg, aberta=True, citacao=False):
        super().__init__()
        self.leitor, self.msg, self.aberta = leitor, msg, aberta
        self.setObjectName('mensagem')
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(20, 14, 20, 14)
        self.v.setSpacing(6)
        self.corpo = None
        self.citacao_vista = citacao
        self._cabecalho()
        if aberta:
            self.mostrar_corpo()

    def _cabecalho(self):
        m = self.msg
        h = QHBoxLayout()
        h.setSpacing(12)
        tam = 40 if self.aberta else 28
        av = Avatar(avatar(m['de_nome'], m['de_email'], tam), tam)
        h.addWidget(av, 0, Qt.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(1)
        linha1 = QHBoxLayout()
        linha1.setSpacing(5)
        nome = Elidido(m['de_nome'] or m['de_email'], 14, QFont.DemiBold)
        nome.setToolTip(f"{m['de_nome']} <{m['de_email']}>" if m['de_nome'] else m['de_email'])
        linha1.addWidget(nome, 1)
        if self.leitor.ctl and self.leitor.ctl.e_vip(m['de_email']):
            est = QLabel()
            est.setPixmap(simbolo('estrela_cheia', cores()['sub'], 12).pixmap(12, 12))
            est.setFixedWidth(12)
            linha1.insertWidget(0, est)
        data = QLabel(data_cabecalho(m['data']))
        data.setObjectName('sub')
        data.setFont(fonte(12))
        linha1.addWidget(data, 0, Qt.AlignRight | Qt.AlignTop)
        v.addLayout(linha1)
        if self.aberta:
            v.addWidget(Elidido(m['assunto'] or '(Sem Assunto)', 13, QFont.Medium))
            para = 'Para: ' + (lista_nomes(m.get('para', [])) or '—')
            if m.get('cc'):
                para += '   Cc: ' + lista_nomes(m['cc'])
            v.addWidget(Elidido(para, 12, obj='sub'))
            if m.get('responder_para'):
                v.addWidget(Elidido('Responder a: ' + lista_nomes(m['responder_para']), 12, obj='sub'))
        else:
            v.addWidget(Elidido(m.get('previa') or '', 12, obj='sub'))
        h.addLayout(v, 1)
        self.v.addLayout(h)

    def mousePressEvent(self, e):
        if not self.aberta and e.button() == Qt.LeftButton:
            self.pediu_abrir.emit(self.msg['id'])
        super().mousePressEvent(e)

    def mostrar_corpo(self):
        m = self.msg
        corpo = self.leitor.banco.corpo(m['id'])
        if corpo is None:
            self.aguardando = QLabel('Baixando a mensagem…')
            self.aguardando.setObjectName('sub')
            self.v.addWidget(self.aguardando)
            self.leitor.pedir_corpo(m['id'])
            return
        self.dados_corpo = corpo
        html = corpo.get('html')
        texto = corpo.get('texto')
        if m.get('descadastrar') and re.search(r'<(https?:|mailto:)', m['descadastrar']):
            self._faixa('Esta mensagem é de uma lista de e-mails.', 'Cancelar Assinatura', self._descadastrar)
        permitir = self.leitor.remoto_liberado(m)
        bloqueados = 0
        self.corpo = Corpo()
        for a in corpo.get('anexos', []):
            if a.get('cid'):
                self.corpo.recursos[a['cid']] = None
        if html:
            novo, citado = separar_citacao_html(html)
            limpo, bloqueados, urls, dados = html_seguro.limpar(novo if not self.citacao_vista else html, permitir)
            self.corpo.urls, self.corpo.dados = urls, dados
            self._carregar_cids(corpo)
            self.corpo.setStyleSheet('QTextBrowser { background: #ffffff; color: #1c1c1e; }')
            self.corpo.document().setDefaultStyleSheet('body { color: #1c1c1e; } a { color: #0a64d8; }')
            self.corpo.setHtml(limpo)
            if urls and permitir:
                remoto().baixar(urls)
        else:
            novo, citado = separar_citacao(texto or '')
            c = cores()
            self.corpo.setStyleSheet(f'QTextBrowser {{ background: transparent; color: {css(c["texto"])}; }}')
            self.corpo.document().setDefaultStyleSheet(f'a {{ color: {css(AZUL)}; }}')
            self.corpo.document().setDefaultFont(fonte(13))
            self.corpo.setHtml(html_seguro.texto_para_html(texto if self.citacao_vista else novo))
        if bloqueados and not permitir:
            self._faixa('Esta mensagem contém conteúdo remoto.', 'Carregar Conteúdo Remoto',
                        lambda: self.leitor.liberar_remoto(m))
        self.v.addWidget(self.corpo)
        if citado and not self.citacao_vista:
            b = QPushButton('Mostrar Mais')
            b.setObjectName('link')
            b.setFlat(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(self._mostrar_citacao)
            self.v.addWidget(b, 0, Qt.AlignLeft)
            self.b_mais = b
        anexos = [a for a in corpo.get('anexos', []) if not a.get('inline')]
        if anexos:
            fila = QWidget()
            from PyQt5.QtWidgets import QGridLayout
            g = QGridLayout(fila)
            g.setContentsMargins(0, 6, 0, 0)
            g.setSpacing(8)
            for i, a in enumerate(anexos):
                g.addWidget(CartaoAnexo(self.leitor, m, a), i // 3, i % 3, Qt.AlignLeft)
            g.setColumnStretch(3, 1)
            self.v.addWidget(fila)

    def _carregar_cids(self, corpo):
        bruto = corpo.get('bruto')
        for a in corpo.get('anexos', []):
            if a.get('cid') and bruto:
                self.corpo.recursos[a['cid']] = mime.parte_bruta(bruto, a['secao'])

    def _faixa(self, texto, botao, f):
        w = QFrame()
        w.setObjectName('faixa')
        h = QHBoxLayout(w)
        h.setContentsMargins(12, 6, 8, 6)
        l = QLabel(texto)
        l.setFont(fonte(12))
        h.addWidget(l, 1)
        b = QPushButton(botao)
        b.setObjectName('faixa_botao')
        b.clicked.connect(f)
        h.addWidget(b)
        self.v.addWidget(w)
        return w

    def _mostrar_citacao(self):
        self.citacao_vista = True
        self.leitor.recarregar_cartao(self)

    def _descadastrar(self):
        alvos = re.findall(r'<([^>]+)>', self.msg.get('descadastrar') or '')
        web = next((a for a in alvos if a.lower().startswith('https:')), None)
        if web:
            QDesktopServices.openUrl(QUrl(web))
        else:
            mail = next((a for a in alvos if a.lower().startswith('mailto:')), None)
            if mail and self.leitor.ctl:
                self.leitor.ctl.nova_mensagem(**mime.mailto(mail))


class Leitor(QScrollArea):
    """A coluna da direita. mostrar(msgs, foco): a conversa (msgs em ordem de data)."""

    def __init__(self, ctl, banco):
        super().__init__()
        self.ctl, self.banco = ctl, banco
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.msgs, self.foco = [], None
        self.cartoes = []
        self.liberados = set()
        self.citacoes = set()
        self.viewport().setAutoFillBackground(True)
        self.vazio()
        remoto().chegou.connect(lambda *_: self._remoto_chegou())

    def vazio(self, texto='Nenhuma Mensagem Selecionada'):
        """O aviso do meio ("Nenhuma Mensagem Selecionada"): um widget só, que só troca o texto quando já está na
        tela (a lista é refeita muitas vezes durante a sincronização; nada de empilhar avisos)."""
        self.msgs, self.cartoes = [], []
        atual = self.widget()
        if atual is not None and atual.property('aviso'):
            l = atual.findChild(QLabel, 'vazio')
            if l is not None:
                if l.text() != texto:
                    l.setText(texto)
                    atual.update()
                return
        w = Fundo()
        w.setProperty('aviso', True)
        w.setObjectName('leitor')
        v = QVBoxLayout(w)
        l = QLabel(texto)
        l.setObjectName('vazio')
        l.setAlignment(Qt.AlignCenter)
        l.setFont(fonte(18, QFont.Medium))
        v.addWidget(l)
        trocar_conteudo(self, w)

    def mostrar(self, msgs, foco=None, abertas=None):
        self.msgs = list(msgs)
        self.foco = foco or (self.msgs[-1]['id'] if self.msgs else None)
        if not self.msgs:
            self.vazio()
            return
        self.abertas = set(abertas or ()) | {self.foco}
        self.citacoes = set()
        self._montar()

    def _montar(self):
        w = Fundo()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.cartoes = []
        if len(self.msgs) > 1:
            t = QLabel(self.msgs[-1]['assunto'] or '(Sem Assunto)')
            t.setFont(fonte(17, QFont.DemiBold))
            t.setContentsMargins(20, 14, 20, 4)
            t.setWordWrap(True)
            v.addWidget(t)
            n = QLabel(f'{len(self.msgs)} mensagens')
            n.setObjectName('sub')
            n.setFont(fonte(12))
            n.setContentsMargins(20, 0, 20, 8)
            v.addWidget(n)
        # a mais nova no alto, como o Mail ("Ver mais recentes no alto")
        for m in reversed(self.msgs):
            c = CartaoMensagem(self, m, aberta=m['id'] in self.abertas, citacao=m['id'] in self.citacoes)
            c.pediu_abrir.connect(self.abrir)
            self.cartoes.append(c)
            v.addWidget(c)
            linha = QFrame()
            linha.setObjectName('divisoria')
            linha.setFixedHeight(1)
            v.addWidget(linha)
        v.addStretch(1)
        trocar_conteudo(self, w)
        self.verticalScrollBar().setValue(0)

    def abrir(self, ident):
        self.abertas.add(ident)
        self._montar()

    def recarregar_cartao(self, cartao):
        self.citacoes.add(cartao.msg['id'])
        pos = self.verticalScrollBar().value()
        self._montar()
        self.verticalScrollBar().setValue(pos)

    @staticmethod
    def _assinatura(msgs):
        return tuple((m['id'], m.get('flags'), m.get('tem_corpo'), m.get('anexo')) for m in msgs)

    def recarregar(self):
        """Relê as mensagens mostradas; só remonta se algo delas mudou (a lista é refeita a cada segundo durante a
        sincronização: remontar sempre fazia a leitura piscar e voltar ao topo)."""
        if self.msgs:
            novas = []
            for m in self.msgs:
                x = self.banco.msg(m['id'])
                if x:
                    novas.append(x)
            mudou = self._assinatura(novas) != self._assinatura(self.msgs)
            self.msgs = novas
            if not self.msgs:
                self.vazio()
            elif mudou:
                pos = self.verticalScrollBar().value()
                self._montar()
                self.verticalScrollBar().setValue(pos)

    # ---------- conteúdo remoto
    def remoto_liberado(self, m):
        return m['id'] in self.liberados or not (self.ctl.cfg.get('proteger', True) if self.ctl else True)

    def liberar_remoto(self, m):
        self.liberados.add(m['id'])
        self._montar()

    def _remoto_chegou(self):
        if any(c.corpo is not None and c.corpo.urls for c in self.cartoes):
            pos = self.verticalScrollBar().value()
            self._montar()
            self.verticalScrollBar().setValue(pos)

    # ---------- corpo e anexos (via controle)
    def pedir_corpo(self, ident):
        if self.ctl:
            self.ctl.baixar_corpo(ident, lambda *_: self.recarregar() if any(m['id'] == ident for m in self.msgs)
                                  else None)

    def dados_anexo(self, msg, anexo, ao_fim):
        c = self.banco.corpo(msg['id'])
        if c and c.get('bruto'):
            ao_fim(mime.parte_bruta(c['bruto'], anexo['secao']), None)
            return
        self.ctl.pedir(msg['conta'], 'baixar_secao', msg['id'], anexo, ao_fim=ao_fim)

    def _gravar_cache(self, msg, anexo, dados):
        d = dir_cache_anexos(f"{msg['conta']}/{msg['pasta']}/{msg['uid']}")
        caminho = os.path.join(d, mime.nome_seguro(anexo['nome']))
        with open(caminho, 'wb') as f:
            f.write(dados)
        os.chmod(caminho, 0o600)
        return caminho

    def olhar(self, msg, anexo):
        def fim(dados, erro):
            if erro or dados is None:
                return self.ctl.aviso(erro or 'Não foi possível abrir o anexo.')
            self.olhada = OlhadaRapida(self.window(), anexo['nome'], anexo.get('tipo', ''), dados,
                                       lambda: self._abrir(msg, anexo, dados))
            self.olhada.show()
        self.dados_anexo(msg, anexo, fim)

    def _abrir(self, msg, anexo, dados):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self._gravar_cache(msg, anexo, dados)))

    def abrir_anexo(self, msg, anexo):
        self.dados_anexo(msg, anexo, lambda d, e: self._abrir(msg, anexo, d) if d is not None else
                         self.ctl.aviso(e or 'Não foi possível abrir o anexo.'))

    def salvar_anexo(self, msg, anexo, caminho=None):
        if caminho is None:
            pasta = os.path.expanduser('~/Downloads')
            caminho, _ = QFileDialog.getSaveFileName(self, 'Salvar Anexo', os.path.join(
                pasta if os.path.isdir(pasta) else os.path.expanduser('~'), mime.nome_seguro(anexo['nome'])))
            if not caminho:
                return

        def fim(d, e):
            if d is None:
                return self.ctl.aviso(e or 'Não foi possível salvar o anexo.')
            with open(caminho, 'wb') as f:
                f.write(d)
        self.dados_anexo(msg, anexo, fim)
