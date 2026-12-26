#!/usr/bin/env python3
"""Correio: o app Mail do macOS (Sequoia) para o Pomar OS. Contas IMAP/SMTP (iCloud, Google, Outlook.com, Yahoo! e
Outra Conta de Mail…), senhas só no chaveiro do sistema (Secret Service / KWallet). Outlook.com e Google entram
pelo navegador (OAuth2 com PKCE, oauth.py): só o refresh token vai para o chaveiro.

- Barra lateral: Favoritos (Caixa de Entrada unificada com cada conta embaixo, VIPs, Sinalizadas, Rascunhos,
  Enviadas, Lembrar-me, Enviar Depois), Caixas Inteligentes e as caixas de cada conta, com as não lidas.
- Lista: remetente, assunto, prévia de 2 linhas, data, ponto azul de não lida, estrela de VIP, bandeiras coloridas,
  clipe de anexo e conversas agrupadas (com o número de mensagens). Filtro "Somente Não Lidas". Categorias
  opcionais (Principal, Transações, Atualizações, Promoções). Deslizar com dois dedos numa linha: para a esquerda
  apaga (ou sinaliza, se curto), para a direita marca como lida/não lida.
- Mensagem: a conversa inteira em cartões, conteúdo remoto bloqueado ("Carregar Conteúdo Remoto"), "Mostrar Mais"
  para o texto citado, anexos em cartões (Olhada Rápida, Abrir, Salvar Anexo…).
- Barra: Obter Mensagens, Nova Mensagem (⌘N), Arquivar (⌃⌘A), Apagar (⌘⌫), Lixo Eletrônico (⇧⌘J), Responder (⌘R),
  Responder a Todos (⇧⌘R), Encaminhar (⇧⌘F), Sinalizar (⇧⌘L, com cores) e Buscar (⌥⌘F) com sugestões (De:,
  Assunto:).
- IMAP IDLE na Caixa de Entrada (chega na hora), notificações (org.freedesktop.Notifications, enquanto o app está
  aberto, como no Mail), número de não lidas na Dock (Unity LauncherEntry, que o plank mostra),
  Lembrar-me, Enviar Depois (enquanto o app está aberto) e mailto: (macbook-correio mailto:...).
- Uma instância só (QLocalServer); cache em ~/.local/share/pomar/correio (SQLite + FTS5).
"""
import json
import os
import sys
import time
import traceback

AQUI = os.path.dirname(os.path.abspath(__file__))
# os módulos ao lado deste arquivo vêm primeiro (rodando do repositório, não pega os instalados por engano)
for _p in reversed((AQUI, '/usr/local/share/pomar/correio', os.path.join(AQUI, '..', 'comum'))):
    if _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)

try:
    import marca
except ImportError:
    marca = None
try:
    import som                        # comum/som.py: sons do sistema (Ajustes ▸ Som)
except ImportError:
    som = None
try:
    import macmenu
except ImportError:
    macmenu = None

from PyQt5.QtCore import (QEvent, QFileSystemWatcher, QMetaType, QObject, QPoint, QPointF, QRectF, QSize, QTimer,  # noqa
                          QUrl, QVariant, Qt, pyqtSignal)
from PyQt5.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics, QIcon, QKeySequence, QPainter,  # noqa: E402
                         QPainterPath, QPen)
from PyQt5.QtNetwork import QLocalServer, QLocalSocket   # noqa: E402
from PyQt5.QtWidgets import (QAbstractItemView, QAction, QApplication, QCheckBox, QFrame, QHBoxLayout,  # noqa
                             QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                             QPushButton, QSplitter, QStyle, QStyledItemDelegate, QTextBrowser, QToolButton,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QActionGroup)

try:
    from PyQt5.QtDBus import QDBusMessage
except ImportError:
    QDBusMessage = None
from PyQt5.QtCore import pyqtSlot   # noqa: E402

import ajustes as A        # noqa: E402
import chaveiro            # noqa: E402
import compor as C         # noqa: E402
import editor_regras as ER  # noqa: E402
import mime                # noqa: E402
import motor               # noqa: E402
import oauth               # noqa: E402
import regras as R         # noqa: E402
from banco import Banco, dir_dados, flags_set   # noqa: E402
from leitor import Fundo, Leitor, data_lista, trocar_conteudo    # noqa: E402
from visual import (AZUL, APARENCIA, CATEGORIAS, CFG_DIR, Botao, cores, css, fonte, glifo, paleta,  # noqa: E402
                    simbolo, tema_escuro)

__version__ = '1.0.0'
APP_ID = 'macbook-correio'
CONFIG = os.path.join(CFG_DIR, 'macbook-correio.json')
NOTIF = 'org.freedesktop.Notifications'
NOTIF_CAMINHO = '/org/freedesktop/Notifications'
NOMES_ESPECIAIS = {'inbox': 'Caixa de Entrada', 'sent': 'Enviadas', 'drafts': 'Rascunhos', 'trash': 'Lixo',
                   'junk': 'Lixo Eletrônico', 'archive': 'Arquivo', 'all': 'Todos os E-mails'}
ICONES = {'inbox': 'caixa_entrada', 'sent': 'enviadas', 'drafts': 'rascunhos', 'trash': 'lixo', 'junk': 'spam',
          'archive': 'arquivar', 'all': 'arquivar'}
ORDEM_ESPECIAL = ['inbox', 'drafts', 'sent', 'junk', 'trash', 'archive', 'all']
FAVORITOS = [('inbox', 'Caixa de Entrada', 'caixa_entrada'), ('vips', 'VIPs', 'estrela'),
             ('sinalizadas', 'Sinalizadas', 'bandeira'), ('drafts', 'Rascunhos', 'rascunhos'),
             ('sent', 'Enviadas', 'enviadas')]


def nome_app():
    return marca.nome('mail', 'Correio') if marca else 'Correio'


def servidor():
    return os.environ.get('MACBOOK_CORREIO_SERVIDOR') or f'{APP_ID}-{os.getuid()}'


# ---------------------------------------------------------------- controle (contas, trabalhadores, avisos)

