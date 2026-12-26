"""Diálogos do Correio: Adicionar Conta (provedores do Mail: iCloud, Google, Outlook.com, Yahoo!, Outra Conta de
Mail…), Ajustes (Geral, Contas, Privacidade, Visualização, Escrever, Assinaturas, Regras) e Nova Caixa Inteligente.
A senha digitada vai direto para o chaveiro, depois que o servidor a aceita; nunca para arquivo.
Outlook.com e Google: "Entrar com a Microsoft" / "Entrar com o Google" no navegador (oauth.py), sem senha aqui;
em Ajustes ▸ Contas, "Entrar de novo" se o acesso for revogado."""
import threading
import uuid

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                             QPlainTextEdit, QPushButton, QRadioButton, QSpinBox, QStackedWidget, QTabWidget,
                             QVBoxLayout, QWidget)

import chaveiro
import diario
import motor
import oauth
from visual import cores, css, fonte

SEGURANCAS = [('ssl', 'TLS/SSL'), ('starttls', 'STARTTLS'), ('nenhuma', 'Nenhuma (só 127.0.0.1)')]
BOTAO_OAUTH = {'microsoft': 'Entrar com a Microsoft', 'google': 'Entrar com o Google'}
TEXTO_OAUTH = {'microsoft': 'O Mail abre o navegador na página da Microsoft. Entre na sua conta (Outlook, Hotmail '
                            'ou Live), permita o acesso ao e-mail e volte para cá: a conta é criada sozinha. A sua '
                            'senha fica só com a Microsoft.',
               'google': 'O Mail abre o navegador na página do Google. Entre na sua conta, permita o acesso ao '
                         'Gmail e volte para cá: a conta é criada sozinha. A sua senha fica só com o Google.'}
AJUDA_SENHA_APP = ('Use uma senha de app (myaccount.google.com ▸ Segurança ▸ Senhas de app; exige a verificação em '
                   'duas etapas). A senha normal da conta não funciona por IMAP.')
SEM_ENTRAR_GOOGLE = 'A entrada pela página do Google não está disponível nesta instalação. '


class _Sinal(QObject):
    pronto = pyqtSignal(object, object)


_vivos = set()


def em_fundo(func, ao_fim):
    """Roda func() numa linha de execução; ao_fim(res, erro) volta na linha da janela."""
    s = _Sinal()
    _vivos.add(s)                  # vive até a resposta chegar (mesmo se quem pediu trocar de sinal)

    def chegou(r, e):
        try:
            ao_fim(r, e)
        except Exception as ex:          # nada de erro calado: vai para o diário e para a tela
            diario.erro('em_fundo: erro ao mostrar o resultado', exc=True)
            QMessageBox.warning(None, 'Correio', f'Erro inesperado ({type(ex).__name__}). Detalhes em '
                                f'{diario.caminho()}.')
        finally:
            QTimer.singleShot(0, lambda: _vivos.discard(s))
    s.pronto.connect(chegou)

    def rodar():
        try:
            r, e = func(), None
        except motor.ErroCorreio as ex:
            r, e = None, str(ex)
        except Exception as ex:
            diario.erro('em_fundo: erro inesperado', exc=True)
            r, e = None, f'Erro inesperado ({type(ex).__name__}). Detalhes em {diario.caminho()}.'
        s.pronto.emit(r, e)
    threading.Thread(target=rodar, daemon=True).start()
    return s


