"""Aparência do Correio: tema claro/escuro (~/.config/macbook-aparencia; MACBOOK_APARENCIA nos testes), cores do
Mail do Sequoia, os símbolos desenhados pelo próprio app (no traço dos SF Symbols) e os botões da barra."""
import hashlib
import os

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import QApplication, QToolButton

AZUL = QColor('#0a84ff')
CFG_DIR = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
APARENCIA = os.path.join(CFG_DIR, 'macbook-aparencia')
# Cores das categorias do Mail (Principal, Transações, Atualizações, Promoções)
CATEGORIAS = [('principal', 'Principal', '#0a84ff', 'pessoa'), ('transacoes', 'Transações', '#30b94d', 'carrinho'),
              ('atualizacoes', 'Atualizações', '#8e5cf7', 'balao'), ('promocoes', 'Promoções', '#ff375f', 'megafone')]


def tema_escuro():
    v = os.environ.get('MACBOOK_APARENCIA', '').strip()
    if v in ('claro', 'escuro'):
        return v == 'escuro'
    try:
        with open(APARENCIA) as f:
            return f.read().strip() == 'escuro'
    except OSError:
        app = QApplication.instance()
        return bool(app) and app.palette().color(QPalette.Window).lightness() < 128


def cores():
    if tema_escuro():
        c = dict(fundo='#1e1e1e', lateral='#2b2a2e', lista='#1e1e1e', texto='#f2f2f4', sub='#98989d',
                 fraco='#636366', linha='#38383a', sel='#464649', selfoco='#0a5fd1', campo='#3a393c',
                 barra='#2b2a2e', papel='#1e1e1e', cartao='#2c2c2e', aviso='#2c2c2e', icone='#c7c7cc',
                 lateral_sel='#48474b')
    else:
        c = dict(fundo='#ffffff', lateral='#e9e7eb', lista='#ffffff', texto='#1c1c1e', sub='#86868b',
                 fraco='#c7c7cc', linha='#e5e5ea', sel='#dcdcdf', selfoco='#0a84ff', campo='#e3e1e5',
                 barra='#f4f3f5', papel='#ffffff', cartao='#f4f4f6', aviso='#f2f2f4', icone='#6e6e73',
                 lateral_sel='#d3d1d6')
    return {k: QColor(v) for k, v in c.items()}


def css(c):
    c = QColor(c)
    return f'rgba({c.red()},{c.green()},{c.blue()},{c.alphaF():.3f})'


def paleta():
    escuro = tema_escuro()
    c = cores()
    p = QPalette()
    for papel, k in ((QPalette.Window, 'fundo'), (QPalette.Base, 'papel'), (QPalette.AlternateBase, 'cartao'),
                     (QPalette.Button, 'campo'), (QPalette.ToolTipBase, 'barra')):
        p.setColor(papel, c[k])
    for papel in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText, QPalette.ToolTipText):
        p.setColor(papel, c['texto'])
    p.setColor(QPalette.PlaceholderText, c['sub'])
    p.setColor(QPalette.Highlight, QColor('#0a5fd1') if escuro else QColor('#b3d7ff'))
    p.setColor(QPalette.HighlightedText, QColor('#ffffff') if escuro else QColor('#000000'))
    p.setColor(QPalette.Link, AZUL)
    for k in ('Text', 'WindowText', 'ButtonText'):
        p.setColor(QPalette.Disabled, getattr(QPalette, k), QColor('#6e6e73' if escuro else '#b0b0b5'))
    return p


def fonte(px, peso=QFont.Normal):
    f = QFont()
    f.setPixelSize(px)
    f.setWeight(peso)
    return f