class Controle(QObject):
    """O que não é janela: configuração (sem senhas), banco, um trabalhador e um IDLE por conta, notificações,
    o número na Dock, Enviar Depois e Lembrar-me."""
    retorno = pyqtSignal(str, str, object, object, object, object)
    mudou = pyqtSignal(str)                 # conta (ou '') — a lista precisa ser refeita
    estado = pyqtSignal(str)
    progresso = pyqtSignal(str)             # da linha do trabalhador: chegaram caixas/mensagens (sincronização longa)
    andamento = pyqtSignal(int, int, int)   # da linha do trabalhador: pedido, feitas, total (operações longas)

    def __init__(self, banco=None, cfg_arq=None, rede=True):
        super().__init__()
        self.cfg_arq = cfg_arq or CONFIG
        self.cfg = self._ler_cfg()
        # regras (regras.py): ~/.config/macbook-correio/regras.json; a lista é sempre trocada inteira (os
        # trabalhadores leem a que estiver valendo, sem trava)
        self.regras_arq = R.caminho(self.cfg_arq)
        self.regras = R.ler(self.regras_arq)
        self.andares = {}
        oauth.instalar()                    # tokens OAuth2 (Microsoft, Google) para o motor, renovados sozinhos
        self.banco = banco or Banco()
        self.rede = rede
        self.trabalhadores, self.idles = {}, {}
        self.previas = {}                   # um trabalhador leve por conta só para as prévias (não espera a sincronização)
        self.pendentes, self.n = {}, 0
        self.notificadas = {}
        self.janela = None
        self.ultima = {}
        self.retorno.connect(self._chegou)
        self.progresso.connect(self._progresso)
        self.andamento.connect(lambda tk, f, t: (self.andares.get(tk) or (lambda *_: None))(f, t))
        self._progresso_t = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sincronizar_tudo)
        self.timer_agenda = QTimer(self, interval=30000)
        self.timer_agenda.timeout.connect(self.verificar_agendas)
        self.timer_agenda.start()
        self.ajustes_mudaram()
        self.bus = None

    # ---------- configuração
    def _ler_cfg(self):
        try:
            with open(self.cfg_arq, encoding='utf-8') as f:
                d = json.load(f)
                return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def gravar_cfg(self):
        try:
            os.makedirs(os.path.dirname(self.cfg_arq), exist_ok=True)
            tmp = self.cfg_arq + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=1)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.cfg_arq)
        except OSError:
            pass

    def contas(self):
        return self.cfg.setdefault('contas', [])

    def gravar_regras(self, lst):
        self.regras = [dict(r) for r in lst]
        try:
            R.gravar(self.regras_arq, self.regras)
        except OSError as e:
            self.aviso(f'Não foi possível gravar as regras ({type(e).__name__}).')

    def conta(self, cid):
        return next((c for c in self.contas() if c['id'] == cid), None)

    def meus_enderecos(self):
        return [c['email'].lower() for c in self.contas()]

    def e_vip(self, email_):
        return (email_ or '').lower() in {v.lower() for v in self.cfg.get('vips', [])}

    def alternar_vip(self, email_):
        v = [x for x in self.cfg.get('vips', []) if x.lower() != email_.lower()]
        if len(v) == len(self.cfg.get('vips', [])):
            v.append(email_.lower())
        self.cfg['vips'] = v
        self.gravar_cfg()
        self.mudou.emit('')

    def ajustes_mudaram(self):
        s = self.cfg.get('intervalo', 0)
        self.timer.stop()
        if s == 0:
            self.timer.start(10 * 60 * 1000)     # com IDLE, uma volta completa a cada 10 min
        elif s > 0:
            self.timer.start(s * 1000)
        if self.janela:
            self.janela.ajustes_mudaram()

    # ---------- contas
    def adicionar_conta(self, pai=None):
        d = A.AdicionarConta(pai or self.janela)
        if d.exec_() and d.conta:
            self.contas().append(d.conta)
            self.gravar_cfg()
            self.iniciar_conta(d.conta)
            self.sincronizar(d.conta['id'])
            self.mudou.emit('')
            return d.conta
        return None

    def remover_conta(self, cid):
        for d in (self.trabalhadores, self.previas):
            t = d.pop(cid, None)
            if t:
                t.parar()
        i = self.idles.pop(cid, None)
        if i:
            i.parar()
        oauth.esquecer(cid)
        try:
            chaveiro.apagar(cid)            # senha e refresh token
        except chaveiro.SemChaveiro:
            pass
        self.cfg['contas'] = [c for c in self.contas() if c['id'] != cid]
        self.gravar_cfg()
        self.banco.apagar_conta(cid)
        self.mudou.emit('')

    def iniciar_conta(self, conta):
        if conta['id'] in self.trabalhadores:
            return
        t = motor.Trabalhador(conta, self.banco.caminho, self.retorno.emit, regras=lambda: self.regras)
        t.start()
        self.trabalhadores[conta['id']] = t
        if self.rede and self.cfg.get('intervalo', 0) == 0:
            i = motor.Idle(conta, lambda cid=conta['id']: self.idle_mudou(cid))
            i.start()
            self.idles[conta['id']] = i

    def iniciar(self):
        for c in self.contas():
            self.iniciar_conta(c)
        if self.cfg.get('intervalo', 0) != -1:
            self.sincronizar_tudo()

    def parar(self):
        """Fechando o app: os trabalhadores largam o que estão fazendo e a janela espera (até 3 s) que saiam, para
        nenhuma linha de execução falar com objetos do Qt que já foram apagados (era uma queda no ⌘Q durante a
        primeira sincronização de uma caixa grande)."""
        self._parado = True
        for i in self.idles.values():
            i.parar()
        ts = list(self.trabalhadores.values()) + list(self.previas.values())
        for t in ts:
            t.parar()
        fim = time.time() + 3
        for t in ts:
            t.join(max(0.0, fim - time.time()))

    def _avisar(self, cid):
        """Progresso da sincronização (chamado na linha do trabalhador)."""
        if getattr(self, '_parado', False):
            raise motor.Interrompido()
        try:
            self.progresso.emit(cid)
        except RuntimeError:          # o Controle do Qt já foi apagado
            raise motor.Interrompido()

    # ---------- pedidos
    def pedir(self, cid, nome, *args, ao_fim=None, **kw):
        if nome == 'preencher_previas':     # conexão própria: a primeira sincronização pode levar minutos
            c = self.conta(cid)
            if not c:
                return
            t = self.previas.get(cid)
            if not t:
                t = self.previas[cid] = motor.Trabalhador(c, self.banco.caminho, self.retorno.emit)
                t.start()
            self.n += 1
            if ao_fim:
                self.pendentes[self.n] = ao_fim
            t.pedir(nome, *args, token=self.n, **kw)
            return self.n
        t = self.trabalhadores.get(cid)
        if not t:
            c = self.conta(cid)
            if not c:
                if ao_fim:
                    ao_fim(None, 'Conta inexistente.')
                return
            self.iniciar_conta(c)
            t = self.trabalhadores[cid]
        self.n += 1
        if ao_fim:
            self.pendentes[self.n] = ao_fim
        t.pedir(nome, *args, token=self.n, **kw)
        return self.n

    def pedir_longo(self, cid, nome, *args, ao_andar=None, ao_fim=None, parar=None):
        """Pedido com andamento: ao_andar(feitas, total) volta na linha da janela; parar: threading.Event."""
        tk = self.n + 1

        def andou(feitas, total, tk=tk):
            if getattr(self, '_parado', False):
                raise motor.Interrompido()
            try:
                self.andamento.emit(tk, feitas, total)
            except RuntimeError:
                raise motor.Interrompido()
        if ao_andar:
            self.andares[tk] = ao_andar

        def fim(res, erro, tk=tk):
            self.andares.pop(tk, None)
            if ao_fim:
                ao_fim(res, erro)
        return self.pedir(cid, nome, *args, ao_fim=fim, avisar=andou, parar=parar)

    def _chegou(self, cid, nome, args, res, erro, token):
        f = self.pendentes.pop(token, None)
        if nome == 'sincronizar':
            self.ultima[cid] = time.time()
            if erro:
                self.estado.emit(f"{(self.conta(cid) or {}).get('descricao', '')}: {erro}")
            else:
                self.estado.emit('')
                self._novas(cid, res or [])
            self._som_sincronizou(cid, bool(res) and not erro)
        elif nome == 'enviar' and not erro and som is not None:
            som.tocar('message-sent-email')            # o "swoosh" do Mail
        if nome in ('sincronizar', 'marcar', 'mover', 'apagar', 'apagar_de_vez', 'arquivar', 'spam',
                    'salvar_rascunho', 'enviar', 'baixar_corpo', 'sincronizar_pastas', 'criar_pasta',
                    'apagar_pasta', 'renomear_pasta', 'aplicar_regras', 'esvaziar_pasta'):
            self.mudou.emit(cid)
            self.atualizar_dock()
        if erro and nome not in ('sincronizar',) and not f:
            self.aviso(erro)
        if f:
            try:
                f(res, erro)
            except Exception:
                traceback.print_exc()

    def sincronizar(self, cid, pastas=None):
        self.estado.emit('Verificando mensagens…')
        self.pedir(cid, 'sincronizar', pastas, avisar=lambda _nome, cid=cid: self._avisar(cid))

    def _progresso(self, cid):
        """Conta nova ou primeira sincronização: a barra lateral e a lista aparecem enquanto as mensagens chegam
        (no máximo uma vez por segundo), sem esperar a volta inteira nem reiniciar o app."""
        agora = time.time()
        if agora - self._progresso_t.get(cid, 0) >= 1.0:
            self._progresso_t[cid] = agora
            self.mudou.emit(cid)

    def sincronizar_tudo(self):
        for c in self.contas():
            self.sincronizar(c['id'])

    def obter_manual(self):
        """Obter Mensagens (⇧⌘N): como no Mail, sem nada novo toca o som de "nenhuma mensagem"."""
        self._manual = {c['id'] for c in self.contas()}
        self._manual_novas = False
        self.sincronizar_tudo()

    def _som_sincronizou(self, cid, novas):
        if som is None:
            return
        if novas and time.time() - getattr(self, '_som_t', 0) > 3:      # várias contas de uma vez: um som só
            self._som_t = time.time()
            som.tocar('message-new-email', notificacao=True)
        manual = getattr(self, '_manual', set())
        if cid in manual:
            manual.discard(cid)
            self._manual_novas = self._manual_novas or novas
            if not manual and not self._manual_novas:
                som.tocar('mail-no-new')

    def idle_mudou(self, cid):
        """Chamado na linha do IDLE: pede a sincronização só da Caixa de Entrada."""
        nome = self.banco.pasta_especial(cid, 'inbox') or 'INBOX'
        t = self.trabalhadores.get(cid)
        if t:
            self.n += 1
            t.pedir('sincronizar', [nome], token=self.n)

    def baixar_corpo(self, ident, ao_fim):
        m = self.banco.msg(ident)
        if m:
            self.pedir(m['conta'], 'baixar_corpo', ident, ao_fim=ao_fim)

    def aviso(self, texto):
        if self.janela and self.janela.isVisible():
            QMessageBox.warning(self.janela, nome_app(), texto)
        else:
            print('correio:', texto, file=sys.stderr)

    # ---------- operações em mensagens (agrupadas por conta)
    def operar(self, ids, op, *args, ao_fim=None):
        por = {}
        for i in ids:
            m = self.banco.msg(i)
            if m:
                por.setdefault(m['conta'], []).append(i)
        for cid, lst in por.items():
            self.pedir(cid, op, lst, *args, ao_fim=ao_fim)

    # ---------- notificações e Dock
    def _novas(self, cid, ids):
        modo = self.cfg.get('notificar', 'inbox')
        if modo == 'nenhuma' or not ids:
            return
        if self.janela and self.janela.isActiveWindow():
            return
        msgs = [m for m in (self.banco.msg(i) for i in ids) if m and '\\Seen' not in m['flags']]
        if modo == 'vips':
            msgs = [m for m in msgs if self.e_vip(m['de_email'])]
        for m in msgs[-3:]:
            self.notificar(m['de_nome'] or m['de_email'], (m['assunto'] or '') + ('\n' + m['previa'] if
                                                                                 m['previa'] else ''), m['id'])
        if len(msgs) > 3:
            self.notificar(nome_app(), f'{len(msgs)} mensagens novas', None)

    def notificar(self, titulo, corpo, ident=None):
        try:
            from PyQt5.QtDBus import QDBus, QDBusConnection, QDBusInterface, QDBusMessage
        except ImportError:
            return None
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return None
        if self.bus is None:
            self.bus = bus
            bus.connect(NOTIF, NOTIF_CAMINHO, NOTIF, 'ActionInvoked', self._acao_notificacao)

        def tip(v, t):
            q = QVariant(v)
            q.convert(t)
            return q
        i = QDBusInterface(NOTIF, NOTIF_CAMINHO, NOTIF, bus)
        r = i.callWithArgumentList(QDBus.Block, 'Notify', [
            nome_app(), tip(0, QMetaType.UInt), APP_ID, titulo, corpo[:300],
            tip(['default', 'Mostrar'], QMetaType.QStringList), {'desktop-entry': APP_ID, 'category': 'email.arrived'},
            tip(-1, QMetaType.Int)])
        if r.type() == QDBusMessage.ReplyMessage and r.arguments():
            nid = int(r.arguments()[0])
            if ident:
                self.notificadas[nid] = ident
            return nid
        return None

    if QDBusMessage is not None:
        @pyqtSlot(QDBusMessage)
        def _acao_notificacao(self, msg):
            a = msg.arguments()
            if len(a) >= 2 and int(a[0]) in self.notificadas and self.janela:
                self.janela.mostrar_mensagem(self.notificadas.pop(int(a[0])))

    def atualizar_dock(self):
        """Número de não lidas da Caixa de Entrada na Dock (o plank escuta o LauncherEntry do Unity)."""
        n = self.banco.nao_lidas('inbox')
        if getattr(self, '_dock', None) == n:
            return n
        self._dock = n
        try:
            import dbus
            bus = dbus.SessionBus()
            sinal = dbus.lowlevel.SignalMessage('/com/canonical/unity/launcherentry/' + str(abs(hash(APP_ID))),
                                                'com.canonical.Unity.LauncherEntry', 'Update')
            sinal.append(f'application://{APP_ID}.desktop', signature='s')
            sinal.append({'count': dbus.Int64(n), 'count-visible': dbus.Boolean(n > 0)}, signature='a{sv}')
            bus.send_message(sinal)
        except Exception:
            pass
        return n

    # ---------- Enviar Depois e Lembrar-me
    def agendadas_mudaram(self):
        self.mudou.emit('')

    def verificar_agendas(self, agora=None):
        import email
        import email.policy
        for a in self.banco.agendadas(vencidas=True, agora=agora):
            msg = email.message_from_bytes(a['bruto'], policy=email.policy.SMTP)
            self.banco.desagendar(a['id'])

            def fim(res, erro, a=a):
                if erro:      # volta para a fila, tenta de novo em 5 min
                    self.banco.agendar(a['conta'], time.time() + 300, a['bruto'], a['assunto'], a['para'])
                    self.estado.emit(f'Enviar Depois: {erro}')
                self.mudou.emit('')
            self.pedir(a['conta'], 'enviar', msg, ao_fim=fim)
        for msgid in self.banco.lembretes_vencidos(agora):
            if msgid in getattr(self, '_lembrados', set()):
                continue
            self._lembrados = getattr(self, '_lembrados', set()) | {msgid}
            r = self.banco.listar('msgid=?', (msgid,), 1)
            if r:
                self.notificar('Lembrar-me', f"{r[0]['de_nome'] or r[0]['de_email']}: {r[0]['assunto']}", r[0]['id'])
            self.mudou.emit('')

    # ---------- abrir janelas
    def nova_mensagem(self, para='', cc='', cco='', assunto='', corpo='', **kw):
        if not self.contas():
            if not self.adicionar_conta():
                return None
        cid = kw.pop('conta_id', None) or (self.janela.conta_atual() if self.janela else None)
        w = C.Compor(self, cid or self.contas()[0]['id'], para=para, cc=cc, cco=cco, assunto=assunto, corpo=corpo,
                     **kw)
        w.show()
        w.raise_()
        w.activateWindow()
        return w

    def tornar_padrao(self):
        from PyQt5.QtCore import QProcess
        QProcess.startDetached('xdg-mime', ['default', f'{APP_ID}.desktop', 'x-scheme-handler/mailto'])


# ---------------------------------------------------------------- barra lateral