class AdicionarConta(QDialog):
    """Escolha um provedor de conta de Mail… → nome, e-mail e senha (e os servidores, em Outra Conta)."""

    def __init__(self, pai=None, testar=True):
        super().__init__(pai)
        self.setWindowTitle('Adicionar Conta')
        self.setMinimumWidth(460)
        self.conta = None
        self.testar = testar
        self._sinal = None
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        self.pilha = QStackedWidget()
        v.addWidget(self.pilha)
        # passo 1: provedor
        p1 = QWidget()
        v1 = QVBoxLayout(p1)
        t = QLabel('Escolha um provedor de conta de Mail…')
        t.setFont(fonte(15, 63))
        v1.addWidget(t)
        self.grupo = QButtonGroup(self)
        for i, (k, d) in enumerate(motor.PROVEDORES.items()):
            r = QRadioButton(d['nome'])
            r.setFont(fonte(17 if k != 'outra' else 14, 63 if k != 'outra' else 50))
            r.setProperty('chave', k)
            r.setMinimumHeight(40)
            self.grupo.addButton(r, i)
            v1.addWidget(r)
            if i == 0:
                r.setChecked(True)
        v1.addStretch(1)
        self.pilha.addWidget(p1)
        # passo 2: dados
        p2 = QWidget()
        v2 = QVBoxLayout(p2)
        self.titulo2 = QLabel('')
        self.titulo2.setFont(fonte(15, 63))
        v2.addWidget(self.titulo2)
        self.campos = QWidget()
        f = QFormLayout(self.campos)
        f.setContentsMargins(0, 0, 0, 0)
        f.setLabelAlignment(Qt.AlignRight)
        self.nome = QLineEdit()
        self.nome.setPlaceholderText('Seu Nome')
        self.email = QLineEdit()
        self.email.setPlaceholderText('nome@exemplo.com')
        self.senha = QLineEdit()
        self.senha.setEchoMode(QLineEdit.Password)
        self.senha.setPlaceholderText('Obrigatório')
        f.addRow('Nome:', self.nome)
        f.addRow('Endereço de E-mail:', self.email)
        f.addRow('Senha:', self.senha)
        v2.addWidget(self.campos)
        # Outlook.com e Google: entrada no navegador (OAuth2), no lugar da senha
        self.painel_oauth = QWidget()
        vo = QVBoxLayout(self.painel_oauth)
        vo.setContentsMargins(0, 4, 0, 4)
        self.texto_oauth = QLabel('')
        self.texto_oauth.setWordWrap(True)
        vo.addWidget(self.texto_oauth)
        self.b_oauth = QPushButton('')
        self.b_oauth.setMinimumHeight(34)
        self.b_oauth.setFont(fonte(14, 63))
        self.b_oauth.clicked.connect(self._entrar_oauth)
        vo.addWidget(self.b_oauth)
        self.b_senha_app = QPushButton('Usar uma senha de app')
        self.b_senha_app.setFlat(True)
        self.b_senha_app.clicked.connect(self._usar_senha_app)
        vo.addWidget(self.b_senha_app, 0, Qt.AlignLeft)
        v2.addWidget(self.painel_oauth)
        self.modo_senha = False          # Google: senha de app em vez do navegador
        self._entrada = None
        self.ajuda = QLabel('')
        self.ajuda.setWordWrap(True)
        self.ajuda.setObjectName('ajuda')
        v2.addWidget(self.ajuda)
        self.servidores = QWidget()
        fs = QFormLayout(self.servidores)
        fs.setLabelAlignment(Qt.AlignRight)
        self.usuario = QLineEdit()
        self.usuario.setPlaceholderText('Automático')
        self.imap_host, self.smtp_host = QLineEdit(), QLineEdit()
        self.imap_host.setPlaceholderText('imap.exemplo.com')
        self.smtp_host.setPlaceholderText('smtp.exemplo.com')
        self.imap_porta, self.smtp_porta = QSpinBox(), QSpinBox()
        for s, n in ((self.imap_porta, 993), (self.smtp_porta, 587)):
            s.setRange(1, 65535)
            s.setValue(n)
        self.imap_seg, self.smtp_seg = QComboBox(), QComboBox()
        for c in (self.imap_seg, self.smtp_seg):
            for k, n in SEGURANCAS:
                c.addItem(n, k)
        self.smtp_seg.setCurrentIndex(1)

        def linha(*ws):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            for x in ws:
                h.addWidget(x)
            return w
        fs.addRow('Nome de Usuário:', self.usuario)
        fs.addRow('Servidor de Entrada:', linha(self.imap_host, self.imap_porta, self.imap_seg))
        fs.addRow('Servidor de Saída:', linha(self.smtp_host, self.smtp_porta, self.smtp_seg))
        self.oauth = QCheckBox('Autenticar com OAuth2 (XOAUTH2, token no chaveiro)')
        fs.addRow('', self.oauth)
        v2.addWidget(self.servidores)
        self.estado = QLabel('')
        self.estado.setWordWrap(True)
        self.estado.setObjectName('ajuda')
        v2.addWidget(self.estado)
        v2.addStretch(1)
        self.pilha.addWidget(p2)
        self.botoes = QDialogButtonBox()
        self.b_cancelar = self.botoes.addButton('Cancelar', QDialogButtonBox.RejectRole)
        self.b_voltar = self.botoes.addButton('Voltar', QDialogButtonBox.ResetRole)
        self.b_seguir = self.botoes.addButton('Continuar', QDialogButtonBox.AcceptRole)
        self.b_seguir.setDefault(True)
        self.b_voltar.hide()
        self.b_cancelar.clicked.connect(self.reject)
        self.b_voltar.clicked.connect(lambda: self._passo(0))
        self.b_seguir.clicked.connect(self._seguir)
        v.addWidget(self.botoes)
        self.setStyleSheet(f'QLabel#ajuda {{ color: {css(cores()["sub"])}; font-size: 12px; }}'
                           'QLabel#erro { color: #e5484d; font-size: 13px; font-weight: 600; }')

    def provedor(self):
        return self.grupo.checkedButton().property('chave')

    def provedor_oauth(self):
        """O provedor OAuth do passo 2 (microsoft/google), ou None quando é por senha."""
        po = None if self.modo_senha else oauth.DA_CONTA.get(self.provedor())
        if po == 'google' and not oauth.configurado(po):
            return None                  # sem o client_secret do Google (cópia pública): senha de app pelo IMAP
        return po

    def _passo(self, n):
        if n == 0:
            self._cancelar_entrada()
            self.modo_senha = False
            self._mostrar_seguir(True)
        self.pilha.setCurrentIndex(n)
        self.b_voltar.setVisible(n == 1)
        self.b_seguir.setText('Iniciar Sessão' if n == 1 else 'Continuar')
        self._info('')
        if n == 1:
            p = motor.PROVEDORES[self.provedor()]
            po = self.provedor_oauth()
            self.titulo2.setText('Adicionar uma Conta de Mail' if self.provedor() == 'outra'
                                 else f'Iniciar sessão na conta {p["nome"]}')
            if self.provedor() == 'gmail' and po is None:
                ajuda = ('' if self.modo_senha else SEM_ENTRAR_GOOGLE) + AJUDA_SENHA_APP
            else:
                ajuda = '' if po else p['ajuda']
            self.ajuda.setText(ajuda)
            self.ajuda.setVisible(bool(ajuda))
            self.servidores.setVisible(self.provedor() == 'outra')
            self.campos.setVisible(po is None)
            self.painel_oauth.setVisible(po is not None)
            self._mostrar_seguir(po is None)
            if po:
                self.texto_oauth.setText(TEXTO_OAUTH[po])
                self.b_oauth.setText(BOTAO_OAUTH[po])
                self.b_senha_app.setVisible(po == 'google')
                ok = oauth.configurado(po)
                self.b_oauth.setEnabled(ok)
                if not ok:
                    try:
                        oauth.client(po)
                    except oauth.SemClientId as e:
                        self._erro(str(e), janela=False)
                self.b_oauth.setFocus()
            else:
                self.nome.setFocus()
            self.adjustSize()

    def _mostrar_seguir(self, sim):
        """Tira/devolve o "Iniciar Sessão" da caixa de botões (esconder não basta: o QDialogButtonBox mostra os
        botões de novo quando se arruma na primeira vez)."""
        dentro = self.b_seguir in self.botoes.buttons()
        if sim and not dentro:
            self.botoes.addButton(self.b_seguir, QDialogButtonBox.AcceptRole)
            self.b_seguir.setDefault(True)
            self.b_seguir.show()
        elif not sim and dentro:
            self.botoes.removeButton(self.b_seguir)
            self.b_seguir.setParent(self)
            self.b_seguir.hide()

    def _info(self, texto):
        self.estado.setObjectName('ajuda')
        self.estado.setStyleSheet('')
        self.estado.setText(texto)

    def _erro(self, texto, janela=True):
        """Erro bem visível: em vermelho no diálogo e, nos erros de entrada, também numa caixa de aviso."""
        diario.erro(f'adicionar conta: {texto}')
        self.estado.setObjectName('erro')
        self.estado.setStyleSheet('color: #e5484d; font-weight: 600;')
        self.estado.setText(texto)
        if janela and self.isVisible() and texto != 'Entrada cancelada.':
            QMessageBox.warning(self, 'Adicionar Conta', texto)

    def _usar_senha_app(self):
        self._cancelar_entrada()
        self.modo_senha = True
        self._passo(1)

    def _cancelar_entrada(self):
        if self._entrada:
            self._entrada.cancelar()
            self._entrada = None

    def reject(self):
        self._cancelar_entrada()
        super().reject()

    def _entrar_oauth(self, abrir=None):
        """Entrar com a Microsoft / com o Google: navegador → tokens → testa o IMAP e o SMTP → conta criada.
        abrir(url): o navegador (os testes passam um falso)."""
        po = self.provedor_oauth()
        if self._entrada:                      # o botão vira "Cancelar" enquanto espera
            self._cancelar_entrada()
            return
        try:
            entrada = oauth.Entrada(po, abrir=abrir or getattr(self, 'abrir_navegador', None))
        except oauth.ErroOAuth as e:
            self._erro(str(e))
            return
        self._entrada = entrada
        self.b_oauth.setText('Cancelar')
        self.b_voltar.setEnabled(False)
        self._info('Continue no navegador: entre na sua conta e volte ao Mail.')

        def pronto():
            self.b_oauth.setText(BOTAO_OAUTH[po])
            self.b_oauth.setEnabled(True)
            self.b_voltar.setEnabled(True)

        def entrou(res, erro):
            if self._entrada is not entrada:   # cancelada (ou outra entrada começou)
                if self._entrada is None:
                    pronto()
                    self._erro(erro) if erro and erro != 'Entrada cancelada.' else self._info(erro or '')
                return
            self._entrada = None
            if erro:
                pronto()
                self._erro(erro)
                return
            conta = self.montar_conta(email_=res['email'], nome=res['nome'] or self.nome.text().strip())
            conta.update(auth='oauth2', oauth=po)
            oauth.lembrar(conta['id'], res['acesso'], res['validade'])
            refresh = res['refresh']
            self.b_oauth.setEnabled(False)
            self._info(f"Verificando a conta {res['email']}…")

            def testado(_r, erro2):
                pronto()
                if erro2:
                    oauth.esquecer(conta)
                    self._erro(erro2)
                    return
                try:
                    oauth.guardar_refresh(conta, refresh)
                except chaveiro.SemChaveiro as e:
                    oauth.esquecer(conta)
                    self._erro(f'{e} A entrada não foi guardada.')
                    return
                self.conta = conta
                self.accept()
            if self.testar:
                self._sinal = em_fundo(lambda: motor.testar_conta(conta, None), testado)
            else:
                testado(True, None)
        self._sinal = em_fundo(entrada.executar, entrou)

    def montar_conta(self, email_=None, nome=None):
        k = self.provedor()
        p = motor.PROVEDORES[k]
        email_ = (email_ or self.email.text()).strip()
        if k == 'outra':
            dom = email_.split('@')[-1]
            imap = (self.imap_host.text().strip() or f'imap.{dom}', self.imap_porta.value(), self.imap_seg.currentData())
            smtp = (self.smtp_host.text().strip() or f'smtp.{dom}', self.smtp_porta.value(), self.smtp_seg.currentData())
        else:
            imap, smtp = p['imap'], p['smtp']
        return dict(id=uuid.uuid4().hex[:10], provedor=k, descricao=p['nome'] if k != 'outra' else
                    email_.split('@')[-1].split('.')[0].capitalize(),
                    nome=self.nome.text().strip() if nome is None else nome, email=email_,
                    usuario=self.usuario.text().strip() or email_, imap=list(imap), smtp=list(smtp),
                    auth='oauth2' if (k == 'outra' and self.oauth.isChecked()) else 'senha',
                    salvar_enviadas=p['salvar_enviadas'], assinatura='')

    def _seguir(self):
        if self.pilha.currentIndex() == 0:
            self._passo(1)
            return
        if self.provedor_oauth():
            self._entrar_oauth()
            return
        if '@' not in self.email.text() or (not self.senha.text() and not self.oauth.isChecked()):
            self._info('Digite o endereço de e-mail e a senha.')
            return
        conta = self.montar_conta()
        senha = self.senha.text()
        self._info('Verificando as informações da conta…')
        for w in (self.b_seguir, self.b_voltar):
            w.setEnabled(False)

        def fim(res, erro):
            for w in (self.b_seguir, self.b_voltar):
                w.setEnabled(True)
            if erro:
                self._erro(erro)
                return
            try:
                if conta['auth'] == 'senha':
                    chaveiro.gravar(conta['id'], 'imap', senha, f"Correio: {conta['email']} (IMAP e SMTP)")
            except chaveiro.SemChaveiro as e:
                self._erro(f'{e} A senha não foi guardada.')
                return
            self.senha.clear()
            self.conta = conta
            self.accept()
        if self.testar:
            self._sinal = em_fundo(lambda: motor.testar_conta(conta, senha) if conta['auth'] == 'senha' else True,
                                   fim)
        else:
            fim(True, None)