def glifo(p, nome, r, cor, larg=1.45):
    """Símbolos do Mail desenhados à mão, no retângulo r (proporções de 18×18)."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    cor = QColor(cor)
    k = r.width() / 18
    pen = QPen(cor, larg * k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    x, y, w, h = r.x(), r.y(), r.width(), r.height()

    def P(a, b):
        return QPointF(x + a * w, y + b * h)

    def R(a, b, c, d, raio=0.0):
        p.drawRoundedRect(QRectF(x + a * w, y + b * h, c * w, d * h), raio * w, raio * w)

    def linha(*pts):
        p.drawPolyline(QPolygonF([P(a, b) for a, b in pts]))

    if nome == 'envelope':                 # Obter Mensagens
        R(0.1, 0.24, 0.8, 0.54, 0.08)
        linha((0.12, 0.28), (0.5, 0.56), (0.88, 0.28))
    elif nome == 'compor':                 # Nova Mensagem (square.and.pencil)
        linha((0.52, 0.18), (0.2, 0.18), (0.14, 0.24), (0.14, 0.82), (0.2, 0.88), (0.76, 0.88), (0.82, 0.82),
              (0.82, 0.5))
        c = QPainterPath(P(0.42, 0.62))
        c.lineTo(P(0.44, 0.5))
        c.lineTo(P(0.78, 0.16))
        c.lineTo(P(0.88, 0.26))
        c.lineTo(P(0.54, 0.6))
        c.closeSubpath()
        p.drawPath(c)
    elif nome == 'arquivar':               # archivebox
        R(0.1, 0.2, 0.8, 0.18, 0.04)
        linha((0.16, 0.38), (0.16, 0.84), (0.84, 0.84), (0.84, 0.38))
        p.drawLine(P(0.4, 0.54), P(0.6, 0.54))
    elif nome == 'lixo':                   # trash
        p.drawLine(P(0.14, 0.24), P(0.86, 0.24))
        linha((0.38, 0.24), (0.4, 0.12), (0.6, 0.12), (0.62, 0.24))
        linha((0.22, 0.24), (0.28, 0.88), (0.72, 0.88), (0.78, 0.24))
        p.drawLine(P(0.42, 0.4), P(0.43, 0.74))
        p.drawLine(P(0.58, 0.4), P(0.57, 0.74))
    elif nome == 'spam':                   # xmark.bin
        linha((0.12, 0.3), (0.12, 0.84), (0.88, 0.84), (0.88, 0.3))
        R(0.06, 0.16, 0.88, 0.14, 0.03)
        p.drawLine(P(0.4, 0.46), P(0.6, 0.68))
        p.drawLine(P(0.6, 0.46), P(0.4, 0.68))
    elif nome == 'responder':              # arrowshape.turn.up.left
        c = QPainterPath(P(0.42, 0.18))
        c.lineTo(P(0.1, 0.46))
        c.lineTo(P(0.42, 0.74))
        c.lineTo(P(0.42, 0.58))
        c.cubicTo(P(0.64, 0.56), P(0.8, 0.64), P(0.9, 0.84))
        c.cubicTo(P(0.88, 0.56), P(0.72, 0.36), P(0.42, 0.34))
        c.closeSubpath()
        p.drawPath(c)
    elif nome == 'responder_todos':        # arrowshape.turn.up.left.2
        c = QPainterPath(P(0.5, 0.2))
        c.lineTo(P(0.24, 0.46))
        c.lineTo(P(0.5, 0.72))
        c.lineTo(P(0.5, 0.58))
        c.cubicTo(P(0.68, 0.56), P(0.82, 0.64), P(0.92, 0.84))
        c.cubicTo(P(0.9, 0.56), P(0.76, 0.36), P(0.5, 0.34))
        c.closeSubpath()
        p.drawPath(c)
        linha((0.32, 0.2), (0.06, 0.46), (0.32, 0.72))
    elif nome == 'encaminhar':             # arrowshape.turn.up.right
        c = QPainterPath(P(0.58, 0.18))
        c.lineTo(P(0.9, 0.46))
        c.lineTo(P(0.58, 0.74))
        c.lineTo(P(0.58, 0.58))
        c.cubicTo(P(0.36, 0.56), P(0.2, 0.64), P(0.1, 0.84))
        c.cubicTo(P(0.12, 0.56), P(0.28, 0.36), P(0.58, 0.34))
        c.closeSubpath()
        p.drawPath(c)
    elif nome in ('bandeira', 'bandeira_cheia'):
        p.drawLine(P(0.22, 0.12), P(0.22, 0.9))
        c = QPainterPath(P(0.22, 0.14))
        c.cubicTo(P(0.42, 0.06), P(0.56, 0.24), P(0.82, 0.16))
        c.lineTo(P(0.82, 0.54))
        c.cubicTo(P(0.56, 0.62), P(0.42, 0.44), P(0.22, 0.52))
        c.closeSubpath()
        if nome == 'bandeira_cheia':
            p.setBrush(cor)
        p.drawPath(c)
    elif nome in ('estrela', 'estrela_cheia'):
        import math
        pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            rr = 0.42 if i % 2 == 0 else 0.18
            pts.append(P(0.5 + rr * math.cos(ang), 0.54 + rr * math.sin(ang)))
        if nome == 'estrela_cheia':
            p.setBrush(cor)
        p.drawPolygon(QPolygonF(pts))
    elif nome == 'caixa_entrada':          # tray
        linha((0.1, 0.56), (0.24, 0.2), (0.76, 0.2), (0.9, 0.56))
        linha((0.1, 0.56), (0.1, 0.82), (0.9, 0.82), (0.9, 0.56), (0.66, 0.56), (0.6, 0.66), (0.4, 0.66),
              (0.34, 0.56), (0.1, 0.56))
    elif nome == 'enviadas':               # paperplane
        c = QPainterPath(P(0.1, 0.46))
        c.lineTo(P(0.9, 0.12))
        c.lineTo(P(0.62, 0.88))
        c.lineTo(P(0.46, 0.56))
        c.closeSubpath()
        p.drawPath(c)
        p.drawLine(P(0.46, 0.56), P(0.9, 0.12))
    elif nome == 'rascunhos':              # doc
        linha((0.58, 0.1), (0.22, 0.1), (0.22, 0.9), (0.78, 0.9), (0.78, 0.3), (0.58, 0.1), (0.58, 0.3), (0.78, 0.3))
    elif nome == 'pasta':
        c = QPainterPath(P(0.1, 0.28))
        c.lineTo(P(0.1, 0.8))
        c.lineTo(P(0.9, 0.8))
        c.lineTo(P(0.9, 0.36))
        c.lineTo(P(0.48, 0.36))
        c.lineTo(P(0.4, 0.24))
        c.lineTo(P(0.14, 0.24))
        c.closeSubpath()
        p.drawPath(c)
    elif nome == 'inteligente':            # gearshape folder
        glifo(p, 'pasta', r, cor, larg)
        p.drawEllipse(P(0.5, 0.58), 0.1 * w, 0.1 * h)
    elif nome == 'lembrete':               # clock
        p.drawEllipse(P(0.5, 0.5), 0.38 * w, 0.38 * h)
        linha((0.5, 0.26), (0.5, 0.5), (0.66, 0.6))
    elif nome == 'agendada':               # paperplane + clock
        glifo(p, 'lembrete', r, cor, larg)
    elif nome == 'clipe':                  # paperclip
        c = QPainterPath(P(0.66, 0.3))
        c.lineTo(P(0.66, 0.7))
        c.cubicTo(P(0.66, 0.94), P(0.3, 0.94), P(0.3, 0.7))
        c.lineTo(P(0.3, 0.24))
        c.cubicTo(P(0.3, 0.06), P(0.56, 0.06), P(0.56, 0.24))
        c.lineTo(P(0.56, 0.66))
        c.cubicTo(P(0.56, 0.76), P(0.42, 0.76), P(0.42, 0.66))
        c.lineTo(P(0.42, 0.32))
        p.drawPath(c)
    elif nome == 'busca':
        p.drawEllipse(QRectF(x + 0.16 * w, y + 0.16 * h, 0.5 * w, 0.5 * h))
        p.drawLine(P(0.6, 0.6), P(0.84, 0.84))
    elif nome == 'lateral':
        R(0.08, 0.2, 0.84, 0.62, 0.12)
        p.drawLine(P(0.38, 0.2), P(0.38, 0.82))
    elif nome == 'filtro':                 # line.3.horizontal.decrease.circle
        p.drawEllipse(P(0.5, 0.5), 0.4 * w, 0.4 * h)
        p.drawLine(P(0.3, 0.38), P(0.7, 0.38))
        p.drawLine(P(0.36, 0.5), P(0.64, 0.5))
        p.drawLine(P(0.43, 0.62), P(0.57, 0.62))
    elif nome == 'filtro_cheio':
        p.setBrush(cor)
        p.drawEllipse(P(0.5, 0.5), 0.4 * w, 0.4 * h)
        p.setPen(QPen(QColor('#ffffff'), larg * k, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(P(0.3, 0.38), P(0.7, 0.38))
        p.drawLine(P(0.36, 0.5), P(0.64, 0.5))
        p.drawLine(P(0.43, 0.62), P(0.57, 0.62))
    elif nome == 'arroba':
        p.drawEllipse(P(0.5, 0.5), 0.16 * w, 0.16 * h)
        c = QPainterPath(P(0.66, 0.36))
        c.lineTo(P(0.66, 0.6))
        c.cubicTo(P(0.66, 0.74), P(0.88, 0.74), P(0.88, 0.5))
        c.arcTo(QRectF(x + 0.12 * w, y + 0.12 * h, 0.76 * w, 0.76 * h), 0, 300)
        p.drawPath(c)
    elif nome == 'pessoa':
        p.drawEllipse(P(0.5, 0.34), 0.16 * w, 0.16 * h)
        c = QPainterPath(P(0.18, 0.86))
        c.cubicTo(P(0.2, 0.56), P(0.8, 0.56), P(0.82, 0.86))
        c.closeSubpath()
        p.drawPath(c)
    elif nome == 'carrinho':
        linha((0.06, 0.2), (0.2, 0.2), (0.3, 0.64), (0.78, 0.64), (0.88, 0.32), (0.24, 0.32))
        p.drawEllipse(P(0.36, 0.8), 0.06 * w, 0.06 * h)
        p.drawEllipse(P(0.72, 0.8), 0.06 * w, 0.06 * h)
    elif nome == 'balao':
        c = QPainterPath()
        c.addRoundedRect(QRectF(x + 0.1 * w, y + 0.16 * h, 0.8 * w, 0.56 * h), 0.2 * w, 0.2 * w)
        p.drawPath(c)
        linha((0.3, 0.72), (0.26, 0.9), (0.48, 0.72))
    elif nome == 'megafone':
        c = QPainterPath(P(0.14, 0.38))
        c.lineTo(P(0.36, 0.38))
        c.lineTo(P(0.82, 0.14))
        c.lineTo(P(0.82, 0.8))
        c.lineTo(P(0.36, 0.58))
        c.lineTo(P(0.14, 0.58))
        c.closeSubpath()
        p.drawPath(c)
        linha((0.3, 0.58), (0.36, 0.86), (0.46, 0.86), (0.44, 0.62))
    elif nome == 'enviar':                 # paperplane.fill
        c = QPainterPath(P(0.08, 0.46))
        c.lineTo(P(0.92, 0.1))
        c.lineTo(P(0.62, 0.9))
        c.lineTo(P(0.46, 0.58))
        c.closeSubpath()
        p.setBrush(cor)
        p.drawPath(c)
    elif nome == 'Aa':
        p.setPen(cor)
        p.setFont(fonte(int(h * 0.64), QFont.Medium))
        p.drawText(r, Qt.AlignCenter, 'Aa')
    elif nome == 'cabecalhos':             # list.bullet.rectangle
        R(0.1, 0.16, 0.8, 0.68, 0.12)
        for yy in (0.36, 0.5, 0.64):
            p.drawLine(P(0.3, yy), P(0.72, yy))
    elif nome == 'link':
        R(0.06, 0.36, 0.48, 0.28, 0.14)
        R(0.46, 0.36, 0.48, 0.28, 0.14)
    elif nome == 'lista':
        p.setBrush(cor)
        for yy in (0.28, 0.5, 0.72):
            p.drawEllipse(P(0.2, yy), 0.05 * w, 0.05 * h)
        p.setBrush(Qt.NoBrush)
        for yy in (0.28, 0.5, 0.72):
            p.drawLine(P(0.38, yy), P(0.88, yy))
    elif nome == 'numerada':
        p.setFont(fonte(max(6, int(h * 0.26)), QFont.DemiBold))
        for i, yy in enumerate((0.28, 0.5, 0.72), 1):
            p.drawText(QRectF(x, y + (yy - 0.14) * h, 0.3 * w, 0.28 * h), Qt.AlignCenter, str(i))
            p.drawLine(P(0.38, yy), P(0.88, yy))
    elif nome == 'mais':
        p.drawLine(P(0.5, 0.2), P(0.5, 0.8))
        p.drawLine(P(0.2, 0.5), P(0.8, 0.5))
    elif nome == 'menos':
        p.drawLine(P(0.2, 0.5), P(0.8, 0.5))
    elif nome == 'seta_baixo':
        linha((0.3, 0.4), (0.5, 0.6), (0.7, 0.4))
    elif nome == 'seta_dir':
        linha((0.4, 0.3), (0.6, 0.5), (0.4, 0.7))
    elif nome == 'escudo':                 # Proteção de privacidade
        c = QPainterPath(P(0.5, 0.1))
        c.cubicTo(P(0.66, 0.2), P(0.8, 0.2), P(0.84, 0.2))
        c.cubicTo(P(0.84, 0.6), P(0.7, 0.78), P(0.5, 0.9))
        c.cubicTo(P(0.3, 0.78), P(0.16, 0.6), P(0.16, 0.2))
        c.cubicTo(P(0.2, 0.2), P(0.34, 0.2), P(0.5, 0.1))
        p.drawPath(c)
    elif nome == 'documento':
        glifo(p, 'rascunhos', r, cor, larg)
    elif nome == 'olho':
        c = QPainterPath(P(0.06, 0.5))
        c.cubicTo(P(0.3, 0.16), P(0.7, 0.16), P(0.94, 0.5))
        c.cubicTo(P(0.7, 0.84), P(0.3, 0.84), P(0.06, 0.5))
        p.drawPath(c)
        p.drawEllipse(P(0.5, 0.5), 0.13 * w, 0.13 * h)
    elif nome == 'baixar':
        p.drawLine(P(0.5, 0.14), P(0.5, 0.66))
        linha((0.3, 0.46), (0.5, 0.66), (0.7, 0.46))
        p.drawLine(P(0.18, 0.86), P(0.82, 0.86))
    p.restore()


def simbolo(nome, cor, tam=18):
    px = QPixmap(tam * 2, tam * 2)
    px.setDevicePixelRatio(2)
    px.fill(Qt.transparent)
    p = QPainter(px)
    glifo(p, nome, QRectF(0, 0, tam, tam), cor)
    p.end()
    return QIcon(px)


def cor_avatar(chave):
    """Cor estável por remetente (os tons dos avatares de Contatos)."""
    tons = ['#8e8e93', '#a2845e', '#5ac8fa', '#34c759', '#ff9500', '#af52de', '#ff2d55', '#5856d6', '#30b0c7']
    h = int(hashlib.md5((chave or '').lower().encode()).hexdigest(), 16)
    return QColor(tons[h % len(tons)])


def iniciais(nome, email_=''):
    partes = [x for x in (nome or '').replace('"', '').split() if x[:1].isalpha()]
    if len(partes) >= 2:
        return (partes[0][0] + partes[-1][0]).upper()
    if partes:
        return partes[0][0].upper()
    return (email_[:1] or '?').upper()


def avatar(nome, email_, tam=36):
    """Círculo com as iniciais em degradê cinza, como o Mail sem foto do contato."""
    px = QPixmap(tam * 2, tam * 2)
    px.setDevicePixelRatio(2)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    from PyQt5.QtGui import QLinearGradient
    g = QLinearGradient(0, 0, 0, tam)
    g.setColorAt(0, QColor('#a5abb8'))
    g.setColorAt(1, QColor('#858994'))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawEllipse(QRectF(0, 0, tam, tam))
    p.setPen(QColor('#ffffff'))
    p.setFont(fonte(int(tam * 0.4), QFont.DemiBold))
    p.drawText(QRectF(0, 0, tam, tam), Qt.AlignCenter, iniciais(nome, email_))
    p.end()
    return px


class Botao(QToolButton):
    """Botão da barra de ferramentas: só o símbolo, fundo ao passar o mouse, como no Mail."""

    def __init__(self, nome, dica, f=None, tam=(36, 28), icone=18):
        super().__init__()
        self.nome = nome
        self.setToolTip(dica)
        self.setAccessibleName(dica.split(' (')[0])
        self.setAutoRaise(True)
        self.setIconSize(QSize(icone, icone))
        self.setFixedSize(*tam)
        self.setFocusPolicy(Qt.NoFocus)
        if f:
            self.clicked.connect(lambda *_: f())
        self.pintar()

    def pintar(self):
        c = cores()
        self.setIcon(simbolo(self.nome, c['icone'], self.iconSize().width()))