class DelegadoLateral(QStyledItemDelegate):
    def __init__(self, arvore):
        super().__init__()
        self.arvore = arvore

    def sizeHint(self, op, idx):
        return QSize(200, 28 if idx.data(Qt.UserRole + 1) == 'secao' else 28)

    def paint(self, p, op, idx):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        r = QRectF(op.rect)
        tipo = idx.data(Qt.UserRole + 1)
        if tipo == 'secao':
            p.setPen(c['sub'])
            p.setFont(fonte(11, QFont.DemiBold))
            p.drawText(r.adjusted(2, 6, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, idx.data(Qt.DisplayRole))
            p.restore()
            return
        if op.state & QStyle.State_Selected:
            p.setPen(Qt.NoPen)
            p.setBrush(c['lateral_sel'])
            p.drawRoundedRect(QRectF(4, r.y() + 1, self.arvore.viewport().width() - 8, r.height() - 2), 6, 6)
        ic = idx.data(Qt.UserRole + 3) or 'pasta'
        cor_ic = AZUL
        if ic == 'estrela':
            cor_ic = c['sub']
        elif ic == 'bandeira':
            cor_ic = QColor('#ff9f0a')
        glifo(p, ic, QRectF(r.x() + 2, r.y() + 5, 18, 18), cor_ic)
        p.setPen(c['texto'])
        p.setFont(fonte(13))
        n = idx.data(Qt.UserRole + 2)
        txt_n = str(n) if n else ''
        fm = QFontMetrics(fonte(12))
        dir_ = fm.horizontalAdvance(txt_n) + 18 if txt_n else 10
        largura = self.arvore.viewport().width() - r.x() - 28 - dir_
        p.drawText(QRectF(r.x() + 28, r.y(), largura, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(idx.data(Qt.DisplayRole), Qt.ElideRight, int(largura)))
        if txt_n:
            p.setPen(c['sub'])
            p.setFont(fonte(12))
            p.drawText(QRectF(0, r.y(), self.arvore.viewport().width() - 14, r.height()),
                       Qt.AlignRight | Qt.AlignVCenter, txt_n)
        p.restore()


class Lateral(QTreeWidget):
    soltou = pyqtSignal(list, tuple)          # ids, destino

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setItemDelegate(DelegadoLateral(self))
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setExpandsOnDoubleClick(True)
        self.setAnimated(False)

    def drawBranches(self, p, rect, idx):
        """O triângulo do Mail (▸ fechada, ▾ aberta) só nas caixas com subpastas; nada de linhas da árvore."""
        if idx.data(Qt.UserRole + 1) == 'secao' or not self.model().hasChildren(idx):
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        lado = 7.0
        cx = rect.right() - self.indentation() / 2.0 + 1
        cy = rect.center().y() + 0.5
        path = QPainterPath()
        if self.isExpanded(idx):
            path.moveTo(cx - lado / 2, cy - lado / 4)
            path.lineTo(cx + lado / 2, cy - lado / 4)
            path.lineTo(cx, cy + lado / 3)
        else:
            path.moveTo(cx - lado / 4, cy - lado / 2)
            path.lineTo(cx + lado / 3, cy)
            path.lineTo(cx - lado / 4, cy + lado / 2)
        path.closeSubpath()
        p.fillPath(path, cores()['sub'])
        p.restore()

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if e.mimeData().hasFormat('application/x-pomar-correio') else e.ignore()

    def dragMoveEvent(self, e):
        it = self.itemAt(e.pos())
        if it and (it.data(0, Qt.UserRole) or ('',))[0] == 'pasta':
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        it = self.itemAt(e.pos())
        if it and e.mimeData().hasFormat('application/x-pomar-correio'):
            ids = json.loads(bytes(e.mimeData().data('application/x-pomar-correio')).decode())
            self.soltou.emit(ids, tuple(it.data(0, Qt.UserRole)))
            e.acceptProposedAction()


# ---------------------------------------------------------------- lista de mensagens

class DelegadoLista(QStyledItemDelegate):
    def __init__(self, janela):
        super().__init__()
        self.j = janela

    def linhas(self):
        return self.j.ctl.cfg.get('linhas_previa', 2)

    def sizeHint(self, op, idx):
        return QSize(300, 46 + 16 * self.linhas())

    def paint(self, p, op, idx):
        g = idx.data(Qt.UserRole)
        if not g:
            return
        m = g['msg']
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        r = QRectF(op.rect)
        sel = bool(op.state & QStyle.State_Selected)
        foco = self.j.lista.hasFocus()
        desloc = self.j.lista.deslizes.get(idx.row(), 0)
        if desloc:
            acao, cor, rot = self.j.lista.acao_deslize(desloc)
            p.fillRect(r, QColor(cor))
            p.setPen(QColor('#ffffff'))
            p.setFont(fonte(13, QFont.DemiBold))
            p.drawText(r.adjusted(18, 0, -18, 0), (Qt.AlignLeft if desloc > 0 else Qt.AlignRight) | Qt.AlignVCenter,
                       rot)
            p.translate(desloc, 0)
            p.fillRect(r, c['lista'])
        if sel:
            p.setPen(Qt.NoPen)
            p.setBrush(c['selfoco'] if foco else c['sel'])
            p.drawRoundedRect(r.adjusted(6, 1, -6, -1), 7, 7)
        else:
            prox = self.j.lista.item(idx.row() + 1)
            if prox and not prox.isSelected():
                p.setPen(QPen(c['linha'], 1))
                p.drawLine(QPointF(r.x() + 28, r.bottom()), QPointF(r.right() - 10, r.bottom()))
        branco = sel and foco
        cor_txt = QColor('#ffffff') if branco else c['texto']
        cor_sub = QColor(255, 255, 255, 210) if branco else c['sub']
        nao_lida = g['nao_lida']
        x0, dir_ = r.x() + 28, r.right() - 16
        # ponto azul / estrela VIP
        if self.j.ctl.e_vip(m['de_email']):
            glifo(p, 'estrela_cheia' if nao_lida else 'estrela', QRectF(r.x() + 9, r.y() + 11, 13, 13),
                  QColor('#ffffff') if branco else (AZUL if nao_lida else c['sub']))
        elif nao_lida:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#ffffff') if branco else AZUL)
            p.drawEllipse(QPointF(r.x() + 15.5, r.y() + 18), 4.5, 4.5)
        if g.get('lembrar'):
            glifo(p, 'lembrete', QRectF(r.x() + 9, r.y() + 32, 13, 13), QColor('#ffffff') if branco else
                  QColor('#ff9f0a'))
        # data, clipe, número da conversa
        p.setFont(fonte(12))
        dt = g.get('rotulo_data') or data_lista(m['data'])
        fm = QFontMetrics(p.font())
        wd = fm.horizontalAdvance(dt)
        p.setPen(cor_sub)
        p.drawText(QRectF(dir_ - wd, r.y() + 9, wd, 18), Qt.AlignRight | Qt.AlignVCenter, dt)
        lim = dir_ - wd - 6
        if g['anexo']:
            glifo(p, 'clipe', QRectF(lim - 13, r.y() + 11, 13, 13), cor_sub)
            lim -= 17
        if g['n'] > 1:
            t = str(g['n'])
            wn = QFontMetrics(fonte(11, QFont.DemiBold)).horizontalAdvance(t) + 10
            caixa = QRectF(lim - wn, r.y() + 10, wn, 16)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 60) if branco else c['campo'])
            p.drawRoundedRect(caixa, 4, 4)
            p.setPen(cor_sub)
            p.setFont(fonte(11, QFont.DemiBold))
            p.drawText(caixa, Qt.AlignCenter, t)
            lim -= wn + 6
        # remetente
        p.setPen(cor_txt)
        p.setFont(fonte(13, QFont.Bold))
        quem = g.get('quem') or m['de_nome'] or m['de_email'] or '(Sem Remetente)'
        p.drawText(QRectF(x0, r.y() + 8, lim - x0, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(quem, Qt.ElideRight, int(lim - x0)))
        # assunto + bandeira
        lim2 = dir_
        if g['cor'] is not None:
            cor = motor.CORES_BANDEIRA[g['cor']][2]
            glifo(p, 'bandeira_cheia', QRectF(dir_ - 13, r.y() + 29, 13, 13), QColor('#ffffff') if branco else
                  QColor(cor))
            lim2 -= 18
        p.setFont(fonte(13))
        p.setPen(cor_txt)
        p.drawText(QRectF(x0, r.y() + 26, lim2 - x0, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(m['assunto'] or '(Sem Assunto)', Qt.ElideRight, int(lim2 - x0)))
        # prévia
        n = self.linhas()
        if n:
            p.setFont(fonte(12))
            p.setPen(cor_sub)
            prev = m['previa'] or ('' if m['tem_corpo'] else ' ')
            rr = QRectF(x0, r.y() + 44, dir_ - x0, 16 * n)
            fm = QFontMetrics(p.font())
            texto = self._quebrar(prev, fm, int(dir_ - x0), n)
            p.drawText(rr, Qt.AlignLeft | Qt.AlignTop, texto)
        p.restore()

    @staticmethod
    def _quebrar(texto, fm, largura, n):
        palavras, linhas, atual = (texto or '').split(), [], ''
        for w in palavras:
            t = (atual + ' ' + w).strip()
            if fm.horizontalAdvance(t) <= largura:
                atual = t
            else:
                linhas.append(atual)
                atual = w
                if len(linhas) == n:
                    break
        if len(linhas) < n and atual:
            linhas.append(atual)
        if len(linhas) == n and palavras:
            ult = linhas[-1]
            resto = ' '.join(palavras)
            if not resto.endswith(ult):
                linhas[-1] = fm.elidedText(ult + ' …', Qt.ElideRight, largura)
        return '\n'.join(linhas[:n])


class ListaMsgs(QListWidget):
    """A lista do meio: arrasta mensagens para as caixas; deslizar com dois dedos faz a ação da linha."""
    deslizou = pyqtSignal(int, str)        # linha, ação

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.deslizes = {}
        self.fim_deslize = QTimer(self, singleShot=True, interval=220)
        self.fim_deslize.timeout.connect(self._soltar)
        self.acao_esquerda = 'apagar'

    def mimeData(self, itens):
        from PyQt5.QtCore import QMimeData
        m = QMimeData()
        ids = [i for it in itens for i in (it.data(Qt.UserRole) or {}).get('ids', [])]
        m.setData('application/x-pomar-correio', json.dumps(ids).encode())
        return m

    def mimeTypes(self):
        return ['application/x-pomar-correio']

    def acao_deslize(self, d):
        if d > 0:
            return 'lida', '#0a84ff', 'Lida / Não Lida'
        if d < -170:
            return (self.acao_esquerda, '#ff3b30', 'Lixo') if self.acao_esquerda == 'apagar' else \
                (self.acao_esquerda, '#af52de', 'Arquivar')
        return 'sinalizar', '#ff9f0a', 'Sinalizar'

    def wheelEvent(self, e):
        dx, dy = e.angleDelta().x(), e.angleDelta().y()
        px = e.pixelDelta().x()
        if dx and abs(dx) > abs(dy) * 1.5:
            it = self.itemAt(e.pos())
            if it is None:
                return
            row = self.row(it)
            passo = px if px else dx / 3
            self.deslizes = {row: max(-260, min(160, self.deslizes.get(row, 0) - passo))}
            self.viewport().update()
            self.fim_deslize.start()
            e.accept()
            return
        super().wheelEvent(e)

    def _soltar(self):
        for row, d in list(self.deslizes.items()):
            self.deslizes = {}
            self.viewport().update()
            if d > 70:
                self.deslizou.emit(row, 'lida')
            elif d < -170:
                self.deslizou.emit(row, self.acao_esquerda)
            elif d < -70:
                self.deslizou.emit(row, 'sinalizar')

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.viewport().update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.viewport().update()


class Sugestoes(QListWidget):
    """As sugestões da busca (Pessoas: De:, Assuntos: Assunto:, e "Mensagens contendo"), sob o campo."""
    escolheu = pyqtSignal(str)

    def __init__(self, campo):
        super().__init__(None)
        self.campo = campo
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.itemClicked.connect(self._clicou)

    def encher(self, texto, sug):
        self.clear()
        t = texto.strip()
        if not t:
            self.hide()
            return
        def titulo(s):
            it = QListWidgetItem(s)
            it.setFlags(Qt.NoItemFlags)
            it.setFont(fonte(11, QFont.DemiBold))
            self.addItem(it)
        titulo('Mensagens')
        it = QListWidgetItem(f'Mensagens contendo: {t}')
        it.setData(Qt.UserRole, t)
        self.addItem(it)
        if sug['pessoas']:
            titulo('Pessoas')
            for n, e in sug['pessoas']:
                it = QListWidgetItem(f'De: {n} <{e}>' if n else f'De: {e}')
                it.setData(Qt.UserRole, f'de:"{e}"')
                self.addItem(it)
        titulo('Assunto')
        it = QListWidgetItem(f'Assunto contém: {t}')
        it.setData(Qt.UserRole, f'assunto:"{t}"')
        self.addItem(it)
        for a in sug['assuntos'][:3]:
            it = QListWidgetItem(a)
            it.setData(Qt.UserRole, f'assunto:"{a}"')
            self.addItem(it)
        self.setCurrentRow(1)
        g = self.campo.mapToGlobal(QPoint(0, self.campo.height() + 2))
        self.setFixedWidth(max(300, self.campo.width()))
        self.setFixedHeight(min(360, sum(self.sizeHintForRow(i) for i in range(self.count())) + 8))
        self.move(g.x() + self.campo.width() - self.width(), g.y())
        self.show()

    def _clicou(self, it):
        if it.data(Qt.UserRole):
            self.escolheu.emit(it.data(Qt.UserRole))
            self.hide()

    def mover(self, d):
        i = self.currentRow() + d
        while 0 <= i < self.count() and not (self.item(i).flags() & Qt.ItemIsEnabled):
            i += d
        if 0 <= i < self.count():
            self.setCurrentRow(i)

    def atual(self):
        it = self.currentItem()
        return it.data(Qt.UserRole) if it else None


class CampoBusca(QLineEdit):
    def __init__(self, janela):
        super().__init__()
        self.j = janela
        self.setObjectName('busca')
        self.setPlaceholderText('Buscar')
        self.setClearButtonEnabled(True)
        self.addAction(simbolo('busca', cores()['sub'], 14), QLineEdit.LeadingPosition)
        self.sug = Sugestoes(self)
        self.sug.escolheu.connect(self._aplicar)
        self.textEdited.connect(self._editou)
        self.textChanged.connect(lambda t: (not t) and self.j.buscar(''))

    def _editou(self, t):
        self.sug.encher(t, self.j.ctl.banco.sugestoes(t))

    def _aplicar(self, consulta):
        self.setText(consulta)
        self.j.buscar(consulta)

    def keyPressEvent(self, e):
        if self.sug.isVisible() and e.key() in (Qt.Key_Down, Qt.Key_Up):
            self.sug.mover(1 if e.key() == Qt.Key_Down else -1)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            c = self.sug.atual() if self.sug.isVisible() else None
            self.sug.hide()
            self._aplicar(c or self.text())
            return
        if e.key() == Qt.Key_Escape:
            self.sug.hide()
            self.clear()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        QTimer.singleShot(150, self.sug.hide)


# ---------------------------------------------------------------- janela principal

class Janela(QMainWindow):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        ctl.janela = self
        self.caixa = ('fav', 'inbox')
        self.categoria = 'principal'
        self.so_nao_lidas = False
        self.consulta = ''
        self.grupos = []
        self.setWindowTitle(nome_app())
        self.resize(*ctl.cfg.get('tamanho', [1200, 740]))
        self._montar()
        self._menus()
        self._aparencia()
        ctl.mudou.connect(lambda *_: self._agendar_recarga())
        ctl.estado.connect(self._estado)
        self.recarga = QTimer(self, singleShot=True, interval=120)
        self.recarga.timeout.connect(self.recarregar)
        # prévias que faltam: só das linhas visíveis, pedidas um pouco depois de parar de rolar
        self._previas_pedidas = set()
        self.timer_previas = QTimer(self, singleShot=True, interval=300)
        self.timer_previas.timeout.connect(self._pedir_previas)
        self.lista.verticalScrollBar().valueChanged.connect(lambda *_: self.timer_previas.start())
        self.relogio = QTimer(self, interval=30000)
        self.relogio.timeout.connect(self._estado_atualizado)
        self.relogio.start()
        self.vigia = QFileSystemWatcher(self)
        if os.path.exists(APARENCIA):
            self.vigia.addPath(APARENCIA)
        self.vigia.fileChanged.connect(lambda *_: (QTimer.singleShot(150, self._aparencia),
                                                    os.path.exists(APARENCIA) and self.vigia.addPath(APARENCIA)))
        self.encher_lateral()
        self.escolher(('fav', 'inbox'))

    # ---------- montagem
    def _montar(self):
        raiz = QWidget()
        v = QVBoxLayout(raiz)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.sp = QSplitter(Qt.Horizontal)
        self.sp.setHandleWidth(1)
        self.sp.setChildrenCollapsible(False)
        # barra lateral
        lat = QWidget()
        lat.setObjectName('lateral')
        lat.setAttribute(Qt.WA_StyledBackground, True)
        vl = QVBoxLayout(lat)
        vl.setContentsMargins(8, 0, 8, 6)
        vl.setSpacing(0)
        topo = QHBoxLayout()
        topo.setContentsMargins(64, 10, 0, 6)
        topo.addStretch(1)
        self.b_lateral = Botao('lateral', 'Ocultar Barra Lateral (⌃⌘S)', self.alternar_lateral)
        topo.addWidget(self.b_lateral)
        vl.addLayout(topo)
        self.arvore = Lateral()
        self.arvore.itemExpanded.connect(lambda it: self._lateral_expandiu(it, True))
        self.arvore.itemCollapsed.connect(lambda it: self._lateral_expandiu(it, False))
        self.arvore.setObjectName('arvore')
        self.arvore.currentItemChanged.connect(self._caixa_mudou)
        self.arvore.soltou.connect(lambda ids, dest: self.mover(ids, dest[2], dest[1]))
        self.arvore.setContextMenuPolicy(Qt.CustomContextMenu)
        self.arvore.customContextMenuRequested.connect(self._menu_lateral)
        vl.addWidget(self.arvore, 1)
        self.sp.addWidget(lat)
        self.lateral = lat
        # coluna da lista
        meio = QWidget()
        meio.setObjectName('meio')
        meio.setAttribute(Qt.WA_StyledBackground, True)
        vm = QVBoxLayout(meio)
        vm.setContentsMargins(0, 0, 0, 0)
        vm.setSpacing(0)
        cab = QWidget()
        cab.setObjectName('cab')
        cab.setAttribute(Qt.WA_StyledBackground, True)
        cab.setFixedHeight(52)
        hc = QHBoxLayout(cab)
        hc.setContentsMargins(16, 6, 8, 6)
        tv = QVBoxLayout()
        tv.setSpacing(0)
        self.titulo = QLabel('Caixa de Entrada')
        self.titulo.setFont(fonte(15, QFont.Bold))
        self.subtitulo = QLabel('')
        self.subtitulo.setObjectName('sub')
        self.subtitulo.setFont(fonte(11))
        tv.addWidget(self.titulo)
        tv.addWidget(self.subtitulo)
        hc.addLayout(tv, 1)
        self.b_filtro = Botao('filtro', 'Filtrar: Somente Não Lidas (⌘L)', self.alternar_filtro)
        hc.addWidget(self.b_filtro)
        vm.addWidget(cab)
        self.cats = QWidget()
        self.cats.setObjectName('cats')
        hcat = QHBoxLayout(self.cats)
        hcat.setContentsMargins(12, 2, 12, 8)
        hcat.setSpacing(6)
        self.b_cats = {}
        for k, rot, cor, ic in CATEGORIAS:
            b = QPushButton(rot)
            b.setCheckable(True)
            b.setObjectName('cat')
            b.setProperty('cor', cor)
            b.setProperty('ic', ic)
            b.clicked.connect(lambda _=False, k=k: self.escolher_categoria(k))
            hcat.addWidget(b)
            self.b_cats[k] = b
        hcat.addStretch(1)
        vm.addWidget(self.cats)
        self.lista = ListaMsgs()
        self.lista.setObjectName('lista')
        self.delegado = DelegadoLista(self)
        self.lista.setItemDelegate(self.delegado)
        self.lista.itemSelectionChanged.connect(self._selecao_mudou)
        self.lista.itemDoubleClicked.connect(self._duplo)
        self.lista.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lista.customContextMenuRequested.connect(self._menu_lista)
        self.lista.deslizou.connect(self._deslizou)
        vm.addWidget(self.lista, 1)
        self.rodape = QLabel('')
        self.rodape.setObjectName('rodape')
        self.rodape.setAlignment(Qt.AlignCenter)
        self.rodape.setFont(fonte(11))
        self.rodape.setFixedHeight(24)
        vm.addWidget(self.rodape)
        self.sp.addWidget(meio)
        # coluna da mensagem, com a barra de ferramentas
        dir_ = QWidget()
        dir_.setObjectName('direita')
        dir_.setAttribute(Qt.WA_StyledBackground, True)
        vd = QVBoxLayout(dir_)
        vd.setContentsMargins(0, 0, 0, 0)
        vd.setSpacing(0)
        self.barra = QWidget()
        self.barra.setObjectName('barra')
        self.barra.setAttribute(Qt.WA_StyledBackground, True)
        self.barra.setFixedHeight(52)
        hb = QHBoxLayout(self.barra)
        hb.setContentsMargins(10, 6, 12, 6)
        hb.setSpacing(0)
        self.b_obter = Botao('envelope', 'Obter Mensagens (⇧⌘N)', self.ctl.obter_manual)
        self.b_nova = Botao('compor', 'Nova Mensagem (⌘N)', lambda: self.ctl.nova_mensagem())
        hb.addWidget(self.b_obter)
        hb.addWidget(self.b_nova)
        hb.addSpacing(10)
        self.b_arquivar = Botao('arquivar', 'Arquivar (⌃⌘A)', self.arquivar)
        self.b_apagar = Botao('lixo', 'Apagar (⌘⌫)', self.apagar)
        self.b_spam = Botao('spam', 'Mover para Lixo Eletrônico (⇧⌘J)', self.spam)
        for b in (self.b_arquivar, self.b_apagar, self.b_spam):
            hb.addWidget(b)
        hb.addSpacing(10)
        self.b_resp = Botao('responder', 'Responder (⌘R)', lambda: self.responder(False))
        self.b_resp_todos = Botao('responder_todos', 'Responder a Todos (⇧⌘R)', lambda: self.responder(True))
        self.b_enc = Botao('encaminhar', 'Encaminhar (⇧⌘F)', self.encaminhar)
        for b in (self.b_resp, self.b_resp_todos, self.b_enc):
            hb.addWidget(b)
        hb.addSpacing(10)
        self.b_bandeira = Botao('bandeira', 'Sinalizar (⇧⌘L)', lambda: self.sinalizar(0), tam=(48, 28))
        self.b_bandeira.setPopupMode(QToolButton.MenuButtonPopup)
        self.b_bandeira.setMenu(self._menu_bandeiras())
        hb.addWidget(self.b_bandeira)
        hb.addStretch(1)
        self.busca = CampoBusca(self)
        self.busca.setFixedWidth(220)
        hb.addWidget(self.busca)
        vd.addWidget(self.barra)
        self.leitor = Leitor(self.ctl, self.ctl.banco)
        vd.addWidget(self.leitor, 1)
        self.sp.addWidget(dir_)
        lat.setMinimumWidth(170)
        meio.setMinimumWidth(270)
        dir_.setMinimumWidth(420)
        self.sp.setSizes(self.ctl.cfg.get('divisoes', [220, 350, 630]))
        self.sp.setStretchFactor(2, 1)
        v.addWidget(self.sp, 1)
        self.setCentralWidget(raiz)
        self.lateral.setVisible(self.ctl.cfg.get('mostrar_lateral', True))
        for tecla, f in (('Delete', self.apagar), ('Backspace', self.apagar)):
            a = QAction(self.lista)
            a.setShortcut(QKeySequence(tecla))
            a.setShortcutContext(Qt.WidgetShortcut)
            a.triggered.connect(f)
            self.lista.addAction(a)

    def _menu_bandeiras(self, menu=None):
        m = menu or QMenu(self)
        from PyQt5.QtGui import QPixmap
        for i, (k, nome, cor, _) in enumerate(motor.CORES_BANDEIRA):
            px = QPixmap(28, 28)
            px.setDevicePixelRatio(2)
            px.fill(Qt.transparent)
            pp = QPainter(px)
            glifo(pp, 'bandeira_cheia', QRectF(0, 0, 14, 14), QColor(cor))
            pp.end()
            m.addAction(QIcon(px), nome, lambda i=i: self.sinalizar(i, forcar=True))
        m.addSeparator()
        m.addAction('Remover Sinalização', self.dessinalizar)
        return m

    def _menus(self):
        b = self.menuBar()
        self.acoes = {}

        def acao(m, nome, tecla, f, chave=None, marcavel=False):
            a = QAction(nome, self)
            if tecla:
                a.setShortcut(QKeySequence(tecla))
            a.setCheckable(marcavel)
            a.triggered.connect(lambda *_: f())
            m.addAction(a)
            if chave:
                self.acoes[chave] = a
            return a
        app = nome_app()
        m = b.addMenu(app)
        acao(m, f'Sobre {"o " + app if app != "Mail" else "o Mail"}', None, self.sobre)
        m.addSeparator()
        acao(m, 'Ajustes…', 'Ctrl+,', self.abrir_ajustes)
        acao(m, 'Regras…', None, self.abrir_regras)
        acao(m, 'Adicionar Conta…', None, lambda: self.ctl.adicionar_conta(self))
        m.addSeparator()
        acao(m, f'Sair {"do " + app}', 'Ctrl+Q', self.sair)
        m = b.addMenu('Arquivo')
        acao(m, 'Nova Mensagem', 'Ctrl+N', lambda: self.ctl.nova_mensagem())
        m.addSeparator()
        acao(m, 'Fechar Janela', 'Ctrl+W', self.close)
        acao(m, 'Salvar Como…', 'Ctrl+Shift+S', self.salvar_como)
        acao(m, 'Salvar Anexos…', None, self.salvar_anexos)
        m.addSeparator()
        acao(m, 'Imprimir…', 'Ctrl+P', self.imprimir)
        m = b.addMenu('Editar')
        acao(m, 'Selecionar Tudo', 'Ctrl+A', lambda: self.lista.selectAll() if self.lista.hasFocus() else None)
        acao(m, 'Apagar', 'Ctrl+Backspace', self.apagar)
        m.addSeparator()
        acao(m, 'Busca na Caixa de Correio', 'Ctrl+Alt+F', lambda: (self.busca.setFocus(), self.busca.selectAll()))
        m = b.addMenu('Visualizar')
        self.a_conversas = acao(m, 'Organizar por Conversa', None, self.alternar_conversas, marcavel=True)
        self.a_categorias = acao(m, 'Mostrar Categorias', None, self.alternar_categorias, marcavel=True)
        m.addSeparator()
        self.a_filtro = acao(m, 'Filtrar por Não Lidas', 'Ctrl+L', self.alternar_filtro, marcavel=True)
        m.addSeparator()
        acao(m, 'Fonte Original', 'Ctrl+Alt+U', self.fonte_original)
        m.addSeparator()
        acao(m, 'Mostrar/Ocultar Barra Lateral', 'Ctrl+Meta+S', self.alternar_lateral)
        m = b.addMenu('Caixa de Correio')
        acao(m, 'Obter Todas as Mensagens', 'Ctrl+Shift+N', self.ctl.obter_manual)
        m.addSeparator()
        acao(m, 'Nova Caixa de Correio…', None, self.nova_caixa)
        acao(m, 'Nova Caixa Inteligente…', None, self.nova_inteligente)
        self.a_renomear_caixa = acao(m, 'Renomear Caixa de Correio…', None, lambda: self.renomear_caixa())
        self.a_apagar_caixa = acao(m, 'Apagar Caixa de Correio…', None, lambda: self.apagar_caixa())
        m.aboutToShow.connect(self._caixa_menu)
        m.addSeparator()
        self.a_apagar_todas = acao(m, 'Apagar Todas as Mensagens…', None, lambda: self.apagar_todas())
        acao(m, 'Apagar Itens Apagados', None, self.esvaziar_lixo)
        acao(m, 'Apagar Lixo Eletrônico', 'Ctrl+Alt+J', self.esvaziar_spam)
        m.addSeparator()
        ir = m.addMenu('Ir para Favorito')
        for i, (k, rot, _) in enumerate(FAVORITOS, 1):
            acao(ir, rot, f'Ctrl+{i}', lambda k=k: self.escolher(('fav', k)))
        m = b.addMenu('Mensagem')
        acao(m, 'Responder', 'Ctrl+R', lambda: self.responder(False))
        acao(m, 'Responder a Todos', 'Ctrl+Shift+R', lambda: self.responder(True))
        acao(m, 'Encaminhar', 'Ctrl+Shift+F', self.encaminhar)
        m.addSeparator()
        mk = m.addMenu('Marcar')
        acao(mk, 'Como Não Lida', 'Ctrl+Shift+U', lambda: self.marcar_lida(False))
        acao(mk, 'Como Lida', None, lambda: self.marcar_lida(True))
        acao(mk, 'Como Lixo Eletrônico', 'Ctrl+Shift+J', self.spam)
        bd = m.addMenu('Sinalizar')
        self._menu_bandeiras(bd)
        acao(m, 'Sinalizar / Remover Sinalização', 'Ctrl+Shift+L', lambda: self.sinalizar(0))
        m.addSeparator()
        acao(m, 'Arquivar', 'Ctrl+Meta+A', self.arquivar)
        self.m_mover = m.addMenu('Mover para')
        self.m_mover.aboutToShow.connect(lambda: self._encher_mover(self.m_mover))
        m.addSeparator()
        lb = m.addMenu('Lembrar-me')
        self._menu_lembrar(lb)
        m.addSeparator()
        acao(m, 'Adicionar Remetente aos VIPs', None, self.alternar_vip)
        acao(m, 'Apagar', None, self.apagar)
        m.addSeparator()
        acao(m, 'Aplicar Regras', 'Ctrl+Alt+L', self.aplicar_regras_selecionadas)
        acao(m, 'Criar Regra a Partir desta Mensagem…', None, self.criar_regra_da_mensagem)
        m = b.addMenu('Janela')
        acao(m, 'Visualizador de Mensagens', 'Ctrl+0', lambda: (self.show(), self.raise_(), self.activateWindow()))
        self._marcar_vistas()

    def _menu_lembrar(self, m):
        from datetime import datetime, timedelta
        agora = datetime.now()
        noite = agora.replace(hour=21, minute=0, second=0, microsecond=0)
        amanha = (agora + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        m.addAction('Lembrar em 1 Hora', lambda: self.lembrar(time.time() + 3600))
        m.addAction('Lembrar Hoje à Noite', lambda: self.lembrar(noite.timestamp() if noite > agora
                                                                  else (noite + timedelta(days=1)).timestamp()))
        m.addAction('Lembrar Amanhã', lambda: self.lembrar(amanha.timestamp()))
        m.addAction('Lembrar Depois…', self._lembrar_escolher)
        m.addSeparator()
        m.addAction('Remover Lembrete', lambda: self.lembrar(None))
        return m

    def _lembrar_escolher(self):
        d = C.EscolherData(self)
        d.setWindowTitle('Lembrar-me')
        if d.exec_():
            self.lembrar(d.quando.dateTime().toSecsSinceEpoch())

    def _aparencia(self):
        QApplication.instance().setPalette(paleta())
        c = cores()
        self.setStyleSheet(f"""
            QMainWindow {{ background: {css(c['fundo'])}; }}
            QWidget#lateral, QTreeWidget#arvore {{ background: {css(c['lateral'])}; border: none; outline: none;
                color: {css(c['texto'])}; }}
            QTreeWidget#arvore {{ show-decoration-selected: 0; selection-background-color: transparent; }}
            QTreeWidget#arvore::item, QTreeWidget#arvore::item:selected, QTreeWidget#arvore::branch,
            QTreeWidget#arvore::branch:selected {{ background: transparent; border: none; }}
            QWidget#meio, QListWidget#lista {{ background: {css(c['lista'])}; border: none; outline: none; }}
            QWidget#cab {{ background: {css(c['lista'])}; border-bottom: 1px solid {css(c['linha'])}; }}
            QWidget#direita, QWidget#leitor {{ background: {css(c['papel'])}; }}
            QWidget#barra {{ background: {css(c['papel'])}; border-bottom: 1px solid {css(c['linha'])}; }}
            QLabel {{ color: {css(c['texto'])}; }}
            QLabel#sub, QLabel#rodape {{ color: {css(c['sub'])}; }}
            QLabel#vazio {{ color: {css(c['sub'])}; }}
            QFrame#divisoria {{ background: {css(c['linha'])}; }}
            QFrame#faixa {{ background: {css(c['aviso'])}; border: 1px solid {css(c['linha'])}; border-radius: 8px; }}
            QPushButton#faixa_botao {{ background: {css(c['campo'])}; border: none; border-radius: 6px;
                padding: 4px 10px; color: {css(c['texto'])}; }}
            QPushButton#link {{ color: {css(AZUL)}; border: none; text-align: left; padding: 0; font-size: 12px; }}
            QPushButton#faixa_botao {{ font-size: 12px; }}
            QFrame#cartao {{ background: {css(c['cartao'])}; border: 1px solid {css(c['linha'])}; border-radius: 10px; }}
            QLineEdit#busca {{ background: {css(c['campo'])}; border: none; border-radius: 7px; padding: 4px 6px;
                color: {css(c['texto'])}; font-size: 13px; }}
            QPushButton#cat {{ border: none; border-radius: 13px; padding: 5px 12px; background: {css(c['campo'])};
                color: {css(c['texto'])}; font-size: 12px; }}
            QToolButton {{ border: none; border-radius: 6px; }}
            QToolButton:hover {{ background: {css(c['campo'])}; }}
            QToolButton::menu-indicator {{ image: none; width: 0; }}
            QToolButton::menu-button {{ border: none; width: 12px; }}
            QSplitter::handle {{ background: {css(c['linha'])}; }}
            QScrollArea {{ background: {css(c['papel'])}; border: none; }}
        """)
        self.busca.sug.setStyleSheet(f"""QListWidget {{ background: {css(c['papel'])}; color: {css(c['texto'])};
            border: 1px solid {css(c['linha'])}; border-radius: 8px; padding: 4px; outline: none; font-size: 13px; }}
            QListWidget::item {{ padding: 3px 6px; border-radius: 5px; }}
            QListWidget::item:selected {{ background: {css(AZUL)}; color: white; }}""")
        for b in self.findChildren(Botao):
            b.pintar()
        self._pintar_cats()
        self._pintar_filtro()
        self.arvore.viewport().update()
        self.lista.viewport().update()
        if self.leitor.msgs:
            self.leitor.recarregar()

    def _pintar_cats(self):
        c = cores()
        for k, b in self.b_cats.items():
            cor = QColor(b.property('cor'))
            sel = k == self.categoria
            b.setChecked(sel)
            b.setIcon(simbolo(b.property('ic'), QColor('#ffffff') if sel else cor, 14))
            b.setText(b.text() if sel else '')
            nome = next(n for kk, n, _, _ in CATEGORIAS if kk == k)
            b.setText(nome if sel else '')
            b.setToolTip(nome)
            b.setStyleSheet(f'background: {css(cor) if sel else css(c["campo"])}; color: '
                            f'{"#ffffff" if sel else css(c["texto"])}; font-weight: 600;')

    def _pintar_filtro(self):
        self.b_filtro.setIcon(simbolo('filtro_cheio' if self.so_nao_lidas else 'filtro',
                                      AZUL if self.so_nao_lidas else cores()['icone'], 18))

    def ajustes_mudaram(self):
        self._marcar_vistas()
        self.encher_lateral()
        self.recarregar()

    def _marcar_vistas(self):
        self.a_conversas.setChecked(self.ctl.cfg.get('conversas', True))
        self.a_categorias.setChecked(self.ctl.cfg.get('categorias', False))
        self.a_filtro.setChecked(self.so_nao_lidas)

    # ---------- barra lateral
    def _item(self, pai, texto, chave, icone, n=0):
        it = QTreeWidgetItem(pai, [texto])
        it.setData(0, Qt.UserRole, list(chave))
        it.setData(0, Qt.UserRole + 1, 'caixa')
        it.setData(0, Qt.UserRole + 2, n)
        it.setData(0, Qt.UserRole + 3, icone)
        return it

    def _encher_arvore(self, pai, cid, nos, abertas):
        """As caixas de uma conta em árvore (motor.arvore_pastas): subpastas dentro da mãe, com o triângulo;
        aberta/fechada lembrada por conta (cfg lateral_abertas). Um grupo (pai que não é caixa) não é selecionável."""
        for n in nos:
            p = n['pasta']
            e = (p or {}).get('especial') or ''
            rot = NOMES_ESPECIAIS.get(e) or n['rotulo']
            if p:
                it = self._item(pai, rot, ('pasta', cid, p['nome']), ICONES.get(e, 'pasta'),
                                p.get('nao_lidas', 0) if e not in ('sent', 'drafts', 'trash', 'all') else 0)
            else:
                it = QTreeWidgetItem(pai, [rot])
                it.setData(0, Qt.UserRole + 1, 'grupo')
                it.setData(0, Qt.UserRole + 3, 'pasta')
                it.setFlags(Qt.ItemIsEnabled)
            it.setData(0, Qt.UserRole + 4, f"{cid}\x00{n['caminho']}")
            if n['filhos']:
                self._encher_arvore(it, cid, n['filhos'], abertas)
                it.setExpanded(f"{cid}\x00{n['caminho']}" in abertas)

    def _lateral_expandiu(self, it, aberta):
        k = it.data(0, Qt.UserRole + 4)
        if not k or self.arvore.signalsBlocked():
            return
        abertas = set(self.ctl.cfg.get('lateral_abertas', []))
        (abertas.add if aberta else abertas.discard)(k)
        self.ctl.cfg['lateral_abertas'] = sorted(abertas)
        self.ctl.gravar_cfg()

    def _secao(self, texto):
        it = QTreeWidgetItem(self.arvore, [texto])
        it.setData(0, Qt.UserRole + 1, 'secao')
        it.setFlags(Qt.ItemIsEnabled)
        it.setExpanded(True)
        return it

    def encher_lateral(self):
        atual = self.caixa
        self.arvore.blockSignals(True)
        self.arvore.clear()
        b = self.ctl.banco
        contas = self.ctl.contas()
        s = self._secao('Favoritos')
        multi = len(contas) > 1
        for k, rot, ic in FAVORITOS:
            n = 0
            if k == 'inbox':
                n = b.nao_lidas('inbox')
            elif k == 'vips':
                n = sum(1 for m in b.vips(self.ctl.cfg.get('vips', [])) if '\\Seen' not in m['flags'])
            elif k == 'drafts':
                n = len(b.caixas_especiais('drafts'))
            it = self._item(s, rot, ('fav', k), ic, n)
            if k == 'inbox' and multi:
                for c in contas:
                    nome = b.pasta_especial(c['id'], 'inbox') or 'INBOX'
                    p = b.pasta(c['id'], nome) or {}
                    self._item(it, c.get('descricao') or c['email'], ('pasta', c['id'], nome), 'caixa_entrada',
                               p.get('nao_lidas', 0))
                it.setExpanded(True)
        if b.com_lembrete():
            self._item(s, 'Lembrar-me', ('fav', 'lembrar'), 'lembrete', len(b.com_lembrete()))
        if b.agendadas():
            self._item(s, 'Enviar Depois', ('fav', 'agendadas'), 'lembrete', len(b.agendadas()))
        s.setExpanded(True)
        intel = self.ctl.cfg.get('inteligentes', [])
        if intel:
            si = self._secao('Caixas Inteligentes')
            for cx in intel:
                self._item(si, cx['nome'], ('intel', cx['id']), 'inteligente')
            si.setExpanded(True)
        abertas = set(self.ctl.cfg.get('lateral_abertas', []))
        for c in contas:
            sc = self._secao(c.get('descricao') or c['email'])
            sc.setExpanded(True)
            self._encher_arvore(sc, c['id'], motor.arvore_pastas(b.pastas(c['id'])), abertas)
        self.arvore.blockSignals(False)
        self._lat = self._assinatura_lateral()
        self._selecionar_lateral(atual)

    def _selecionar_lateral(self, chave):
        def andar(it):
            for i in range(it.childCount()):
                f = it.child(i)
                if tuple(f.data(0, Qt.UserRole) or ()) == tuple(chave):
                    return f
                r = andar(f)
                if r:
                    return r
            return None
        f = andar(self.arvore.invisibleRootItem())
        self.arvore.blockSignals(True)
        if f:
            self.arvore.setCurrentItem(f)
        self.arvore.blockSignals(False)

    def _caixa_mudou(self, it, _ant=None):
        if it and it.data(0, Qt.UserRole):
            self.escolher(tuple(it.data(0, Qt.UserRole)), lateral=False)

    def _menu_lateral(self, pos):
        it = self.arvore.itemAt(pos)
        if not it or not it.data(0, Qt.UserRole):
            return
        ch = tuple(it.data(0, Qt.UserRole))
        m = QMenu(self)
        if ch[0] == 'pasta':
            m.addAction('Obter Mensagens', lambda: self.ctl.sincronizar(ch[1], [ch[2]]))
            e = (self.ctl.banco.pasta(ch[1], ch[2]) or {}).get('especial')
            if e == 'junk':
                m.addAction('Apagar Lixo Eletrônico', self.esvaziar_spam)
            m.addAction('Marcar Todas como Lidas', lambda: self.marcar_todas_lidas(ch))
            m.addAction('Esvaziar o Lixo…' if e == 'trash' else 'Apagar Todas as Mensagens…',
                        lambda: self.apagar_todas(ch))
            m.addSeparator()
            m.addAction('Nova Caixa de Correio…', lambda: self.nova_caixa(ch[1], ch[2]))
            a_r = m.addAction('Renomear Caixa de Correio…', lambda: self.renomear_caixa(ch))
            a_a = m.addAction('Apagar Caixa de Correio…', lambda: self.apagar_caixa(ch))
            for a in (a_r, a_a):
                a.setEnabled(self._caixa_comum(ch))
        elif ch[0] == 'intel':
            m.addAction('Editar Caixa Inteligente…', lambda: self.nova_inteligente(ch[1]))
            m.addAction('Apagar Caixa Inteligente', lambda: self.apagar_inteligente(ch[1]))
        elif ch == ('fav', 'inbox'):
            m.addAction('Marcar Todas como Lidas', lambda: self.marcar_todas_lidas(ch))
        if not m.isEmpty():
            m.exec_(self.arvore.viewport().mapToGlobal(pos))

    # ---------- caixa atual
    def escolher(self, chave, lateral=True):
        self.caixa = tuple(chave)
        if lateral:
            self._selecionar_lateral(self.caixa)
        self.recarregar(manter=False)

    def conta_atual(self):
        if self.caixa[0] == 'pasta':
            return self.caixa[1]
        g = self.selecionados()
        return g[0]['msg']['conta'] if g else None

    def msgs_da_caixa(self):
        b, ch = self.ctl.banco, self.caixa
        if self.consulta:
            return b.buscar(self.consulta), 'Resultados da Busca'
        if ch[0] == 'pasta':
            p = b.pasta(ch[1], ch[2]) or {}
            nome = NOMES_ESPECIAIS.get(p.get('especial') or '') or ch[2]
            if len(self.ctl.contas()) > 1 and p.get('especial') == 'inbox':
                nome = (self.ctl.conta(ch[1]) or {}).get('descricao', nome)
            return b.caixa(ch[1], ch[2]), nome
        if ch[0] == 'intel':
            cx = next((x for x in self.ctl.cfg.get('inteligentes', []) if x['id'] == ch[1]), None)
            return (b.inteligente(cx['regras'], cx.get('todas', True)) if cx else []), (cx or {}).get('nome', '')
        k = ch[1]
        if k == 'inbox':
            return b.caixas_especiais('inbox'), 'Caixa de Entrada'
        if k == 'vips':
            return b.vips(self.ctl.cfg.get('vips', [])), 'VIPs'
        if k == 'sinalizadas':
            return b.sinalizadas(), 'Sinalizadas'
        if k == 'lembrar':
            return b.com_lembrete(), 'Lembrar-me'
        if k == 'agendadas':
            return self._agendadas(), 'Enviar Depois'
        return b.caixas_especiais(k), dict((x[0], x[1]) for x in FAVORITOS).get(k, k)

    def _agendadas(self):
        r = []
        for a in self.ctl.banco.agendadas():
            lido = mime.ler(a['bruto'])
            r.append(dict(id=-a['id'], conta=a['conta'], pasta='', uid=0, msgid=lido['msgid'], fio=f"ag{a['id']}",
                          assunto=lido['assunto'], de_nome='Para: ' + (a['para'] or ''), de_email='', para=lido['para'],
                          cc=lido['cc'], data=a['quando'], flags='\\Seen', tamanho=len(a['bruto']),
                          anexo=1 if lido['anexos'] else 0, previa=lido['previa'], categoria='principal',
                          tem_corpo=1, lembrar=None, agendada=a, rotulo_data=data_lista(a['quando'])))
        return r

    def agrupar(self, msgs):
        """Conversas: a mais nova representa; conta, não lidas, bandeira e anexo do grupo todo."""
        agora = time.time()
        conversas = self.ctl.cfg.get('conversas', True) and not self.caixa == ('fav', 'agendadas')
        grupos, ordem = {}, []
        for m in msgs:
            chave = (m['conta'], m['fio']) if conversas else m['id']
            g = grupos.get(chave)
            if not g:
                g = grupos[chave] = dict(msg=m, ids=[], n=0, nao_lida=False, anexo=False, cor=None, lembrar=None,
                                         data=m['data'], quem=None)
                ordem.append(chave)
            g['ids'].append(m['id'])
            g['n'] += 1
            g['nao_lida'] |= '\\Seen' not in m['flags']
            g['anexo'] |= bool(m['anexo'])
            cor = motor.bandeira_cor(m['flags'])
            if cor is not None and g['cor'] is None:
                g['cor'] = cor
            if m.get('lembrar'):
                g['lembrar'] = m['lembrar']
            if m.get('rotulo_data'):
                g['rotulo_data'] = m['rotulo_data']
        r = [grupos[k] for k in ordem]
        for g in r:
            if g['lembrar'] and g['lembrar'] <= agora:
                g['data'] = max(g['data'], g['lembrar'])
            if g['msg'].get('pasta') and (self.ctl.banco.pasta(g['msg']['conta'], g['msg']['pasta']) or {}).get(
                    'especial') in ('sent', 'drafts'):
                g['quem'] = mime.formatar_enderecos([(n, '') if n else ('', e) for n, e in g['msg']['para']]) \
                    .replace('<>', '').strip() or None
        r.sort(key=lambda g: -g['data'])
        return r

    def _assinatura_lateral(self):
        b = self.ctl.banco
        return (tuple((p['conta'], p['nome'], p['especial']) for p in b.pastas()), bool(b.com_lembrete()),
                len(b.agendadas()), tuple(x['id'] + x['nome'] for x in self.ctl.cfg.get('inteligentes', [])),
                tuple((c['id'], c.get('descricao')) for c in self.ctl.contas()))

    def recarregar(self, manter=True):
        if self._assinatura_lateral() != getattr(self, '_lat', None):
            self.encher_lateral()
        msgs, nome = self.msgs_da_caixa()
        ant = {i for g in self.selecionados() for i in g['ids']} if manter else set()
        inbox = self.caixa == ('fav', 'inbox') or (self.caixa[0] == 'pasta' and (self.ctl.banco.pasta(
            self.caixa[1], self.caixa[2]) or {}).get('especial') == 'inbox')
        cats = self.ctl.cfg.get('categorias', False) and inbox and not self.consulta
        self.cats.setVisible(cats)
        if cats:
            msgs = [m for m in msgs if (m.get('categoria') or 'principal') == self.categoria]
        if self.so_nao_lidas:
            msgs = [m for m in msgs if '\\Seen' not in m['flags']]
        self.grupos = self.agrupar(msgs)
        self.lista.blockSignals(True)
        self.lista.clear()
        for g in self.grupos:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, g)
            self.lista.addItem(it)
            if ant & set(g['ids']):
                it.setSelected(True)
        self.lista.blockSignals(False)
        total = len(msgs)
        nl = sum(1 for m in msgs if '\\Seen' not in m['flags'])
        self.titulo.setText(nome)
        self.subtitulo.setText(f'{total} {"mensagem" if total == 1 else "mensagens"}' +
                               (f', {nl} não {"lida" if nl == 1 else "lidas"}' if nl else ''))
        self.setWindowTitle(f'{nome} – {total} {"mensagem" if total == 1 else "mensagens"}' if total else nome)
        self.lista.acao_esquerda = 'arquivar' if self.ctl.cfg.get('deslizar', 'apagar') == 'arquivar' else 'apagar'
        self._estado_atualizado()
        if not manter or not ant:
            if not self.grupos:
                self.leitor.vazio('Nenhuma Mensagem' if not self.consulta else 'Nenhum Resultado')
            else:
                self.leitor.vazio()
        elif self.leitor.msgs:
            self.leitor.recarregar()
        self._atualizar_contagens()
        self.timer_previas.start()

    def _agendar_recarga(self):
        self.recarga.start()

    def _pedir_previas(self):
        """As linhas visíveis (e as próximas 15) sem prévia: o trabalhador da conta busca o começo de cada uma
        (até 40 por pedido) e a lista é refeita quando chegam. Cada mensagem é pedida uma vez por sessão."""
        n = self.lista.count()
        if not n:
            return
        vp = self.lista.viewport().rect()
        topo = self.lista.indexAt(vp.topLeft()).row()
        base = self.lista.indexAt(vp.bottomLeft()).row()
        topo = max(topo, 0)
        base = n - 1 if base < 0 else base
        por_conta = {}
        for i in range(topo, min(n, base + 16)):
            g = self.lista.item(i).data(Qt.UserRole)
            m = (g or {}).get('msg') or {}
            if m and not m.get('previa') and m['id'] not in self._previas_pedidas:
                self._previas_pedidas.add(m['id'])
                por_conta.setdefault(m['conta'], []).append(m['id'])
        for cid, ids in por_conta.items():
            for k in range(0, len(ids), 40):
                self.ctl.pedir(cid, 'preencher_previas', ids[k:k + 40],
                               ao_fim=lambda r, e: r and self._agendar_recarga())

    def _atualizar_contagens(self):
        b = self.ctl.banco

        def andar(it):
            for i in range(it.childCount()):
                f = it.child(i)
                ch = tuple(f.data(0, Qt.UserRole) or ())
                if ch == ('fav', 'inbox'):
                    f.setData(0, Qt.UserRole + 2, b.nao_lidas('inbox'))
                elif ch and ch[0] == 'pasta':
                    p = b.pasta(ch[1], ch[2]) or {}
                    if p.get('especial') not in ('sent', 'drafts', 'trash', 'all'):
                        f.setData(0, Qt.UserRole + 2, p.get('nao_lidas', 0))
                andar(f)
        andar(self.arvore.invisibleRootItem())
        self.ctl.atualizar_dock()

    def _estado(self, texto):
        self._texto_estado = texto
        self._estado_atualizado()

    def _estado_atualizado(self):
        t = getattr(self, '_texto_estado', '')
        if not t and self.ctl.ultima:
            seg = time.time() - max(self.ctl.ultima.values())
            t = 'Atualizado Agora' if seg < 60 else f'Atualizado há {int(seg // 60)} min'
        if not self.ctl.contas():
            t = 'Nenhuma conta. Correio ▸ Adicionar Conta…'
        self.rodape.setText(t)

    # ---------- seleção e leitura
    def selecionar_linha(self, i):
        self.lista.clearSelection()
        self.lista.setCurrentRow(i)
        it = self.lista.item(i)
        if it:
            it.setSelected(True)
            self.lista.scrollToItem(it)

    def selecionados(self):
        return [it.data(Qt.UserRole) for it in self.lista.selectedItems() if it.data(Qt.UserRole)]

    def ids_selecionados(self):
        return [i for g in self.selecionados() for i in g['ids'] if i > 0]

    def _selecao_mudou(self):
        g = self.selecionados()
        if len(g) != 1:
            if len(g) > 1:
                self.leitor.vazio(f'{len(g)} Mensagens Selecionadas')
            return
        g = g[0]
        m = g['msg']
        if m.get('agendada'):
            self._mostrar_agendada(m)
            return
        conversa = self.ctl.banco.conversa(m['conta'], m['fio']) if self.ctl.cfg.get('conversas', True) else [m]
        if not any(x['id'] == m['id'] for x in conversa):
            conversa.append(m)
            conversa.sort(key=lambda x: x['data'])
        abertas = {x['id'] for x in conversa if '\\Seen' not in x['flags']}
        self.leitor.mostrar(conversa, m['id'], abertas)
        nao_lidas = [x['id'] for x in conversa if '\\Seen' not in x['flags'] and x['id'] in g['ids'] or
                     (x['id'] == m['id'] and '\\Seen' not in x['flags'])]
        if nao_lidas and self.ctl.cfg.get('marcar_lidas', True):
            for i in nao_lidas:
                mm = self.ctl.banco.msg(i)
                if mm:
                    self.ctl.banco.mudar_flags(i, flags_set(mm['flags']) | {'\\Seen'})
            self.ctl.operar(nao_lidas, 'marcar', {'\\Seen'}, ())
            g['nao_lida'] = any('\\Seen' not in (self.ctl.banco.msg(i) or {}).get('flags', '\\Seen')
                                for i in g['ids'])
            it = self.lista.selectedItems()[0]
            it.setData(Qt.UserRole, g)
            self.lista.viewport().update()
        if m.get('lembrar') and m['lembrar'] <= time.time():
            self.ctl.banco.lembrar(m['msgid'], None)

    def _mostrar_agendada(self, m):
        a = m['agendada']
        lido = mime.ler(a['bruto'])
        from datetime import datetime
        w = Fundo()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 20, 24, 20)
        t = QLabel(f"<b>{lido['assunto'] or '(Sem Assunto)'}</b><br>Para: {a['para']}<br>"
                   f"Será enviada em {datetime.fromtimestamp(a['quando']):%d/%m/%Y às %H:%M}.")
        t.setWordWrap(True)
        v.addWidget(t)
        tb = QTextBrowser()
        tb.setPlainText(lido['texto'] or mime.html_para_texto(lido['html'] or ''))
        v.addWidget(tb, 1)
        h = QHBoxLayout()
        b1 = QPushButton('Editar')
        b2 = QPushButton('Cancelar Envio')
        b1.clicked.connect(lambda: self._editar_agendada(a, lido))
        b2.clicked.connect(lambda: (self.ctl.banco.desagendar(a['id']), self.ctl.agendadas_mudaram()))
        h.addStretch(1)
        h.addWidget(b2)
        h.addWidget(b1)
        v.addLayout(h)
        trocar_conteudo(self.leitor, w)
        self.leitor.msgs = []

    def _editar_agendada(self, a, lido):
        self.ctl.banco.desagendar(a['id'])
        self.ctl.nova_mensagem(para=mime.formatar_enderecos(lido['para']), cc=mime.formatar_enderecos(lido['cc']),
                               assunto=lido['assunto'], corpo=lido['texto'] or '', conta_id=a['conta'])
        self.ctl.agendadas_mudaram()

    def _duplo(self, it):
        g = it.data(Qt.UserRole)
        m = g['msg']
        p = self.ctl.banco.pasta(m['conta'], m['pasta']) or {}
        if p.get('especial') == 'drafts':
            self.abrir_rascunho(m)

    def abrir_rascunho(self, m):
        corpo = self.ctl.banco.corpo(m['id'])

        def abrir(*_):
            c = self.ctl.banco.corpo(m['id']) or {}
            anexos = []
            if c.get('bruto'):
                for a in c.get('anexos', []):
                    d = mime.parte_bruta(c['bruto'], a['secao'])
                    if d is not None:
                        anexos.append((a['nome'], a['tipo'], d))
            self.ctl.nova_mensagem(para=mime.formatar_enderecos(m['para']), cc=mime.formatar_enderecos(m['cc']),
                                   assunto=m['assunto'], corpo=c.get('texto') or mime.html_para_texto(c.get('html') or
                                                                                                     ''),
                                   anexos=anexos, conta_id=m['conta'], rascunho_id=m['id'],
                                   em_resposta=m.get('in_reply_to') or None, referencias=m.get('referencias') or None)
        if corpo is None:
            self.ctl.baixar_corpo(m['id'], abrir)
        else:
            abrir()

    def mostrar_mensagem(self, ident):
        self.show()
        self.raise_()
        self.activateWindow()
        m = self.ctl.banco.msg(ident)
        if not m:
            return
        self.escolher(('pasta', m['conta'], m['pasta']))
        for i in range(self.lista.count()):
            if ident in self.lista.item(i).data(Qt.UserRole)['ids']:
                self.selecionar_linha(i)
                break

    # ---------- ações
    def _remover_da_lista(self, ids):
        ids = set(ids)
        for i in reversed(range(self.lista.count())):
            g = self.lista.item(i).data(Qt.UserRole)
            if g and set(g['ids']) & ids:
                self.lista.takeItem(i)
        self.leitor.vazio()

    def _proxima(self):
        """Depois de apagar/arquivar, seleciona a próxima, como o Mail."""
        rows = sorted(self.lista.row(it) for it in self.lista.selectedItems())
        return rows[0] if rows else None

    def _mover_op(self, op, ids=None):
        ids = ids or self.ids_selecionados()
        if not ids:
            return
        linha = self._proxima()
        self._remover_da_lista(ids)
        self.ctl.operar(ids, op)
        if linha is not None and self.lista.count():
            self.selecionar_linha(min(linha, self.lista.count() - 1))

    def apagar(self):
        if self.caixa == ('fav', 'agendadas'):
            for g in self.selecionados():
                self.ctl.banco.desagendar(g['msg']['agendada']['id'])
            self.ctl.agendadas_mudaram()
            return
        self._mover_op('apagar')

    def arquivar(self):
        self._mover_op('arquivar')

    def spam(self):
        self._mover_op('spam')

    def mover(self, ids, pasta, cid):
        ids = [i for i in ids if (self.ctl.banco.msg(i) or {}).get('conta') == cid]
        if ids:
            self._remover_da_lista(ids)
            self.ctl.pedir(cid, 'mover', ids, pasta)

    def _encher_mover(self, menu):
        """Mover para: a mesma árvore da barra lateral (subpastas em submenus)."""
        menu.clear()
        g = self.selecionados()
        if not g:
            return
        cid = g[0]['msg']['conta']

        def encher(m, nos):
            for n in nos:
                p = n['pasta']
                rot = NOMES_ESPECIAIS.get((p or {}).get('especial') or '') or n['rotulo']
                if n['filhos']:
                    sm = m.addMenu(rot)
                    if p:
                        sm.addAction(rot, lambda x=p['nome']: self.mover(self.ids_selecionados(), x, cid))
                        sm.addSeparator()
                    encher(sm, n['filhos'])
                elif p:
                    m.addAction(rot, lambda x=p['nome']: self.mover(self.ids_selecionados(), x, cid))
        encher(menu, motor.arvore_pastas(self.ctl.banco.pastas(cid)))

    def _flags(self, ids, mais=(), menos=()):
        for i in ids:
            m = self.ctl.banco.msg(i)
            if m:
                self.ctl.banco.mudar_flags(i, (flags_set(m['flags']) | set(mais)) - set(menos))
        self.ctl.operar(ids, 'marcar', set(mais), set(menos))
        self.recarregar()

    def marcar_lida(self, lida, ids=None):
        ids = ids or self.ids_selecionados()
        if ids:
            self._flags(ids, mais={'\\Seen'} if lida else (), menos=() if lida else {'\\Seen'})

    def sinalizar(self, cor=0, forcar=False, ids=None):
        ids = ids or self.ids_selecionados()
        if not ids:
            return
        tem = all('\\Flagged' in (self.ctl.banco.msg(i) or {}).get('flags', '') for i in ids)
        if tem and not forcar:
            return self.dessinalizar(ids)
        bits = motor.flags_cor(cor)
        self._flags(ids, mais={'\\Flagged'} | bits, menos=set(motor.BITS) - bits)

    def dessinalizar(self, ids=None):
        ids = ids or self.ids_selecionados()
        if ids:
            self._flags(ids, menos={'\\Flagged'} | set(motor.BITS))

    def lembrar(self, quando):
        for g in self.selecionados():
            m = g['msg']
            if m.get('msgid'):
                self.ctl.banco.lembrar(m['msgid'], quando)
        self.encher_lateral()
        self.recarregar()

    def alternar_vip(self):
        g = self.selecionados()
        if g:
            self.ctl.alternar_vip(g[0]['msg']['de_email'])
            self.encher_lateral()

    def _menu_lista(self, pos):
        it = self.lista.itemAt(pos)
        if not it:
            return
        if not it.isSelected():
            self.lista.setCurrentItem(it)
        g = self.selecionados()
        m = QMenu(self)
        m.addAction('Responder', lambda: self.responder(False))
        m.addAction('Responder a Todos', lambda: self.responder(True))
        m.addAction('Encaminhar', self.encaminhar)
        m.addSeparator()
        nl = any(x['nao_lida'] for x in g)
        m.addAction('Marcar como Lida' if nl else 'Marcar como Não Lida', lambda: self.marcar_lida(nl))
        self._menu_bandeiras(m.addMenu('Sinalizar'))
        self._menu_lembrar(m.addMenu('Lembrar-me'))
        m.addSeparator()
        m.addAction('Arquivar', self.arquivar)
        m.addAction('Apagar', self.apagar)
        mv = m.addMenu('Mover para')
        self._encher_mover(mv)
        m.addAction('Mover para Lixo Eletrônico', self.spam)
        m.addSeparator()
        m.addAction('Aplicar Regras', self.aplicar_regras_selecionadas)
        m.addAction('Criar Regra a Partir desta Mensagem…', self.criar_regra_da_mensagem)
        m.addSeparator()
        if g:
            vip = self.ctl.e_vip(g[0]['msg']['de_email'])
            m.addAction('Remover dos VIPs' if vip else 'Adicionar aos VIPs', self.alternar_vip)
        m.exec_(self.lista.viewport().mapToGlobal(pos))

    def _deslizou(self, row, acao):
        it = self.lista.item(row)
        if not it:
            return
        g = it.data(Qt.UserRole)
        if acao == 'lida':
            self.marcar_lida(g['nao_lida'], g['ids'])
        elif acao == 'sinalizar':
            self.sinalizar(0, ids=g['ids'])
        elif acao in ('apagar', 'arquivar'):
            self._remover_da_lista(g['ids'])
            self.ctl.operar(g['ids'], acao)

    def _mensagem_atual(self):
        """O dict completo (com corpo) da mensagem em foco no leitor."""
        if not self.leitor.msgs:
            return None
        m = next((x for x in self.leitor.msgs if x['id'] == self.leitor.foco), self.leitor.msgs[-1])
        c = self.ctl.banco.corpo(m['id']) or {}
        d = dict(m)
        d.update(texto=c.get('texto'), html=c.get('html'), anexos=c.get('anexos', []), bruto=c.get('bruto'))
        return d

    def responder(self, todos=False):
        m = self._mensagem_atual()
        if not m:
            return
        para, cc, assunto, corpo, irt, refs = mime.resposta(m, self.ctl.meus_enderecos(), todos)
        self.ctl.nova_mensagem(para=mime.formatar_enderecos(para), cc=mime.formatar_enderecos(cc), assunto=assunto,
                               corpo=corpo, conta_id=m['conta'], em_resposta=irt, referencias=refs)

    def encaminhar(self):
        m = self._mensagem_atual()
        if not m:
            return
        assunto, corpo = mime.encaminhar(m)
        anexos = []
        if m.get('bruto'):
            for a in m.get('anexos', []):
                if not a.get('inline'):
                    d = mime.parte_bruta(m['bruto'], a['secao'])
                    if d is not None:
                        anexos.append((a['nome'], a['tipo'], d))
        self.ctl.nova_mensagem(assunto=assunto, corpo=corpo, anexos=anexos, conta_id=m['conta'])

    def marcar_todas_lidas(self, ch):
        msgs = self.ctl.banco.caixa(ch[1], ch[2]) if ch[0] == 'pasta' else self.ctl.banco.caixas_especiais('inbox')
        ids = [m['id'] for m in msgs if '\\Seen' not in m['flags']]
        if ids:
            self._flags(ids, mais={'\\Seen'})

    def esvaziar_lixo(self, especial='trash'):
        ids = [m['id'] for m in self.ctl.banco.caixas_especiais(especial)]
        if not ids:
            return
        r = QMessageBox.question(self, 'Apagar Itens Apagados' if especial == 'trash' else 'Apagar Lixo Eletrônico',
                                 f'Tem certeza de que deseja apagar definitivamente {len(ids)} '
                                 f'{"mensagem" if len(ids) == 1 else "mensagens"}?\n\nNão é possível desfazer.',
                                 QMessageBox.Cancel | QMessageBox.Ok, QMessageBox.Cancel)
        if r == QMessageBox.Ok:
            self._remover_da_lista(ids)
            self.ctl.operar(ids, 'apagar_de_vez')

    def esvaziar_spam(self):
        self.esvaziar_lixo('junk')

    def buscar(self, texto):
        self.consulta = texto.strip()
        self.recarregar(manter=False)

    def escolher_categoria(self, k):
        self.categoria = k
        self._pintar_cats()
        self.recarregar(manter=False)

    def alternar_filtro(self):
        self.so_nao_lidas = not self.so_nao_lidas
        self._pintar_filtro()
        self.a_filtro.setChecked(self.so_nao_lidas)
        self.recarregar(manter=False)

    def alternar_conversas(self):
        self.ctl.cfg['conversas'] = not self.ctl.cfg.get('conversas', True)
        self.ctl.gravar_cfg()
        self._marcar_vistas()
        self.recarregar(manter=False)

    def alternar_categorias(self):
        self.ctl.cfg['categorias'] = not self.ctl.cfg.get('categorias', False)
        self.ctl.gravar_cfg()
        self._marcar_vistas()
        self.recarregar(manter=False)

    def alternar_lateral(self):
        self.lateral.setVisible(not self.lateral.isVisible())
        self.ctl.cfg['mostrar_lateral'] = self.lateral.isVisible()

    # ---------- caixas de correio (pastas do servidor)
    def _caixa_comum(self, ch=None):
        """Uma caixa do servidor que pode ser renomeada ou apagada (não as especiais: Entrada, Enviadas...)."""
        ch = tuple(ch or self.caixa or ())
        if len(ch) != 3 or ch[0] != 'pasta':
            return False
        p = self.ctl.banco.pasta(ch[1], ch[2])
        return bool(p) and not p.get('especial') and ch[2].upper() != 'INBOX'

    def _caixa_menu(self):
        ok = self._caixa_comum()
        self.a_renomear_caixa.setEnabled(ok)
        self.a_apagar_caixa.setEnabled(ok)
        ch = tuple(self.caixa or ())
        e = (self.ctl.banco.pasta(ch[1], ch[2]) or {}).get('especial') if len(ch) == 3 and ch[0] == 'pasta' else None
        self.a_apagar_todas.setEnabled(len(ch) == 3 and ch[0] == 'pasta')
        self.a_apagar_todas.setText('Esvaziar o Lixo…' if e == 'trash' else 'Apagar Todas as Mensagens…')

    def _rotulo_caixa(self, cid, nome):
        p = self.ctl.banco.pasta(cid, nome) or {}
        return NOMES_ESPECIAIS.get(p.get('especial') or '') or nome.split(p.get('delim') or '/')[-1]

    def _recusar_especial(self, ch):
        QMessageBox.information(self, 'Caixa especial',
                                f'“{self._rotulo_caixa(ch[1], ch[2])}” é uma caixa especial da conta e não pode ser '
                                'apagada nem renomeada.\n\nCaixa de Entrada, Rascunhos, Enviadas, Lixo Eletrônico, Lixo '
                                'e Arquivo ficam sempre.')

    def nova_caixa(self, cid=None, pai=None):
        """Nova Caixa de Correio…: nome e onde fica (no topo da conta ou dentro de outra caixa)."""
        cid = cid or self.conta_atual() or (self.ctl.contas()[0]['id'] if self.ctl.contas() else None)
        if not cid:
            return
        d = A.NovaCaixa(self, self.ctl, cid, pai, NOMES_ESPECIAIS)
        if d.exec_() and d.nome():
            cid, pai, nome = d.conta(), d.pai(), d.nome()
            self.ctl.pedir(cid, 'criar_pasta', nome, pai, ao_fim=lambda r, e: self._caixa_pronta(cid, r, e))
            return d

    def _caixa_pronta(self, cid, nome, erro):
        if erro:
            QMessageBox.warning(self, 'Caixa de Correio', erro)
        self.encher_lateral()
        if nome and not erro:
            self.escolher(('pasta', cid, nome))

    def renomear_caixa(self, ch=None):
        ch = tuple(ch or self.caixa or ())
        if len(ch) != 3 or ch[0] != 'pasta':
            return
        if not self._caixa_comum(ch):
            return self._recusar_especial(ch)
        atual = self._rotulo_caixa(ch[1], ch[2])
        novo, ok = QInputDialog.getText(self, 'Renomear Caixa de Correio', f'Novo nome para “{atual}”:', text=atual)
        if ok and novo.strip() and novo.strip() != atual:
            self.ctl.pedir(ch[1], 'renomear_pasta', ch[2], novo.strip(),
                           ao_fim=lambda r, e: self._caixa_pronta(ch[1], r, e))

    def apagar_caixa(self, ch=None):
        """Apagar Caixa de Correio…: conta no servidor quantas mensagens e subpastas há e pede confirmação; as
        mensagens vão para o Lixo e só então a caixa é apagada no servidor."""
        ch = tuple(ch or self.caixa or ())
        if len(ch) != 3 or ch[0] != 'pasta':
            return
        if not self._caixa_comum(ch):
            return self._recusar_especial(ch)
        self.ctl.pedir(ch[1], 'contar_caixas', ch[2], ao_fim=lambda r, e: self._confirmar_apagar(ch, r, e))

    def _confirmar_apagar(self, ch, r, erro):
        if erro:
            return QMessageBox.warning(self, 'Apagar Caixa de Correio', erro)
        n, k = r['mensagens'], r['subpastas']
        nome = self._rotulo_caixa(ch[1], ch[2])
        txt_n = 'nenhuma mensagem' if not n else ('1 mensagem' if n == 1 else f'{n} mensagens')
        txt_k = '' if not k else (' e 1 subpasta' if k == 1 else f' e {k} subpastas')
        b = QMessageBox(QMessageBox.Warning, 'Apagar Caixa de Correio',
                        f'Tem certeza de que deseja apagar a caixa de correio “{nome}”?', parent=self)
        b.setInformativeText(f'Ela tem {txt_n}{txt_k}. ' + ('As mensagens vão para o Lixo da conta e ' if n else '')
                             + ('a caixa e as subpastas são apagadas no servidor.' if k else
                                'a caixa é apagada no servidor.'))
        b.setObjectName('confirmar_apagar_caixa')
        apagar = b.addButton('Apagar', QMessageBox.DestructiveRole)
        b.addButton('Cancelar', QMessageBox.RejectRole)
        b.setDefaultButton(b.buttons()[-1])
        b.exec_()
        if b.clickedButton() is not apagar:
            return
        d = (self.ctl.banco.pasta(ch[1], ch[2]) or {}).get('delim') or '/'
        cx = tuple(self.caixa or ())
        if len(cx) == 3 and cx[0] == 'pasta' and cx[1] == ch[1] and (cx[2] == ch[2] or cx[2].startswith(ch[2] + d)):
            self.escolher(('fav', 'inbox'))

        def pronto(res, e):
            if e:
                QMessageBox.warning(self, 'Apagar Caixa de Correio', e)
            self.encher_lateral()
            self.recarregar()
        self.ctl.pedir(ch[1], 'apagar_pasta', ch[2], ao_fim=pronto)

    # ---------- apagar todas as mensagens de uma caixa / esvaziar o Lixo
    def apagar_todas(self, ch=None):
        """Apagar Todas as Mensagens…: conta no servidor e pede confirmação; todas vão para o Lixo da conta. No
        próprio Lixo vira Esvaziar o Lixo… (de vez, com confirmação mais forte)."""
        ch = tuple(ch or self.caixa or ())
        if len(ch) != 3 or ch[0] != 'pasta':
            return
        self.ctl.pedir(ch[1], 'contar_pasta', ch[2], ao_fim=lambda r, e: self._confirmar_apagar_todas(ch, r, e))

    def _confirmar_apagar_todas(self, ch, r, erro):
        if erro:
            return QMessageBox.warning(self, 'Apagar Todas as Mensagens', erro)
        n, lixo = r['mensagens'], r['lixo']
        nome = self._rotulo_caixa(ch[1], ch[2])
        conta = (self.ctl.conta(ch[1]) or {}).get('descricao') or ''
        txt_n = '1 mensagem' if n == 1 else f'{n} mensagens'
        if not n:
            b = QMessageBox(QMessageBox.Information, 'Esvaziar o Lixo' if lixo else 'Apagar Todas as Mensagens',
                            f'A caixa “{nome}” ({conta}) já está vazia.', parent=self)
            b.setObjectName('caixa_vazia')
            b.exec_()
            return
        confirma = None
        if lixo:
            b = QMessageBox(QMessageBox.Critical, 'Esvaziar o Lixo',
                            f'Tem certeza de que deseja apagar definitivamente as {txt_n} do Lixo de “{conta}”?'
                            if n != 1 else f'Tem certeza de que deseja apagar definitivamente a mensagem do Lixo de '
                            f'“{conta}”?', parent=self)
            b.setInformativeText('Esta ação não pode ser desfeita: as mensagens são apagadas do servidor para sempre.')
            confirma = QCheckBox('Entendo que as mensagens não poderão ser recuperadas')
            b.setCheckBox(confirma)
            b.setObjectName('confirmar_esvaziar_lixo')
            botao = b.addButton('Esvaziar o Lixo', QMessageBox.DestructiveRole)
        else:
            b = QMessageBox(QMessageBox.Warning, 'Apagar Todas as Mensagens',
                            f'Tem certeza de que deseja apagar todas as mensagens de “{nome}”?', parent=self)
            info = f'As {txt_n} da caixa ({conta}) vão para o Lixo da conta.' if n != 1 else \
                f'A mensagem da caixa ({conta}) vai para o Lixo da conta.'
            if r.get('subpastas'):
                info += ' As subpastas não mudam.'
            if r.get('especial') == 'all':
                info += ' Atenção: “Todos os E-mails” tem todas as mensagens da conta, inclusive as da Caixa de Entrada.'
            b.setInformativeText(info)
            b.setObjectName('confirmar_apagar_todas')
            botao = b.addButton('Apagar Todas', QMessageBox.DestructiveRole)
        cancelar = b.addButton('Cancelar', QMessageBox.RejectRole)
        b.setDefaultButton(cancelar)          # Enter não apaga nada
        b.setEscapeButton(cancelar)
        if confirma is not None:
            botao.setEnabled(False)
            confirma.toggled.connect(botao.setEnabled)
        b.exec_()
        if b.clickedButton() is not botao:
            return

        def fim(res, erros):
            self.encher_lateral()
            self.recarregar()
            if erros:
                QMessageBox.warning(self, 'Apagar Todas as Mensagens', '\n'.join(erros))
            feitas = sum(x['feitas'] for x in res)
            parado = any(x['parado'] for x in res)
            self._estado(('Lixo esvaziado: ' if lixo else 'Para o Lixo: ') + (
                '1 mensagem' if feitas == 1 else f'{feitas} mensagens') + (' (parado antes do fim)' if parado else ''))
        self.leitor.vazio()
        self._andamento = ER.Andamento(self, self.ctl, 'Esvaziar o Lixo' if lixo else 'Apagar Todas as Mensagens',
                                       'Apagando as mensagens…' if lixo else 'Movendo as mensagens para o Lixo…',
                                       [(ch[1], 'esvaziar_pasta', (ch[2],))], fim)

    # ---------- regras
    def abrir_regras(self, nova=None):
        d = ER.JanelaRegras(self.ctl, self, nova=nova)
        self._regras = d
        d.exec_()
        self._regras = None

    def criar_regra_da_mensagem(self):
        m = self._mensagem_atual()
        if not m:
            g = self.selecionados()
            m = g[0]['msg'] if g else None
        if m:
            self.abrir_regras(nova=R.de_mensagem(m))

    def aplicar_regras_selecionadas(self):
        """Mensagem ▸ Aplicar Regras (⌥⌘L): todas as regras ativas, na ordem, nas mensagens selecionadas."""
        ids = self.ids_selecionados()
        if not ids or not self.ctl.regras:
            if not self.ctl.regras:
                self._estado('Nenhuma regra. Correio ▸ Regras…')
            return
        por = {}
        for i in ids:
            m = self.ctl.banco.msg(i)
            if m:
                por.setdefault((m['conta'], m['pasta']), []).append(i)

        def fim(res, erros):
            txt, soma = ER.texto_resultado(res, erros)
            self._estado(txt.replace('\n', ' '))
            self.recarregar()
        self._andamento = ER.Andamento(self, self.ctl, 'Aplicar Regras', 'Aplicando as regras…',
                                       [(cid, 'aplicar_regras', (None, pasta, lst)) for (cid, pasta), lst in
                                        por.items()], fim)

    def nova_inteligente(self, ident=None):
        lst = self.ctl.cfg.setdefault('inteligentes', [])
        atual = next((x for x in lst if x['id'] == ident), None)
        d = A.NovaInteligente(self, atual)
        if d.exec_():
            cx = d.caixa()
            if atual:
                cx['id'] = atual['id']
                lst[lst.index(atual)] = cx
            else:
                lst.append(cx)
            self.ctl.gravar_cfg()
            self.encher_lateral()
            self.escolher(('intel', cx['id']))

    def apagar_inteligente(self, ident):
        self.ctl.cfg['inteligentes'] = [x for x in self.ctl.cfg.get('inteligentes', []) if x['id'] != ident]
        self.ctl.gravar_cfg()
        self.encher_lateral()
        self.escolher(('fav', 'inbox'))

    def fonte_original(self):
        m = self._mensagem_atual()
        if not m:
            return
        w = QTextBrowser()
        w.setWindowTitle(f"Fonte Original – {m['assunto']}")
        w.setAttribute(Qt.WA_DeleteOnClose)
        w.setFont(QFont('monospace', 10))
        w.resize(760, 600)
        if m.get('bruto'):
            w.setPlainText(m['bruto'][:2_000_000].decode('utf-8', 'replace'))
            w.show()
            self._fonte = w
        else:
            def fim(res, erro):
                if isinstance(res, bytes):
                    w.setPlainText(res[:2_000_000].decode('utf-8', 'replace'))
                    w.show()
                    self._fonte = w
            self.ctl.pedir(m['conta'], 'baixar_corpo', m['id'], True, ao_fim=fim)

    def salvar_como(self):
        m = self._mensagem_atual()
        if not m or not m.get('bruto'):
            return
        from PyQt5.QtWidgets import QFileDialog
        c, _ = QFileDialog.getSaveFileName(self, 'Salvar Como', os.path.join(os.path.expanduser('~'), mime.nome_seguro(
            (m['assunto'] or 'mensagem')[:60]) + '.eml'))
        if c:
            with open(c, 'wb') as f:
                f.write(m['bruto'])

    def salvar_anexos(self):
        m = self._mensagem_atual()
        if not m:
            return
        from PyQt5.QtWidgets import QFileDialog
        d = QFileDialog.getExistingDirectory(self, 'Salvar Anexos', os.path.expanduser('~/Downloads'))
        if d:
            for a in m.get('anexos', []):
                if not a.get('inline'):
                    self.leitor.salvar_anexo(m, a, os.path.join(d, mime.nome_seguro(a['nome'])))

    def imprimir(self):
        if not self.leitor.cartoes:
            return
        from PyQt5.QtPrintSupport import QPrintDialog, QPrinter
        pr = QPrinter(QPrinter.HighResolution)
        if QPrintDialog(pr, self).exec_():
            c = next((c for c in self.leitor.cartoes if c.corpo is not None), None)
            if c:
                c.corpo.document().print_(pr)

    def abrir_ajustes(self):
        A.Ajustes(self.ctl, self).exec_()
        self.encher_lateral()

    def sobre(self):
        QMessageBox.about(self, f'Sobre {nome_app()}', f'<b>{nome_app()}</b><br>Versão {__version__}<br><br>'
                          'E-mail com IMAP e SMTP, no estilo do Mail do macOS.')

    def sair(self):
        self.close()
        QApplication.instance().quit()

    def closeEvent(self, e):
        self.ctl.cfg['tamanho'] = [self.width(), self.height()]
        self.ctl.cfg['divisoes'] = self.sp.sizes()
        self.ctl.gravar_cfg()
        self.busca.sug.hide()
        super().closeEvent(e)


# ---------------------------------------------------------------- início

def demonstracao():
    """POMAR_CORREIO_DEMO=1: dados e configuração temporários, chaveiro na memória e uma conta de exemplo em
    servidores falsos em 127.0.0.1 (as capturas do projeto). Nada de rede, nada da conta real."""
    import tempfile
    t = tempfile.mkdtemp(prefix='correio-demo-')
    os.environ.update(POMAR_CORREIO_DADOS=os.path.join(t, 'dados'), POMAR_CORREIO_CHAVEIRO='memoria',
                      MACBOOK_CORREIO_SERVIDOR=f'correio-demo-{os.getpid()}', XDG_CACHE_HOME=os.path.join(t, 'cache'))
    for p in (os.path.join(AQUI, 'demo'), '/usr/local/share/pomar/correio/demo', AQUI):
        if os.path.isfile(os.path.join(p, 'servidor_falso.py')):
            sys.path.insert(0, p)
            break
    import amostras
    import servidor_falso as SF
    imap = amostras.popular(SF.ImapFalso(senha='demo').iniciar())
    smtp = SF.SmtpFalso(senha='demo').iniciar()
    cfg = os.path.join(t, 'cfg.json')
    with open(cfg, 'w') as f:
        json.dump(dict(contas=[dict(id='demo', provedor='icloud', descricao='iCloud', nome='Ana Lima',
                                    email='ana@exemplo.test', usuario='ana@exemplo.test',
                                    imap=['127.0.0.1', imap.porta, 'nenhuma'], smtp=['127.0.0.1', smtp.porta, 'nenhuma'],
                                    auth='senha', salvar_enviadas=True, assinatura='Ana Lima')],
                       vips=['bia@exemplo.test']), f)
    chaveiro.gravar('demo', 'imap', 'demo')
    return cfg, (imap, smtp)


def main():
    if '--version' in sys.argv:
        print(f'{APP_ID} {__version__}')
        return 0
    sys.excepthook = lambda *e: traceback.print_exception(*e)
    pedido = {}
    for a in sys.argv[1:]:
        if a.lower().startswith('mailto:'):
            pedido['mailto'] = a
    if '--nova' in sys.argv:
        pedido['nova'] = True
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    s = QLocalSocket()
    s.connectToServer(servidor() if not os.environ.get('POMAR_CORREIO_DEMO') else f'correio-demo-{os.getpid()}')
    if s.waitForConnected(300):
        s.write(json.dumps(pedido).encode() + b'\n')
        s.waitForBytesWritten(1000)
        s.disconnectFromServer()
        return 0
    demo = demonstracao() if os.environ.get('POMAR_CORREIO_DEMO') else None
    QLocalServer.removeServer(servidor())
    srv = QLocalServer()
    srv.listen(servidor())
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(nome_app())
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID, QIcon.fromTheme('internet-mail')))
    app.setPalette(paleta())
    if macmenu:
        macmenu.instalar(app)
    ctl = Controle(cfg_arq=demo[0] if demo else None)
    j = Janela(ctl)

    def atender(p):
        if p.get('mailto'):
            ctl.nova_mensagem(**mime.mailto(p['mailto']))
            return
        if p.get('nova'):
            ctl.nova_mensagem()
            return
        j.show()
        j.raise_()
        j.activateWindow()

    def chegou():
        c = srv.nextPendingConnection()

        def ler():
            if c.canReadLine():
                try:
                    atender(json.loads(bytes(c.readLine()).decode()))
                except ValueError:
                    atender({})
        c.readyRead.connect(ler)
        if c.bytesAvailable():
            ler()
    srv.newConnection.connect(chegou)
    app._srv = srv
    j.show()
    if pedido:
        atender(pedido)
    ctl.iniciar()
    if not ctl.contas():
        QTimer.singleShot(400, lambda: ctl.adicionar_conta(j) and j.encher_lateral())
    app.aboutToQuit.connect(ctl.parar)
    if os.environ.get('MACBOOK_CORREIO_CAPTURA'):    # captura da própria janela (as capturas da VM)
        def capturar():
            j.grab().save(os.environ['MACBOOK_CORREIO_CAPTURA'])
        QTimer.singleShot(int(os.environ.get('MACBOOK_CORREIO_ESPERA', '5000')), capturar)
    return app.exec_()


if __name__ == '__main__':
    sys.exit(main())