class NovaCaixa(QDialog):
    """Nova Caixa de Correio…: conta, onde fica (no topo ou dentro de outra caixa, a mesma árvore da barra lateral)
    e o nome."""

    def __init__(self, pai, ctl, cid, dentro=None, nomes=None):
        super().__init__(pai)
        self.ctl, self.nomes = ctl, nomes or {}
        self.setWindowTitle('Nova Caixa de Correio')
        self.setMinimumWidth(380)
        f = QFormLayout(self)
        self.c_conta = QComboBox()
        for c in ctl.contas():
            self.c_conta.addItem(c.get('descricao') or c['email'], c['id'])
        self.c_conta.setCurrentIndex(max(0, self.c_conta.findData(cid)))
        self.c_onde = QComboBox()
        self.c_nome = QLineEdit()
        self.c_nome.setPlaceholderText('Nome da caixa')
        f.addRow('Conta:', self.c_conta)
        f.addRow('Onde:', self.c_onde)
        f.addRow('Nome:', self.c_nome)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText('OK')
        bb.button(QDialogButtonBox.Cancel).setText('Cancelar')
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.b_ok = bb.button(QDialogButtonBox.Ok)
        f.addRow(bb)
        self.c_conta.currentIndexChanged.connect(lambda _: self._encher_onde(None))
        self.c_nome.textChanged.connect(lambda t: self.b_ok.setEnabled(bool(t.strip())))
        self.b_ok.setEnabled(False)
        self._encher_onde(dentro)

    def _encher_onde(self, dentro):
        import motor
        self.c_onde.clear()
        cid = self.conta()
        rot = self.c_conta.currentText()
        self.c_onde.addItem(f'{rot} (no topo)', None)

        def andar(nos, nivel):
            for n in nos:
                p = n['pasta']
                if p:
                    r = self.nomes.get(p.get('especial') or '') or n['rotulo']
                    self.c_onde.addItem('    ' * (nivel + 1) + r, p['nome'])
                andar(n['filhos'], nivel + 1)
        andar(motor.arvore_pastas(self.ctl.banco.pastas(cid)), 0)
        i = self.c_onde.findData(dentro) if dentro else 0
        self.c_onde.setCurrentIndex(max(0, i))

    def conta(self):
        return self.c_conta.currentData()

    def pai(self):
        return self.c_onde.currentData()

    def nome(self):
        return self.c_nome.text().strip()


