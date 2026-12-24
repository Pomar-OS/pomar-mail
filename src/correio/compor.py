"""Janela Nova Mensagem do Correio (como a do Mail): Para, Cc, Cco, Responder a, Assunto e De, com os endereços
completados pelo histórico; texto formatado (negrito, itálico, sublinhado, listas, links) ou simples (⇧⌘T);
anexos por arrastar e soltar ou Anexar Arquivos (⇧⌘A); assinatura por conta; Enviar (⇧⌘D) e Enviar Depois;
rascunho gravado sozinho a cada 30 s e ao fechar (em Rascunhos, no servidor)."""
import os
import time
from datetime import datetime, timedelta

from PyQt5.QtCore import QDateTime, QEvent, QSize, QStringListModel, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QFont, QKeySequence, QTextCharFormat, QTextCursor, QTextListFormat
from PyQt5.QtWidgets import (QAction, QComboBox, QCompleter, QDateTimeEdit, QDialog, QDialogButtonBox,
                             QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMainWindow, QMenu, QMessageBox, QPushButton, QTextEdit, QToolButton, QVBoxLayout,
                             QWidget)

import mime
from visual import AZUL, Botao, cores, css, fonte, simbolo, tema_escuro

ABERTAS = []


def tamanho_legivel(n):
    for u in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1000 or u == 'GB':
            return f'{n:.0f} {u}' if u == 'bytes' else f'{n:.1f} {u}'.replace('.', ',')
        n /= 1000


class CampoEnderecos(QLineEdit):
    """Campo de endereços separados por vírgula; completa o último pelo histórico (nome ou e-mail)."""

    def __init__(self, banco):
        super().__init__()
        self.banco = banco
        self.modelo = QStringListModel(self)
        self.comp = QCompleter(self.modelo, self)
        self.comp.setCaseSensitivity(Qt.CaseInsensitive)
        self.comp.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self.comp.setWidget(self)
        self.comp.activated[str].connect(self._escolher)
        self.textEdited.connect(self._sugerir)
        self.setFrame(False)

    def _parte(self):
        t = self.text()[:self.cursorPosition()]
        return t.rsplit(',', 1)[-1].strip()

    def _sugerir(self, *_):
        p = self._parte()
        if len(p) < 1 or not self.banco:
            self.comp.popup().hide()
            return
        ops = [f'{n} <{e}>' if n else e for n, e in self.banco.completar(p)]
        self.modelo.setStringList(ops)
        if ops:
            self.comp.complete()
        else:
            self.comp.popup().hide()

    def _escolher(self, s):
        antes = self.text()[:self.cursorPosition()]
        depois = self.text()[self.cursorPosition():]
        base = antes.rsplit(',', 1)[0] + ', ' if ',' in antes else ''
        self.setText(base + s + ', ' + depois.lstrip(', '))
        self.setCursorPosition(len(base + s) + 2)

    def lista(self):
        return mime.enderecos(self.text())

    def invalidos(self):
        r = []
        for parte in [x.strip() for x in self.text().split(',') if x.strip()]:
            if not mime.enderecos(parte) or not mime.enderecos(parte)[0][1].split('@')[-1].count('.') and \
                    not mime.enderecos(parte)[0][1].endswith(('.test', 'localhost')):
                r.append(parte)
        return r


class Corpo(QTextEdit):
    soltou = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptRichText(True)
        self.setFrameShape(QFrame.NoFrame)

    def canInsertFromMimeData(self, m):
        return m.hasUrls() or super().canInsertFromMimeData(m)

    def insertFromMimeData(self, m):
        arqs = [u.toLocalFile() for u in m.urls() if u.isLocalFile() and os.path.isfile(u.toLocalFile())]
        if arqs:
            self.soltou.emit(arqs)
            return
        if not self.acceptRichText() and m.hasText():
            self.insertPlainText(m.text())
            return
        super().insertFromMimeData(m)


