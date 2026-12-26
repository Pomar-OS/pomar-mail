"""Janelas das Regras do Correio (Correio ▸ Regras…, Ajustes ▸ Regras e "Criar Regra a Partir desta Mensagem…") e o
andamento das operações longas (Aplicar Agora, Apagar Todas as Mensagens, Esvaziar o Lixo), com o botão Parar.

A lógica (condições, ações, arquivo) fica em regras.py; aqui só a interface, no jeito dos Ajustes ▸ Regras do Mail:
a lista na ordem em que as regras rodam (arrastar ou ▲ ▼), a caixa de ligar/desligar de cada uma, Adicionar,
Editar, Apagar e Aplicar Agora."""
import copy
import threading

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                             QProgressDialog, QPushButton, QVBoxLayout, QWidget)

import motor
import regras as R
from visual import cores, css

def nome_app():
    try:
        import marca
        return marca.nome('mail', 'Correio')
    except Exception:
        return 'Correio'


ESPECIAIS = {'inbox': 'Caixa de Entrada', 'sent': 'Enviadas', 'drafts': 'Rascunhos', 'trash': 'Lixo',
             'junk': 'Lixo Eletrônico', 'archive': 'Arquivo', 'all': 'Todos os E-mails'}


def _nome_conta(ctl, cid):
    c = ctl.conta(cid) if cid else None
    return (c.get('descricao') or c['email']) if c else ''


def rotulo_pasta(ctl, cid, nome):
    p = ctl.banco.pasta(cid, nome) if cid else None
    if p and p.get('especial') in ESPECIAIS:
        return ESPECIAIS[p['especial']]
    d = (p or {}).get('delim') or '/'
    return (nome or '').replace(d, ' ▸ ')


def encher_caixas(combo, ctl, cid, atual=None):
    """As caixas da conta, na árvore da barra lateral (recuadas); os grupos \\Noselect não entram."""
    combo.clear()

    def andar(nos, nivel):
        for n in nos:
            p = n['pasta']
            if p:
                combo.addItem('    ' * nivel + (ESPECIAIS.get(p.get('especial') or '') or n['rotulo']), p['nome'])
            andar(n['filhos'], nivel + (1 if p else 0))
    andar(motor.arvore_pastas(ctl.banco.pastas(cid)), 0)
    if atual:
        i = combo.findData(atual)
        if i < 0:                          # a caixa sumiu do servidor: fica visível, para a pessoa trocar
            combo.addItem(f'{atual} (não existe mais)', atual)
            i = combo.count() - 1
        combo.setCurrentIndex(i)


# ---------------------------------------------------------------- andamento (operações longas)

class Andamento(QProgressDialog):
    """Roda pedidos [(conta, nome, args)] um depois do outro no trabalhador de cada conta, com barra e Parar.
    ao_fim(resultados, erros) volta na linha da janela."""

    def __init__(self, pai, ctl, titulo, texto, pedidos, ao_fim):
        super().__init__(texto, 'Parar', 0, 0, pai)
        self.setObjectName('andamento')
        self.setWindowTitle(titulo)
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumDuration(300)
        self.setAutoClose(False)
        self.setAutoReset(False)
        self.setMinimumWidth(380)
        self.ctl, self.texto, self.ao_fim = ctl, texto, ao_fim
        self.pedidos = list(pedidos)
        self.resultados, self.erros = [], []
        self.parar = threading.Event()
        self.canceled.connect(self._parar)
        self.setValue(0)
        self._proximo()

    def _parar(self):
        self.parar.set()
        self.setLabelText('Parando depois deste lote…')

    def _proximo(self):
        if not self.pedidos or self.parar.is_set():
            self.close()
            self.ao_fim(self.resultados, self.erros)
            self.deleteLater()
            return
        cid, nome, args = self.pedidos.pop(0)
        self._conta = _nome_conta(self.ctl, cid)
        self.ctl.pedir_longo(cid, nome, *args, parar=self.parar, ao_andar=self._andou, ao_fim=self._fim)

    def _andou(self, feitas, total):
        if self.parar.is_set():
            return
        self.setMaximum(max(total, 1))
        self.setValue(min(feitas, max(total, 1)))
        self.setLabelText(f'{self.texto}\n{feitas} de {total}' + (f' ({self._conta})' if self._conta else ''))

    def _fim(self, res, erro):
        if erro:
            self.erros.append(f'{self._conta}: {erro}' if self._conta else erro)
        elif res is not None:
            self.resultados.append(res)
        self._proximo()