class NovaInteligente(QDialog):
    """Caixa de Correio ▸ Nova Caixa Inteligente…: nome e condições (todas / qualquer uma)."""
    CAMPOS = [('de', 'De'), ('para', 'Para'), ('assunto', 'Assunto'), ('previa', 'Conteúdo'),
              ('nao_lida', 'Mensagem não lida'), ('sinalizada', 'Mensagem sinalizada'),
              ('anexo', 'Contém anexos'), ('dias', 'Recebida nos últimos (dias)'), ('categoria', 'Categoria')]
    OPS = [('contem', 'contém'), ('nao_contem', 'não contém')]

    def __init__(self, pai=None, caixa=None):
        super().__init__(pai)
        self.setWindowTitle('Caixa Inteligente')
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        f = QFormLayout()
        self.nome = QLineEdit((caixa or {}).get('nome', 'Caixa Inteligente'))
        f.addRow('Nome da Caixa Inteligente:', self.nome)
        v.addLayout(f)
        h = QHBoxLayout()
        h.addWidget(QLabel('Contém mensagens que correspondem a'))
        self.todas = QComboBox()
        self.todas.addItems(['todas', 'qualquer uma'])
        self.todas.setCurrentIndex(0 if (caixa or {}).get('todas', True) else 1)
        h.addWidget(self.todas)
        h.addWidget(QLabel('das seguintes condições:'))
        h.addStretch(1)
        v.addLayout(h)
        self.linhas = QVBoxLayout()
        v.addLayout(self.linhas)
        for r in (caixa or {}).get('regras') or [dict(campo='de', op='contem', valor='')]:
            self.add(r)
        b = QDialogButtonBox()
        b.addButton('Cancelar', QDialogButtonBox.RejectRole)
        b.addButton('OK', QDialogButtonBox.AcceptRole)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        v.addWidget(b)

    def add(self, r=None):
        r = r or dict(campo='de', op='contem', valor='')
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        campo, op, valor = QComboBox(), QComboBox(), QLineEdit(str(r.get('valor', '')))
        for k, n in self.CAMPOS:
            campo.addItem(n, k)
        for k, n in self.OPS:
            op.addItem(n, k)
        campo.setCurrentIndex(max(0, campo.findData(r.get('campo'))))
        op.setCurrentIndex(max(0, op.findData(r.get('op'))))

        def ajustar(*_):
            k = campo.currentData()
            op.setVisible(k in ('de', 'para', 'assunto', 'previa'))
            valor.setVisible(k in ('de', 'para', 'assunto', 'previa', 'dias', 'categoria'))
            valor.setPlaceholderText({'dias': '7', 'categoria': 'principal, transacoes, atualizacoes ou promocoes'}
                                     .get(k, ''))
        campo.currentIndexChanged.connect(ajustar)
        ajustar()
        mais, menos = QPushButton('+'), QPushButton('−')
        for b in (mais, menos):
            b.setFixedWidth(28)
        mais.clicked.connect(lambda: self.add())
        menos.clicked.connect(lambda: (self.linhas.count() > 1) and (self.linhas.removeWidget(w), w.deleteLater()))
        for x in (campo, op, valor, mais, menos):
            h.addWidget(x)
        w.campos = (campo, op, valor)
        self.linhas.addWidget(w)

    def caixa(self):
        regras = []
        for i in range(self.linhas.count()):
            w = self.linhas.itemAt(i).widget()
            if w is None or not hasattr(w, 'campos'):
                continue
            c, o, v = w.campos
            regras.append(dict(campo=c.currentData(), op=o.currentData(), valor=v.text().strip()))
        return dict(id=uuid.uuid4().hex[:8], nome=self.nome.text().strip() or 'Caixa Inteligente', regras=regras,
                    todas=self.todas.currentIndex() == 0)