class EscolherData(QDialog):
    """Enviar Depois…: data e hora."""

    def __init__(self, pai):
        super().__init__(pai)
        self.setWindowTitle('Enviar Depois')
        v = QVBoxLayout(self)
        v.addWidget(QLabel('Escolha quando enviar esta mensagem:'))
        self.quando = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self.quando.setCalendarPopup(True)
        self.quando.setDisplayFormat('dd/MM/yyyy HH:mm')
        self.quando.setMinimumDateTime(QDateTime.currentDateTime())
        v.addWidget(self.quando)
        b = QDialogButtonBox()
        b.addButton('Cancelar', QDialogButtonBox.RejectRole)
        b.addButton('Agendar', QDialogButtonBox.AcceptRole)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        v.addWidget(b)


class Compor(QMainWindow):
    """Uma mensagem nova. ctl: o controle do app (contas, banco, pedir()).
    tipo: nova | responder | responder_todos | encaminhar | rascunho."""

    def __init__(self, ctl, conta_id=None, para='', cc='', cco='', assunto='', corpo='', anexos=(),
                 em_resposta=None, referencias=None, rascunho_id=None, citacao_html=None):
        super().__init__()
        self.ctl = ctl
        self.anexos = []            # (nome, tipo, bytes)
        self.em_resposta, self.referencias = em_resposta, referencias
        self.rascunho_id = rascunho_id
        self.enviando = False
        self.fechar_sem_perguntar = False
        self.setWindowTitle('Nova Mensagem')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(720, 620)
        self.setAcceptDrops(True)
        self._montar()
        contas = ctl.contas()
        for c in contas:
            self.de.addItem(f"{c.get('nome') or ''} <{c['email']}>".strip(), c['id'])
        if conta_id:
            i = self.de.findData(conta_id)
            if i >= 0:
                self.de.setCurrentIndex(i)
        self.para.setText(para)
        self.cc.setText(cc)
        self.cco.setText(cco)
        if cco:
            self.mostrar_campo('cco', True)
        self.assunto.setText(assunto)
        simples = ctl.cfg.get('formato', 'formatado') == 'simples'
        self.corpo.setAcceptRichText(not simples)
        self.corpo.setPlainText(corpo or '')
        self._assinatura_atual = ''
        self._por_assinatura()
        for a in anexos:
            self.anexar(a)
        c = self.corpo.textCursor()
        c.movePosition(QTextCursor.Start)
        self.corpo.setTextCursor(c)
        self.corpo.document().setModified(False)
        self.modificado = False
        for w in (self.para, self.cc, self.cco, self.responder_a, self.assunto):
            w.textEdited.connect(self._mudou)
        self.corpo.textChanged.connect(self._mudou)
        self.assunto.textChanged.connect(lambda t: self.setWindowTitle(t or 'Nova Mensagem'))
        self.de.currentIndexChanged.connect(lambda *_: self._por_assinatura())
        self.auto = QTimer(self, interval=30000)
        self.auto.timeout.connect(lambda: self.modificado and self.salvar_rascunho(silencioso=True))
        self.auto.start()
        self.estilo()
        ABERTAS.append(self)
        (self.para if not para else self.corpo).setFocus()

    # ---------- montagem
    def _montar(self):
        raiz = QWidget()
        v = QVBoxLayout(raiz)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.barra = QWidget()
        self.barra.setObjectName('barra')
        self.barra.setAttribute(Qt.WA_StyledBackground, True)
        self.barra.setFixedHeight(46)
        hb = QHBoxLayout(self.barra)
        hb.setContentsMargins(12, 6, 12, 6)
        hb.setSpacing(2)
        self.b_enviar = Botao('enviar', 'Enviar (⇧⌘D)', self.enviar, tam=(36, 28))
        self.b_depois = QToolButton()
        self.b_depois.setObjectName('depois')
        self.b_depois.setToolTip('Enviar Depois')
        self.b_depois.setFixedSize(16, 28)
        self.b_depois.setPopupMode(QToolButton.InstantPopup)
        self.b_depois.setMenu(self._menu_depois())
        hb.addWidget(self.b_enviar)
        hb.addWidget(self.b_depois)
        hb.addStretch(1)
        self.b_anexar = Botao('clipe', 'Anexar Arquivos (⇧⌘A)', self.escolher_anexos)
        self.b_formato = Botao('Aa', 'Mostrar Barra de Formatação', self.alternar_formato)
        self.b_cab = Botao('cabecalhos', 'Campos do Cabeçalho')
        self.b_cab.setPopupMode(QToolButton.InstantPopup)
        mc = QMenu(self)
        self.a_cc = mc.addAction('Campo Cc', lambda: self.mostrar_campo('cc'))
        self.a_cco = mc.addAction('Campo Cco', lambda: self.mostrar_campo('cco'))
        self.a_resp = mc.addAction('Campo Responder a', lambda: self.mostrar_campo('responder_a'))
        for a in (self.a_cc, self.a_cco, self.a_resp):
            a.setCheckable(True)
        self.b_cab.setMenu(mc)
        for b in (self.b_anexar, self.b_formato, self.b_cab):
            hb.addWidget(b)
        v.addWidget(self.barra)
        # barra de formatação (oculta, como no Mail até clicar em Aa)
        self.fmt = QWidget()
        self.fmt.setObjectName('fmt')
        self.fmt.setAttribute(Qt.WA_StyledBackground, True)
        hf = QHBoxLayout(self.fmt)
        hf.setContentsMargins(12, 4, 12, 4)
        hf.setSpacing(4)
        self.tam = QComboBox()
        for t in (10, 12, 13, 14, 16, 18, 24, 36):
            self.tam.addItem(str(t), t)
        self.tam.setCurrentText('13')
        self.tam.activated.connect(lambda i: self._fmt('tamanho', self.tam.itemData(i)))
        hf.addWidget(self.tam)
        for chave, txt, dica in (('negrito', 'B', 'Negrito (⌘B)'), ('italico', 'I', 'Itálico (⌘I)'),
                                 ('sublinhado', 'U', 'Sublinhado (⌘U)'), ('tachado', 'S', 'Tachado')):
            b = QToolButton()
            b.setText(txt)
            b.setToolTip(dica)
            f = fonte(14, QFont.Bold if chave == 'negrito' else QFont.Normal)
            f.setItalic(chave == 'italico')
            f.setUnderline(chave == 'sublinhado')
            f.setStrikeOut(chave == 'tachado')
            b.setFont(f)
            b.setFixedSize(28, 24)
            b.clicked.connect(lambda _=False, c=chave: self._fmt(c))
            hf.addWidget(b)
        for chave, txt, dica in (('marcadores', 'lista', 'Lista com Marcadores'),
                                 ('numerada', 'numerada', 'Lista Numerada'), ('link', 'link', 'Adicionar Link (⌘K)')):
            b = QToolButton()
            b.setIcon(simbolo(txt, cores()['icone'], 16))
            b.setToolTip(dica)
            b.setFixedSize(32, 24)
            b.clicked.connect(lambda _=False, c=chave: self._fmt(c))
            hf.addWidget(b)
        hf.addStretch(1)
        self.fmt.hide()
        v.addWidget(self.fmt)
        # campos do cabeçalho
        self.campos = {}
        banco = getattr(self.ctl, 'banco', None)
        self.para, self.cc, self.cco, self.responder_a = (CampoEnderecos(banco) for _ in range(4))
        self.assunto = QLineEdit()
        self.assunto.setFrame(False)
        self.de = QComboBox()
        self.de.setObjectName('de')
        self.assinatura = QComboBox()
        self.assinatura.setObjectName('de')
        self.assinatura.addItems(['Nenhuma', 'Padrão'])
        self.assinatura.setCurrentIndex(1)
        self.assinatura.currentIndexChanged.connect(lambda *_: self._por_assinatura())
        linhas = [('para', 'Para:', self.para), ('cc', 'Cc:', self.cc), ('cco', 'Cco:', self.cco),
                  ('responder_a', 'Responder a:', self.responder_a), ('assunto', 'Assunto:', self.assunto)]
        for chave, rot, w in linhas:
            self.campos[chave] = self._linha(rot, w)
            v.addWidget(self.campos[chave])
        de = QWidget()
        hd = QHBoxLayout(de)
        hd.setContentsMargins(16, 2, 16, 2)
        l = QLabel('De:')
        l.setObjectName('rotulo')
        l.setFixedWidth(86)
        l.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        hd.addWidget(l)
        hd.addWidget(self.de, 1)
        la = QLabel('Assinatura:')
        la.setObjectName('rotulo')
        hd.addWidget(la)
        hd.addWidget(self.assinatura)
        de.setObjectName('campo')
        de.setAttribute(Qt.WA_StyledBackground, True)
        self.campos['de'] = de
        v.addWidget(de)
        self.cc.hide()
        for k in ('cco', 'responder_a'):
            self.campos[k].hide()
        self.campos['cc'].show()
        self.corpo = Corpo()
        self.corpo.soltou.connect(lambda arqs: [self.anexar(a) for a in arqs])
        v.addWidget(self.corpo, 1)
        self.lista_anexos = QListWidget()
        self.lista_anexos.setObjectName('anexos')
        self.lista_anexos.setFlow(QListWidget.LeftToRight)
        self.lista_anexos.setWrapping(True)
        self.lista_anexos.setFixedHeight(64)
        self.lista_anexos.setSpacing(4)
        self.lista_anexos.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lista_anexos.customContextMenuRequested.connect(self._menu_anexo)
        self.lista_anexos.hide()
        v.addWidget(self.lista_anexos)
        self.setCentralWidget(raiz)
        self.cc.show()
        self._acoes()

    def _linha(self, rotulo, w):
        c = QWidget()
        c.setObjectName('campo')
        c.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(c)
        h.setContentsMargins(16, 4, 16, 4)
        l = QLabel(rotulo)
        l.setObjectName('rotulo')
        l.setFixedWidth(86)
        l.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        h.addWidget(l)
        h.addWidget(w, 1)
        c.setFixedHeight(32)
        return c

    def _acoes(self):
        b = self.menuBar()
        m = b.addMenu('Arquivo')

        def acao(menu, nome, tecla, f):
            a = QAction(nome, self)
            if tecla:
                a.setShortcut(QKeySequence(tecla))
            a.triggered.connect(lambda *_: f())
            menu.addAction(a)
            return a
        acao(m, 'Nova Mensagem', 'Ctrl+N', lambda: self.ctl.nova_mensagem())
        acao(m, 'Fechar', 'Ctrl+W', self.close)
        acao(m, 'Salvar', 'Ctrl+S', self.salvar_rascunho)
        m.addSeparator()
        acao(m, 'Anexar Arquivos…', 'Ctrl+Shift+A', self.escolher_anexos)
        m = b.addMenu('Editar')
        acao(m, 'Desfazer', 'Ctrl+Z', self.corpo.undo)
        acao(m, 'Refazer', 'Ctrl+Shift+Z', self.corpo.redo)
        m.addSeparator()
        acao(m, 'Adicionar Link…', 'Ctrl+K', lambda: self._fmt('link'))
        m = b.addMenu('Visualizar')
        acao(m, 'Campo de Endereço Cc', 'Ctrl+Alt+C', lambda: self.mostrar_campo('cc'))
        acao(m, 'Campo de Endereço Cco', 'Ctrl+Alt+B', lambda: self.mostrar_campo('cco'))
        acao(m, 'Campo Responder a', 'Ctrl+Alt+R', lambda: self.mostrar_campo('responder_a'))
        m.addSeparator()
        acao(m, 'Mostrar Barra de Formatação', 'Ctrl+Alt+F', self.alternar_formato)
        m = b.addMenu('Mensagem')
        acao(m, 'Enviar', 'Ctrl+Shift+D', self.enviar)
        dep = m.addMenu('Enviar Depois')
        for a in self._menu_depois().actions():
            dep.addAction(a)
        m = b.addMenu('Formatar')
        acao(m, 'Negrito', 'Ctrl+B', lambda: self._fmt('negrito'))
        acao(m, 'Itálico', 'Ctrl+I', lambda: self._fmt('italico'))
        acao(m, 'Sublinhado', 'Ctrl+U', lambda: self._fmt('sublinhado'))
        m.addSeparator()
        acao(m, 'Lista com Marcadores', 'Ctrl+Alt+7', lambda: self._fmt('marcadores'))
        acao(m, 'Lista Numerada', 'Ctrl+Alt+8', lambda: self._fmt('numerada'))
        m.addSeparator()
        self.a_simples = acao(m, 'Converter em Texto Simples', 'Ctrl+Shift+T', self.alternar_simples)

    def _menu_depois(self):
        m = QMenu(self)
        agora = datetime.now()
        hoje21 = agora.replace(hour=21, minute=0, second=0, microsecond=0)
        amanha8 = (agora + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        if hoje21 > agora + timedelta(minutes=10):
            m.addAction('Enviar Hoje às 21:00', lambda: self.enviar_depois(hoje21.timestamp()))
        m.addAction('Enviar Amanhã às 8:00', lambda: self.enviar_depois(amanha8.timestamp()))
        m.addSeparator()
        m.addAction('Enviar Depois…', self._depois_escolher)
        return m

    def _depois_escolher(self):
        d = EscolherData(self)
        if d.exec_():
            self.enviar_depois(d.quando.dateTime().toSecsSinceEpoch())

    def estilo(self):
        c = cores()
        self.setStyleSheet(f"""
            QMainWindow {{ background: {css(c['papel'])}; }}
            QWidget#barra {{ background: {css(c['barra'])}; border-bottom: 1px solid {css(c['linha'])}; }}
            QWidget#fmt {{ background: {css(c['barra'])}; border-bottom: 1px solid {css(c['linha'])}; }}
            QWidget#campo {{ background: {css(c['papel'])}; border-bottom: 1px solid {css(c['linha'])}; }}
            QLabel#rotulo {{ color: {css(c['sub'])}; font-size: 13px; }}
            QLineEdit {{ background: transparent; border: none; color: {css(c['texto'])}; font-size: 13px; }}
            QComboBox#de {{ border: none; background: transparent; color: {css(c['texto'])}; font-size: 13px; }}
            QTextEdit {{ background: {css(c['papel'])}; color: {css(c['texto'])}; border: none; padding: 10px 14px;
                font-size: 13px; }}
            QListWidget#anexos {{ background: {css(c['cartao'])}; border: none; border-top: 1px solid
                {css(c['linha'])}; color: {css(c['texto'])}; }}
            QToolButton {{ border: none; border-radius: 6px; color: {css(c['texto'])}; }}
            QToolButton:hover {{ background: {css(c['campo'])}; }}
            QToolButton::menu-indicator {{ image: none; width: 0; }}
        """)
        for b in self.barra.findChildren(Botao):
            b.pintar()
        self.b_enviar.setIcon(simbolo('enviar', AZUL if self.para.text().strip() else c['fraco'], 18))
        self.b_depois.setIcon(simbolo('seta_baixo', c['icone'], 12))

    # ---------- campos
    def mostrar_campo(self, chave, mostrar=None):
        w = self.campos[chave]
        vis = (not w.isVisible()) if mostrar is None else mostrar
        w.setVisible(vis)
        {'cc': self.a_cc, 'cco': self.a_cco, 'responder_a': self.a_resp}[chave].setChecked(vis)
        if vis:
            {'cc': self.cc, 'cco': self.cco, 'responder_a': self.responder_a}[chave].setFocus()

    def _mudou(self, *_):
        self.modificado = True
        self.b_enviar.setIcon(simbolo('enviar', AZUL if self.para.text().strip() else cores()['fraco'], 18))

    def conta(self):
        cid = self.de.currentData()
        return next((c for c in self.ctl.contas() if c['id'] == cid), None)

    def _por_assinatura(self):
        """Troca a assinatura no fim do texto (a da conta escolhida, ou nenhuma)."""
        c = self.conta()
        nova = (c or {}).get('assinatura', '') if self.assinatura.currentIndex() == 1 else ''
        texto = self.corpo.toPlainText()
        bloco_ant = f'\n\n{self._assinatura_atual}' if self._assinatura_atual else ''
        bloco = f'\n\n{nova}' if nova else ''
        ja = self.corpo.document().isModified()
        if bloco_ant and bloco_ant in texto:
            i = texto.find(bloco_ant)
            cur = QTextCursor(self.corpo.document())
            cur.setPosition(i)
            cur.setPosition(i + len(bloco_ant), QTextCursor.KeepAnchor)
            cur.insertText(bloco)
        elif bloco:
            # antes da citação de uma resposta (como o Mail), senão no fim
            marca = texto.find('\n\nEm ')
            marca2 = texto.find('\n\nInício da mensagem encaminhada')
            pos = min([x for x in (marca, marca2) if x >= 0], default=len(texto))
            cur = QTextCursor(self.corpo.document())
            cur.setPosition(pos)
            cur.insertText(bloco)
        self._assinatura_atual = nova
        self.corpo.document().setModified(ja)

    # ---------- formatação
    def alternar_formato(self):
        self.fmt.setVisible(not self.fmt.isVisible() and self.corpo.acceptRichText())

    def alternar_simples(self):
        if self.corpo.acceptRichText():
            t = self.corpo.toPlainText()
            self.corpo.setAcceptRichText(False)
            self.corpo.setPlainText(t)
            self.fmt.hide()
            self.a_simples.setText('Converter em Texto Formatado')
        else:
            self.corpo.setAcceptRichText(True)
            self.a_simples.setText('Converter em Texto Simples')
        self.modificado = True

    def _fmt(self, k, valor=None):
        if not self.corpo.acceptRichText():
            return
        cf = self.corpo.currentCharFormat()
        f = QTextCharFormat()
        if k == 'negrito':
            f.setFontWeight(QFont.Normal if cf.fontWeight() > QFont.Normal else QFont.Bold)
        elif k == 'italico':
            f.setFontItalic(not cf.fontItalic())
        elif k == 'sublinhado':
            f.setFontUnderline(not cf.fontUnderline())
        elif k == 'tachado':
            f.setFontStrikeOut(not cf.fontStrikeOut())
        elif k == 'tamanho':
            f.setFontPointSize(valor * 0.75)
        elif k in ('marcadores', 'numerada'):
            c = self.corpo.textCursor()
            lst = c.currentList()
            if lst:
                bf = c.blockFormat()
                bf.setIndent(0)
                lst.remove(c.block())
                c.setBlockFormat(bf)
            else:
                c.createList(QTextListFormat.ListDisc if k == 'marcadores' else QTextListFormat.ListDecimal)
            return
        elif k == 'link':
            from PyQt5.QtWidgets import QInputDialog
            url, ok = QInputDialog.getText(self, 'Adicionar Link', 'Endereço (URL):', text='https://')
            if not ok or not url.strip() or url.strip() == 'https://':
                return
            url = url.strip()
            if ':' not in url:
                url = 'https://' + url
            c = self.corpo.textCursor()
            txt = c.selectedText() or url
            f.setAnchor(True)
            f.setAnchorHref(url)
            f.setForeground(AZUL)
            f.setFontUnderline(True)
            c.insertText(txt, f)
            c.setCharFormat(QTextCharFormat())
            return
        self.corpo.mergeCurrentCharFormat(f)
        self.modificado = True

    # ---------- anexos
    def escolher_anexos(self):
        arqs, _ = QFileDialog.getOpenFileNames(self, 'Anexar Arquivos', os.path.expanduser('~'))
        for a in arqs:
            self.anexar(a)

    def anexar(self, a):
        if isinstance(a, str):
            try:
                with open(a, 'rb') as f:
                    dados = f.read()
            except OSError:
                QMessageBox.warning(self, 'Anexar', f'Não foi possível ler “{os.path.basename(a)}”.')
                return
            import mimetypes
            a = (os.path.basename(a), mimetypes.guess_type(a)[0] or 'application/octet-stream', dados)
        self.anexos.append(tuple(a))
        it = QListWidgetItem(simbolo('documento', cores()['icone'], 24), f'{a[0]}\n{tamanho_legivel(len(a[2]))}')
        it.setSizeHint(QSize(190, 44))
        self.lista_anexos.addItem(it)
        self.lista_anexos.show()
        self.modificado = True

    def _menu_anexo(self, pos):
        it = self.lista_anexos.itemAt(pos)
        if not it:
            return
        m = QMenu(self)
        m.addAction('Remover Anexo', lambda: self.remover_anexo(self.lista_anexos.row(it)))
        m.exec_(self.lista_anexos.mapToGlobal(pos))

    def remover_anexo(self, i):
        del self.anexos[i]
        self.lista_anexos.takeItem(i)
        self.lista_anexos.setVisible(bool(self.anexos))
        self.modificado = True

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile() and os.path.isfile(u.toLocalFile()):
                self.anexar(u.toLocalFile())
        e.acceptProposedAction()

    # ---------- montar, enviar, rascunho
    def mensagem(self):
        c = self.conta()
        if not c:
            return None
        de = [(c.get('nome') or '', c['email'])]
        rico = self.corpo.acceptRichText() and self._tem_formatacao()
        html = self.corpo.toHtml() if rico else None
        return mime.montar(de, self.para.text(), self.assunto.text(), self.corpo.toPlainText(), html=html,
                           cc=self.cc.text(), cco=self.cco.text(), anexos=self.anexos,
                           responder_a=self.responder_a.text() or None, em_resposta=self.em_resposta,
                           referencias=self.referencias)

    def _tem_formatacao(self):
        d = self.corpo.document()
        b = d.begin()
        while b.isValid():
            if b.textList():
                return True
            it = b.begin()
            while not it.atEnd():
                f = it.fragment().charFormat()
                if f.fontWeight() > QFont.Normal or f.fontItalic() or f.fontUnderline() or f.isAnchor() or \
                        f.fontStrikeOut() or f.hasProperty(QTextCharFormat.FontPointSize):
                    return True
                it += 1
            b = b.next()
        return False

    def _validar(self):
        dest = self.para.lista() + self.cc.lista() + self.cco.lista()
        if not dest:
            QMessageBox.warning(self, 'Nova Mensagem', 'Esta mensagem não tem destinatários.\n\n'
                                'Digite pelo menos um endereço no campo Para, Cc ou Cco.')
            return False
        ruins = self.para.invalidos() + self.cc.invalidos() + self.cco.invalidos()
        if ruins:
            QMessageBox.warning(self, 'Nova Mensagem', f'O endereço “{ruins[0]}” não parece um endereço de e-mail '
                                'válido.\n\nVerifique e tente de novo.')
            return False
        if not self.assunto.text().strip() and not getattr(self, 'sem_perguntar_assunto', False):
            r = QMessageBox.question(self, 'Nova Mensagem', 'Esta mensagem não tem assunto.\n\n'
                                     'Deseja enviá-la mesmo assim?', QMessageBox.Cancel | QMessageBox.Yes,
                                     QMessageBox.Yes)
            if r != QMessageBox.Yes:
                return False
        return True

    def enviar(self):
        if self.enviando or not self._validar():
            return
        msg = self.mensagem()
        if not msg:
            QMessageBox.warning(self, 'Nova Mensagem', 'Adicione uma conta de e-mail antes de enviar.')
            return
        self.enviando = True
        self.setEnabled(False)
        self.setWindowTitle('Enviando…')
        conta = self.conta()
        self.ctl.banco.usar_enderecos(self.para.lista() + self.cc.lista() + self.cco.lista())
        rasc = self.rascunho_id

        def fim(res, erro):
            self.enviando = False
            if erro:
                self.setEnabled(True)
                self.setWindowTitle(self.assunto.text() or 'Nova Mensagem')
                QMessageBox.warning(self, 'Não foi possível enviar a mensagem', erro)
                return
            if rasc:
                self.ctl.pedir(conta['id'], 'apagar_de_vez', [rasc])
            self.fechar_sem_perguntar = True
            self.close()
        self.ctl.pedir(conta['id'], 'enviar', msg, ao_fim=fim)

    def enviar_depois(self, quando):
        if not self._validar():
            return
        msg = self.mensagem()
        if not msg:
            return
        conta = self.conta()
        self.ctl.banco.usar_enderecos(self.para.lista() + self.cc.lista() + self.cco.lista())
        self.ctl.banco.agendar(conta['id'], float(quando), msg.as_bytes(), self.assunto.text(), self.para.text())
        if self.rascunho_id:
            self.ctl.pedir(conta['id'], 'apagar_de_vez', [self.rascunho_id])
        self.ctl.agendadas_mudaram()
        self.fechar_sem_perguntar = True
        self.close()

    def salvar_rascunho(self, silencioso=False, depois=None):
        msg = self.mensagem()
        if not msg:
            return
        conta = self.conta()
        bruto = mime.sem_cco(msg) if not self.cco.text().strip() else msg.as_bytes()
        anterior = self.rascunho_id
        self.modificado = False

        def fim(res, erro):
            if erro:
                self.modificado = True
                if not silencioso:
                    QMessageBox.warning(self, 'Rascunho', f'Não foi possível salvar o rascunho: {erro}')
            elif res:
                self.rascunho_id = res
            if depois:
                depois()
        self.ctl.pedir(conta['id'], 'salvar_rascunho', bruto, anterior, ao_fim=fim)

    def closeEvent(self, e):
        if self.enviando:
            e.ignore()
            return
        if not self.fechar_sem_perguntar and (self.modificado or self.corpo.document().isModified()) and \
                (self.para.text().strip() or self.assunto.text().strip() or self.corpo.toPlainText().strip()):
            r = QMessageBox(QMessageBox.Question, 'Nova Mensagem', 'Deseja salvar esta mensagem como rascunho?',
                            parent=self)
            r.setInformativeText('Você pode editá-la e enviá-la mais tarde, a partir da caixa Rascunhos.')
            apagar = r.addButton('Apagar', QMessageBox.DestructiveRole)
            r.addButton('Cancelar', QMessageBox.RejectRole)
            salvar = r.addButton('Salvar', QMessageBox.AcceptRole)
            r.setDefaultButton(salvar)
            r.exec_()
            if r.clickedButton() is salvar:
                self.salvar_rascunho()
            elif r.clickedButton() is apagar:
                if self.rascunho_id and self.conta():
                    self.ctl.pedir(self.conta()['id'], 'apagar_de_vez', [self.rascunho_id])
            else:
                e.ignore()
                return
        self.auto.stop()
        if self in ABERTAS:
            ABERTAS.remove(self)
        e.accept()