# ---------------------------------------------------------------- editar uma regra

class EditarRegra(QDialog):
    def __init__(self, pai, ctl, regra=None):
        super().__init__(pai)
        self.ctl = ctl
        self.setObjectName('editar_regra')
        self.setWindowTitle('Regra')
        self.setMinimumWidth(640)
        r = copy.deepcopy(regra) if regra else dict(id=R.novo_id(), nome='', ativa=True, conta='', todas=True,
                                                    condicoes=[dict(campo='de', op='contem', valor='')],
                                                    acoes=[dict(tipo='mover', pasta='')], parar=False)
        self._id = r['id']
        v = QVBoxLayout(self)
        f = QFormLayout()
        f.setLabelAlignment(Qt.AlignRight)
        self.nome = QLineEdit(r.get('nome', ''))
        self.nome.setPlaceholderText('Por exemplo: Recibos da loja')
        f.addRow('Descrição:', self.nome)
        self.conta = QComboBox()
        self.conta.addItem('Todas as contas', '')
        for c in ctl.contas():
            self.conta.addItem(c.get('descricao') or c['email'], c['id'])
        self.conta.setCurrentIndex(max(0, self.conta.findData(r.get('conta', ''))))
        f.addRow('Conta:', self.conta)
        v.addLayout(f)
        h = QHBoxLayout()
        h.addWidget(QLabel('Se'))
        self.todas = QComboBox()
        self.todas.addItems(['todas', 'qualquer uma'])
        self.todas.setCurrentIndex(0 if r.get('todas', True) else 1)
        h.addWidget(self.todas)
        h.addWidget(QLabel('das seguintes condições forem atendidas:'))
        h.addStretch(1)
        v.addLayout(h)
        self.conds = QVBoxLayout()
        v.addLayout(self.conds)
        for c in r.get('condicoes') or [dict(campo='de', op='contem', valor='')]:
            self.add_cond(c)
        v.addWidget(QLabel('Faça o seguinte:'))
        self.acoes = QVBoxLayout()
        v.addLayout(self.acoes)
        for a in r.get('acoes') or [dict(tipo='mover', pasta='')]:
            self.add_acao(a)
        self.parar = QCheckBox('Parar de avaliar outras regras')
        self.parar.setChecked(bool(r.get('parar')))
        self.ativa = QCheckBox('Regra ativa')
        self.ativa.setChecked(bool(r.get('ativa', True)))
        v.addWidget(self.parar)
        v.addWidget(self.ativa)
        dica = QLabel(f'As regras agem nas mensagens novas da Caixa de Entrada enquanto o {nome_app()} está aberto. '
                      '“Corpo” procura no texto já baixado da mensagem.')
        dica.setWordWrap(True)
        dica.setStyleSheet(f'color: {css(cores()["sub"])};')
        v.addWidget(dica)
        self.erro = QLabel('')
        self.erro.setObjectName('erro')
        self.erro.setWordWrap(True)
        self.erro.setStyleSheet('color: #ff453a;')
        self.erro.hide()
        v.addWidget(self.erro)
        bb = QDialogButtonBox()
        bb.addButton('Cancelar', QDialogButtonBox.RejectRole)
        self.b_ok = bb.addButton('OK', QDialogButtonBox.AcceptRole)
        self.b_ok.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.conta.currentIndexChanged.connect(lambda _: self._conta_mudou())

    @staticmethod
    def _mais_menos(lay, w, novo):
        mais, menos = QPushButton('+'), QPushButton('−')
        for b in (mais, menos):
            b.setFixedWidth(28)
        mais.clicked.connect(lambda: novo())
        menos.clicked.connect(lambda: (lay.count() > 1) and (lay.removeWidget(w), w.deleteLater()))
        return mais, menos

    def add_cond(self, c=None):
        c = c or dict(campo='de', op='contem', valor='')
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        campo, op, valor = QComboBox(), QComboBox(), QLineEdit(str(c.get('valor', '')))
        for k, n in R.CAMPOS:
            campo.addItem(n, k)
        for k, n in R.OPS:
            op.addItem(n, k)
        campo.setCurrentIndex(max(0, campo.findData(c.get('campo'))))
        op.setCurrentIndex(max(0, op.findData(c.get('op'))))

        def ajustar(*_):
            k = campo.currentData()
            op.setVisible(k in R.COM_VALOR)
            valor.setVisible(k in R.COM_VALOR)
            valor.setPlaceholderText({'de': 'nome ou endereço', 'para': 'nome ou endereço'}.get(k, ''))
        campo.currentIndexChanged.connect(ajustar)
        ajustar()
        for x in (campo, op):
            h.addWidget(x)
        h.addWidget(valor, 1)
        for b in self._mais_menos(self.conds, w, self.add_cond):
            h.addWidget(b)
        w.campos = (campo, op, valor)
        self.conds.addWidget(w)
        return w

    def add_acao(self, a=None):
        a = a or dict(tipo='lida')
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        tipo, pasta, cor = QComboBox(), QComboBox(), QComboBox()
        for k, n in R.ACOES:
            tipo.addItem(n, k)
        tipo.setCurrentIndex(max(0, tipo.findData(a.get('tipo'))))
        for _k, nome, _hex, i in motor.CORES_BANDEIRA:
            cor.addItem(nome, i)
        cor.setCurrentIndex(max(0, cor.findData(int(a.get('cor') or 0))))
        pasta.setMinimumWidth(240)
        w.pasta_salva = a.get('pasta') or ''

        def ajustar(*_):
            k = tipo.currentData()
            pasta.setVisible(k == 'mover')
            cor.setVisible(k == 'sinalizar')
        tipo.currentIndexChanged.connect(ajustar)
        ajustar()
        h.addWidget(tipo)
        h.addWidget(pasta, 1)
        h.addWidget(cor, 1)
        for b in self._mais_menos(self.acoes, w, self.add_acao):
            h.addWidget(b)
        w.campos = (tipo, pasta, cor)
        self.acoes.addWidget(w)
        self._encher_pasta(w)
        return w

    def _encher_pasta(self, w):
        _tipo, pasta, _cor = w.campos
        cid = self.conta.currentData()
        atual = pasta.currentData() if pasta.count() else w.pasta_salva
        if cid:
            pasta.setEnabled(True)
            encher_caixas(pasta, self.ctl, cid, atual)
        else:
            pasta.clear()
            pasta.addItem('Escolha uma conta acima', '')
            pasta.setEnabled(False)

    def _conta_mudou(self):
        for i in range(self.acoes.count()):
            w = self.acoes.itemAt(i).widget()
            if w is not None and hasattr(w, 'campos'):
                w.pasta_salva = ''
                w.campos[1].clear()
                self._encher_pasta(w)

    def _linhas(self, lay):
        return [w for w in (lay.itemAt(i).widget() for i in range(lay.count()))
                if w is not None and hasattr(w, 'campos') and not w.property('removida')]

    def regra(self):
        conds = []
        for w in self._linhas(self.conds):
            c, o, val = w.campos
            d = dict(campo=c.currentData(), op=o.currentData(), valor=val.text().strip())
            conds.append(d)
        acoes = []
        for w in self._linhas(self.acoes):
            t, p, c = w.campos
            d = dict(tipo=t.currentData())
            if d['tipo'] == 'mover':
                d['pasta'] = p.currentData() or ''
            if d['tipo'] == 'sinalizar':
                d['cor'] = c.currentData() or 0
            acoes.append(d)
        nome = self.nome.text().strip()
        r = dict(id=self._id, nome=nome, ativa=self.ativa.isChecked(), conta=self.conta.currentData() or '',
                 todas=self.todas.currentIndex() == 0, condicoes=conds, acoes=acoes, parar=self.parar.isChecked())
        if not nome:
            r['nome'] = R.resumo(r)[3:60]
        return r

    def accept(self):
        e = R.validar(self.regra())
        if e:
            self.erro.setText(e)
            self.erro.show()
            return
        super().accept()