class Ajustes(QDialog):
    """Ajustes do Correio. ctl: o controle (cfg, contas, gravar_cfg, remover_conta)."""
    INTERVALOS = [(0, 'Automaticamente'), (60, 'A cada minuto'), (300, 'A cada 5 minutos'),
                  (900, 'A cada 15 minutos'), (1800, 'A cada 30 minutos'), (3600, 'A cada hora'),
                  (-1, 'Manualmente')]

    def __init__(self, ctl, pai=None):
        super().__init__(pai)
        self.ctl = ctl
        self.setWindowTitle('Ajustes')
        self.resize(640, 460)
        v = QVBoxLayout(self)
        self.abas = QTabWidget()
        self.abas.setDocumentMode(True)
        v.addWidget(self.abas)
        cfg = ctl.cfg
        # Geral
        g = QWidget()
        fg = QFormLayout(g)
        fg.setLabelAlignment(Qt.AlignRight)
        self.intervalo = QComboBox()
        for s, n in self.INTERVALOS:
            self.intervalo.addItem(n, s)
        self.intervalo.setCurrentIndex(max(0, self.intervalo.findData(cfg.get('intervalo', 0))))
        fg.addRow('Verificar novas mensagens:', self.intervalo)
        self.notificar = QComboBox()
        for k, n in (('inbox', 'Caixa de Entrada'), ('vips', 'VIPs'), ('todas', 'Todas as Caixas de Correio'),
                     ('nenhuma', 'Nenhuma')):
            self.notificar.addItem(n, k)
        self.notificar.setCurrentIndex(max(0, self.notificar.findData(cfg.get('notificar', 'inbox'))))
        fg.addRow('Notificações de novas mensagens:', self.notificar)
        self.padrao = QPushButton('Usar como leitor de e-mail padrão')
        self.padrao.clicked.connect(ctl.tornar_padrao)
        fg.addRow('Leitor de e-mail padrão:', self.padrao)
        self.abas.addTab(g, 'Geral')
        # Contas
        c = QWidget()
        hc = QHBoxLayout(c)
        self.lista = QListWidget()
        self.lista.setFixedWidth(190)
        hc.addWidget(self.lista)
        dir_ = QWidget()
        self.fc = QFormLayout(dir_)
        self.fc.setLabelAlignment(Qt.AlignRight)
        self.c_desc, self.c_nome, self.c_email = QLineEdit(), QLineEdit(), QLineEdit()
        self.c_email.setReadOnly(True)
        self.c_imap, self.c_smtp = QLabel(''), QLabel('')
        self.c_senha = QLineEdit()
        self.c_senha.setEchoMode(QLineEdit.Password)
        self.c_senha.setPlaceholderText('Digite para trocar (fica no chaveiro)')
        self.c_enviadas = QCheckBox('Guardar cópia das enviadas no servidor')
        self.fc.addRow('Descrição:', self.c_desc)
        self.fc.addRow('Nome Completo:', self.c_nome)
        self.fc.addRow('Endereço de E-mail:', self.c_email)
        self.fc.addRow('Servidor de Entrada:', self.c_imap)
        self.fc.addRow('Servidor de Saída:', self.c_smtp)
        self.fc.addRow('Senha:', self.c_senha)
        self.c_oauth = QWidget()                     # contas com entrada no navegador (OAuth2)
        ho = QHBoxLayout(self.c_oauth)
        ho.setContentsMargins(0, 0, 0, 0)
        self.c_oauth_txt = QLabel('')
        self.b_reentrar = QPushButton('Entrar de novo')
        self.b_reentrar.clicked.connect(self._reentrar)
        ho.addWidget(self.c_oauth_txt, 1)
        ho.addWidget(self.b_reentrar)
        self.fc.addRow('Entrada:', self.c_oauth)
        self.c_estado = QLabel('')
        self.c_estado.setWordWrap(True)
        self.c_estado.setStyleSheet(f'color: {css(cores()["sub"])};')
        self.fc.addRow('', self.c_estado)
        self._reentrada = None
        self.fc.addRow('', self.c_enviadas)
        bl = QHBoxLayout()
        self.b_add = QPushButton('Adicionar Conta…')
        self.b_rem = QPushButton('Remover Conta')
        self.b_add.clicked.connect(self._adicionar)
        self.b_rem.clicked.connect(self._remover)
        bl.addWidget(self.b_add)
        bl.addWidget(self.b_rem)
        self.fc.addRow('', QWidget())
        self.fc.addRow(bl)
        hc.addWidget(dir_, 1)
        self.abas.addTab(c, 'Contas')
        self.lista.currentRowChanged.connect(self._mostrar_conta)
        self._ant = None
        # Privacidade
        pr = QWidget()
        vp = QVBoxLayout(pr)
        self.proteger = QCheckBox('Proteger Atividade do Mail')
        self.proteger.setChecked(cfg.get('proteger', True))
        vp.addWidget(self.proteger)
        t = QLabel('Oculta o seu endereço IP e não carrega conteúdo remoto (imagens, fontes e folhas de estilo de '
                   'fora da mensagem), para que o remetente não saiba quando você abriu o e-mail. Você pode carregar '
                   'o conteúdo de uma mensagem com o botão “Carregar Conteúdo Remoto”.')
        t.setWordWrap(True)
        t.setStyleSheet(f'color: {css(cores()["sub"])};')
        vp.addWidget(t)
        vp.addStretch(1)
        self.abas.addTab(pr, 'Privacidade')
        # Visualização
        vi = QWidget()
        fv = QFormLayout(vi)
        fv.setLabelAlignment(Qt.AlignRight)
        self.previa = QComboBox()
        for n in range(0, 6):
            self.previa.addItem('Nenhuma' if n == 0 else f'{n} {"linha" if n == 1 else "linhas"}', n)
        self.previa.setCurrentIndex(cfg.get('linhas_previa', 2))
        fv.addRow('Pré-visualização da lista:', self.previa)
        self.conversas = QCheckBox('Organizar por Conversa')
        self.conversas.setChecked(cfg.get('conversas', True))
        fv.addRow('', self.conversas)
        self.categorias = QCheckBox('Mostrar Categorias na Caixa de Entrada')
        self.categorias.setChecked(cfg.get('categorias', False))
        fv.addRow('', self.categorias)
        self.lidas = QCheckBox('Marcar como lidas as mensagens ao abrir')
        self.lidas.setChecked(cfg.get('marcar_lidas', True))
        fv.addRow('', self.lidas)
        self.abas.addTab(vi, 'Visualização')
        # Escrever
        es = QWidget()
        fe = QFormLayout(es)
        fe.setLabelAlignment(Qt.AlignRight)
        self.formato = QComboBox()
        self.formato.addItem('Texto Formatado', 'formatado')
        self.formato.addItem('Texto Simples', 'simples')
        self.formato.setCurrentIndex(max(0, self.formato.findData(cfg.get('formato', 'formatado'))))
        fe.addRow('Formato da mensagem:', self.formato)
        self.abas.addTab(es, 'Escrever')
        # Assinaturas
        a = QWidget()
        ha = QHBoxLayout(a)
        self.lista_ass = QListWidget()
        self.lista_ass.setFixedWidth(190)
        self.texto_ass = QPlainTextEdit()
        self.texto_ass.setPlaceholderText('Assinatura desta conta (vai no fim das mensagens novas)')
        ha.addWidget(self.lista_ass)
        ha.addWidget(self.texto_ass, 1)
        self.abas.addTab(a, 'Assinaturas')
        self.lista_ass.currentRowChanged.connect(self._mostrar_ass)
        self._ass_ant = None
        # Regras (a janela própria, editor_regras.py)
        import editor_regras
        rg = QWidget()
        vr = QVBoxLayout(rg)
        self.regras_txt = QLabel('')
        self.regras_txt.setWordWrap(True)
        vr.addWidget(self.regras_txt)
        tr = QLabel('Regras movem, marcam como lidas, sinalizam ou mandam para o Lixo as mensagens novas da Caixa de '
                    'Entrada, pelo remetente, destinatário, assunto, corpo ou anexo. Funcionam enquanto o '
                    f'{editor_regras.nome_app()} está aberto.')
        tr.setWordWrap(True)
        tr.setStyleSheet(f'color: {css(cores()["sub"])};')
        vr.addWidget(tr)
        self.b_regras = QPushButton('Editar Regras…')
        self.b_regras.clicked.connect(self._abrir_regras)
        hr = QHBoxLayout()
        hr.addWidget(self.b_regras)
        hr.addStretch(1)
        vr.addLayout(hr)
        vr.addStretch(1)
        self.abas.addTab(rg, 'Regras')
        self._contar_regras()
        self._encher()
        b = QDialogButtonBox()
        b.addButton('Fechar', QDialogButtonBox.AcceptRole)
        b.accepted.connect(self.accept)
        v.addWidget(b)
        self.accepted.connect(self.aplicar)

    def _contar_regras(self):
        lst = getattr(self.ctl, 'regras', None) or []
        n, a = len(lst), sum(1 for r in lst if r.get('ativa', True))
        self.regras_txt.setText('Nenhuma regra.' if not n else
                                f'{n} {"regra" if n == 1 else "regras"}, {a} {"ativa" if a == 1 else "ativas"}.')

    def _abrir_regras(self):
        import editor_regras
        editor_regras.JanelaRegras(self.ctl, self).exec_()
        self._contar_regras()

    def _encher(self):
        self.lista.clear()
        self.lista_ass.clear()
        for c in self.ctl.contas():
            for l in (self.lista, self.lista_ass):
                it = QListWidgetItem(f"{c.get('descricao') or c['email']}\n{c['email']}")
                it.setData(Qt.UserRole, c['id'])
                l.addItem(it)
        if self.lista.count():
            self.lista.setCurrentRow(0)
            self.lista_ass.setCurrentRow(0)
        self.b_rem.setEnabled(self.lista.count() > 0)

    def _conta(self, cid):
        return next((c for c in self.ctl.contas() if c['id'] == cid), None)

    def _guardar_conta(self):
        if self._ant is None:
            return
        c = self._conta(self._ant)
        if not c:
            return
        c['descricao'] = self.c_desc.text().strip() or c.get('descricao')
        c['nome'] = self.c_nome.text().strip()
        c['salvar_enviadas'] = self.c_enviadas.isChecked()
        if self.c_senha.text():
            try:
                chaveiro.gravar(c['id'], 'imap', self.c_senha.text(), f"Correio: {c['email']} (IMAP e SMTP)")
            except chaveiro.SemChaveiro as e:
                QMessageBox.warning(self, 'Senha', str(e))
            self.c_senha.clear()

    def _mostrar_conta(self, i):
        self._guardar_conta()
        it = self.lista.item(i)
        c = self._conta(it.data(Qt.UserRole)) if it else None
        self._ant = c['id'] if c else None
        if not c:
            return
        self.c_desc.setText(c.get('descricao', ''))
        self.c_nome.setText(c.get('nome', ''))
        self.c_email.setText(c['email'])
        seg = dict(SEGURANCAS)
        self.c_imap.setText(f"{c['imap'][0]}:{c['imap'][1]} ({seg.get(c['imap'][2], c['imap'][2])})")
        self.c_smtp.setText(f"{c['smtp'][0]}:{c['smtp'][1]} ({seg.get(c['smtp'][2], c['smtp'][2])})")
        self.c_enviadas.setChecked(c.get('salvar_enviadas', True))
        po = oauth.provedor_de(c)
        for w in (self.c_senha, self.fc.labelForField(self.c_senha)):
            w.setVisible(po is None)
        for w in (self.c_oauth, self.fc.labelForField(self.c_oauth)):
            w.setVisible(po is not None)
        if po:
            self.c_oauth_txt.setText(f"{oauth.PROVEDORES[po]['nome']}, no navegador (OAuth2)")
        self.c_estado.setText('')

    def _reentrar(self, abrir=None):
        """Entrar de novo (refresh token revogado ou vencido): a mesma entrada no navegador, com o endereço já
        sugerido; grava o refresh token novo e pede uma sincronização."""
        if self._reentrada:
            self._reentrada.cancelar()
            return
        c = self._conta(self._ant) if self._ant else None
        po = oauth.provedor_de(c) if c else None
        if not po:
            return
        try:
            entrada = oauth.Entrada(po, dica=c['email'], abrir=abrir or getattr(self, 'abrir_navegador', None))
        except oauth.ErroOAuth as e:
            diario.erro(f'entrar de novo: {e}') or self.c_estado.setText(str(e))
            return
        self._reentrada = entrada
        self.b_reentrar.setText('Cancelar')
        self.c_estado.setText('Continue no navegador: entre na sua conta e volte ao Mail.')

        def fim(res, erro):
            if self._reentrada is entrada:
                self._reentrada = None
            self.b_reentrar.setText('Entrar de novo')
            if erro:
                diario.erro(f'entrar de novo: {erro}') or self.c_estado.setText(erro)
                return
            if res['email'].lower() != c['email'].lower():
                self.c_estado.setText(f"Você entrou com outra conta ({res['email']}). Entre com {c['email']}.")
                return
            try:
                oauth.guardar_refresh(c, res['refresh'])
            except chaveiro.SemChaveiro as e:
                self.c_estado.setText(str(e))
                return
            oauth.lembrar(c['id'], res['acesso'], res['validade'])
            self.c_estado.setText('Pronto: a conta voltou a funcionar.')
            if hasattr(self.ctl, 'sincronizar'):
                self.ctl.sincronizar(c['id'])
        self._sinal = em_fundo(entrada.executar, fim)

    def _mostrar_ass(self, i):
        if self._ass_ant:
            c = self._conta(self._ass_ant)
            if c:
                c['assinatura'] = self.texto_ass.toPlainText().strip()
        it = self.lista_ass.item(i)
        c = self._conta(it.data(Qt.UserRole)) if it else None
        self._ass_ant = c['id'] if c else None
        self.texto_ass.setPlainText((c or {}).get('assinatura', ''))

    def _adicionar(self):
        self._guardar_conta()
        self.ctl.adicionar_conta(self)
        self._ant = None
        self._encher()

    def _remover(self):
        it = self.lista.currentItem()
        if not it:
            return
        c = self._conta(it.data(Qt.UserRole))
        r = QMessageBox.question(self, 'Remover Conta', f'Tem certeza de que deseja remover a conta “{c["email"]}”?'
                                 '\n\nAs mensagens continuam no servidor; a cópia local e a senha no chaveiro são '
                                 'apagadas.', QMessageBox.Cancel | QMessageBox.Ok, QMessageBox.Cancel)
        if r == QMessageBox.Ok:
            self._ant = None
            self._ass_ant = None
            self.ctl.remover_conta(c['id'])
            self._encher()

    def aplicar(self):
        self._guardar_conta()
        self._mostrar_ass(self.lista_ass.currentRow())
        cfg = self.ctl.cfg
        cfg['intervalo'] = self.intervalo.currentData()
        cfg['notificar'] = self.notificar.currentData()
        cfg['proteger'] = self.proteger.isChecked()
        cfg['linhas_previa'] = self.previa.currentData()
        cfg['conversas'] = self.conversas.isChecked()
        cfg['categorias'] = self.categorias.isChecked()
        cfg['marcar_lidas'] = self.lidas.isChecked()
        cfg['formato'] = self.formato.currentData()
        self.ctl.gravar_cfg()
        self.ctl.ajustes_mudaram()