# ---------------------------------------------------------------- onde aplicar agora

class EscolherCaixa(QDialog):
    """Aplicar Agora: em qual caixa (a Caixa de Entrada, por padrão; numa regra de todas as contas, a de cada uma)."""

    def __init__(self, pai, ctl, regra):
        super().__init__(pai)
        self.setObjectName('aplicar_agora')
        self.setWindowTitle('Aplicar Agora')
        self.setMinimumWidth(420)
        f = QFormLayout(self)
        f.addRow(QLabel(f'Aplicar a regra “{regra.get("nome", "")}” às mensagens já baixadas de:'))
        self.c = QComboBox()
        contas = [regra['conta']] if regra.get('conta') else [c['id'] for c in ctl.contas()]
        if len(contas) > 1:
            self.c.addItem('Caixa de Entrada de todas as contas', None)
        for cid in contas:
            nome = _nome_conta(ctl, cid)
            caixas = QComboBox()
            encher_caixas(caixas, ctl, cid)
            for i in range(caixas.count()):
                self.c.addItem(f'{nome}: {caixas.itemText(i).strip()}', (cid, caixas.itemData(i)))
        f.addRow('Caixa:', self.c)
        self.contas = contas
        bb = QDialogButtonBox()
        bb.addButton('Cancelar', QDialogButtonBox.RejectRole)
        b = bb.addButton('Aplicar', QDialogButtonBox.AcceptRole)
        b.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def alvos(self, ctl):
        d = self.c.currentData()
        if d is None:
            return [(cid, ctl.banco.pasta_especial(cid, 'inbox') or 'INBOX') for cid in self.contas]
        return [tuple(d)]


def texto_resultado(resultados, erros, nome=''):
    soma = {k: sum(r.get(k, 0) for r in resultados) for k in ('vistas', 'casaram', 'movidas', 'lixo', 'marcadas')}
    n = soma['casaram']
    cab = (f'Regra “{nome}”: ' if nome else '') + (
        f'{n} de {soma["vistas"]} {"mensagem corresponde" if n == 1 else "mensagens correspondem"}.' if n else
        f'nenhuma das {soma["vistas"]} mensagens corresponde.')
    partes = []
    if soma['movidas']:
        partes.append(f'{soma["movidas"]} movida{"s" if soma["movidas"] != 1 else ""}')
    if soma['lixo']:
        partes.append(f'{soma["lixo"]} para o Lixo')
    if soma['marcadas']:
        partes.append(f'{soma["marcadas"]} marcada{"s" if soma["marcadas"] != 1 else ""}')
    junto = ', '.join(partes)
    linhas = [cab] + ([junto[:1].upper() + junto[1:] + '.'] if partes else [])
    if any(r.get('parado') for r in resultados):
        linhas.append('Parado antes do fim.')
    linhas += sorted({e for r in resultados for e in r.get('erros', [])}) + list(erros)
    return '\n'.join(linhas), soma


# ---------------------------------------------------------------- a janela Regras

class JanelaRegras(QDialog):
    def __init__(self, ctl, pai=None, nova=None):
        super().__init__(pai)
        self.ctl = ctl
        self.setObjectName('janela_regras')
        self.setWindowTitle('Regras')
        self.resize(720, 440)
        v = QVBoxLayout(self)
        t = QLabel('As regras rodam de cima para baixo nas mensagens novas da Caixa de Entrada. Arraste para mudar a '
                   'ordem; desmarque para desligar uma regra sem apagá-la.')
        t.setWordWrap(True)
        t.setStyleSheet(f'color: {css(cores()["sub"])};')
        v.addWidget(t)
        h = QHBoxLayout()
        self.lista = QListWidget()
        self.lista.setObjectName('lista_regras')
        self.lista.setDragDropMode(QAbstractItemView.InternalMove)
        self.lista.setDefaultDropAction(Qt.MoveAction)
        self.lista.setSelectionMode(QAbstractItemView.SingleSelection)
        self.lista.setWordWrap(True)
        self.lista.setAlternatingRowColors(True)
        h.addWidget(self.lista, 1)
        lado = QVBoxLayout()
        self.b_add = QPushButton('Adicionar Regra…')
        self.b_edit = QPushButton('Editar…')
        self.b_del = QPushButton('Apagar')
        self.b_cima = QPushButton('▲  Subir')
        self.b_baixo = QPushButton('▼  Descer')
        self.b_aplicar = QPushButton('Aplicar Agora…')
        for b in (self.b_add, self.b_edit, self.b_del):
            lado.addWidget(b)
        lado.addSpacing(12)
        lado.addWidget(self.b_cima)
        lado.addWidget(self.b_baixo)
        lado.addSpacing(12)
        lado.addWidget(self.b_aplicar)
        lado.addStretch(1)
        h.addLayout(lado)
        v.addLayout(h)
        self.vazio = QLabel('Nenhuma regra. Clique em “Adicionar Regra…”, ou clique com o botão direito numa '
                            'mensagem e escolha “Criar Regra a Partir desta Mensagem…”.')
        self.vazio.setWordWrap(True)
        self.vazio.setStyleSheet(f'color: {css(cores()["sub"])};')
        v.addWidget(self.vazio)
        bb = QDialogButtonBox()
        bb.addButton('Fechar', QDialogButtonBox.AcceptRole)
        bb.accepted.connect(self.accept)
        v.addWidget(bb)
        self.b_add.clicked.connect(lambda: self.editar(None))
        self.b_edit.clicked.connect(lambda: self.editar(self.atual()))
        self.b_del.clicked.connect(self.apagar)
        self.b_cima.clicked.connect(lambda: self.mover(-1))
        self.b_baixo.clicked.connect(lambda: self.mover(1))
        self.b_aplicar.clicked.connect(self.aplicar_agora)
        self.lista.itemDoubleClicked.connect(lambda it: self.editar(self.atual()))
        self.lista.itemChanged.connect(self._marcou)
        self.lista.model().rowsMoved.connect(lambda *_: self._guardar_ordem())
        self.lista.currentRowChanged.connect(lambda *_: self._botoes())
        self.ultimo_resultado = None
        self._encher()
        if nova is not None:
            from PyQt5.QtCore import QTimer
            QTimer.singleShot(0, lambda: self.editar(None, base=nova))

    # ---------- lista
    def _encher(self, sel=None):
        self.lista.blockSignals(True)
        self.lista.clear()
        nomes = {c['id']: c.get('descricao') or c['email'] for c in self.ctl.contas()}
        for r in self.ctl.regras:
            it = QListWidgetItem(f"{r['nome']}\n{R.resumo(r, nomes, lambda cid, p: rotulo_pasta(self.ctl, cid, p))}")
            it.setData(Qt.UserRole, r['id'])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsDragEnabled)
            it.setCheckState(Qt.Checked if r.get('ativa', True) else Qt.Unchecked)
            self.lista.addItem(it)
            if r['id'] == sel:
                self.lista.setCurrentItem(it)
        self.lista.blockSignals(False)
        if self.lista.currentRow() < 0 and self.lista.count():
            self.lista.setCurrentRow(0)
        self.vazio.setVisible(not self.ctl.regras)
        self._botoes()

    def _botoes(self):
        tem = self.atual() is not None
        i = self.lista.currentRow()
        for b in (self.b_edit, self.b_del, self.b_aplicar):
            b.setEnabled(tem)
        self.b_cima.setEnabled(tem and i > 0)
        self.b_baixo.setEnabled(tem and i < self.lista.count() - 1)

    def atual(self):
        it = self.lista.currentItem()
        if not it:
            return None
        return next((r for r in self.ctl.regras if r['id'] == it.data(Qt.UserRole)), None)

    def _gravar(self, lst, sel=None):
        self.ctl.gravar_regras(lst)
        self._encher(sel)

    def _marcou(self, it):
        lst = copy.deepcopy(self.ctl.regras)
        for r in lst:
            if r['id'] == it.data(Qt.UserRole):
                r['ativa'] = it.checkState() == Qt.Checked
        self.ctl.gravar_regras(lst)

    def _guardar_ordem(self):
        ordem = [self.lista.item(i).data(Qt.UserRole) for i in range(self.lista.count())]
        por = {r['id']: r for r in self.ctl.regras}
        sel = (self.atual() or {}).get('id')
        self._gravar([copy.deepcopy(por[i]) for i in ordem if i in por], sel)

    # ---------- ações
    def editar(self, regra, base=None):
        d = EditarRegra(self, self.ctl, regra or base)
        self._editor = d
        if not d.exec_():
            return None
        nova = d.regra()
        lst = copy.deepcopy(self.ctl.regras)
        i = next((k for k, r in enumerate(lst) if r['id'] == nova['id']), None)
        if i is None:
            lst.append(nova)
        else:
            lst[i] = nova
        self._gravar(lst, nova['id'])
        return nova

    def apagar(self):
        r = self.atual()
        if not r:
            return
        b = QMessageBox(QMessageBox.Warning, 'Apagar Regra', f'Tem certeza de que deseja apagar a regra “{r["nome"]}”?',
                        parent=self)
        b.setObjectName('confirmar_apagar_regra')
        sim = b.addButton('Apagar', QMessageBox.DestructiveRole)
        cancelar = b.addButton('Cancelar', QMessageBox.RejectRole)
        b.setDefaultButton(cancelar)
        b.exec_()
        if b.clickedButton() is sim:
            self._gravar([copy.deepcopy(x) for x in self.ctl.regras if x['id'] != r['id']])

    def mover(self, d):
        i = self.lista.currentRow()
        j = i + d
        lst = copy.deepcopy(self.ctl.regras)
        if i < 0 or not 0 <= j < len(lst):
            return
        lst[i], lst[j] = lst[j], lst[i]
        self._gravar(lst, lst[j]['id'])

    def aplicar_agora(self):
        r = self.atual()
        if not r:
            return
        d = EscolherCaixa(self, self.ctl, r)
        self._escolha = d
        if not d.exec_():
            return
        alvo = dict(copy.deepcopy(r), ativa=True)          # desligada também roda quando é pedido
        pedidos = [(cid, 'aplicar_regras', ([alvo], pasta, None)) for cid, pasta in d.alvos(self.ctl)]

        def fim(res, erros):
            txt, soma = texto_resultado(res, erros, r['nome'])
            self.ultimo_resultado = (soma, txt)
            b = QMessageBox(QMessageBox.Information, 'Aplicar Agora', txt, parent=self)
            b.setObjectName('resultado_regras')
            b.exec_()
        self._andamento = Andamento(self, self.ctl, 'Aplicar Agora', f'Aplicando “{r["nome"]}”…', pedidos, fim)
