#!/usr/bin/env python3
"""Testes do Correio, sem tela e SEM REDE: servidores IMAP/SMTP falsos em 127.0.0.1 (servidor_falso.py), chaveiro
na memória, e uma trava que recusa qualquer conexão fora de 127.0.0.1 (e conta as tentativas).
Uso: python3 teste_correio.py [caminho/do/correio.py]     SO=trecho filtra os casos; DEPURAR=1 mostra o erro."""
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import traceback
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

TMP = tempfile.mkdtemp(prefix='teste-correio-')
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['HOME'] = TMP
os.environ['XDG_DATA_HOME'] = os.path.join(TMP, 'dados')
os.environ['XDG_CONFIG_HOME'] = os.path.join(TMP, 'config')
os.environ['XDG_CACHE_HOME'] = os.path.join(TMP, 'cache')
os.environ['XDG_STATE_HOME'] = os.path.join(TMP, 'estado')
os.environ['MACBOOK_APARENCIA'] = 'claro'
os.environ['POMAR_CORREIO_CHAVEIRO'] = 'memoria'
os.environ['MACBOOK_CORREIO_SERVIDOR'] = 'teste-correio-' + str(os.getpid())
os.environ.pop('DBUS_SESSION_BUS_ADDRESS', None)          # nada de notificações de verdade
for _v in ('http_proxy', 'https_proxy', 'all_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'):
    os.environ.pop(_v, None)                              # o OAuth falso é em 127.0.0.1, sem proxy
APP = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name('correio.py')).resolve()
AQUI = Path(__file__).resolve().parent
for p in (str(AQUI), '/usr/local/share/pomar/correio', str(APP.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)
SENHA = 'S3nh@-de-teste-' + str(os.getpid())

# ---------------------------------------------------------------- trava de rede: só 127.0.0.1
TENTATIVAS = []
_connect, _connect_ex, _cc, _gai = socket.socket.connect, socket.socket.connect_ex, socket.create_connection, \
    socket.getaddrinfo


def _local(endereco):
    host = endereco[0] if isinstance(endereco, tuple) else endereco
    return isinstance(host, str) and (host in ('127.0.0.1', 'localhost', '::1') or host.startswith('/'))


def _connect_trava(self, endereco):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _local(endereco):
        TENTATIVAS.append(endereco)
        raise ConnectionRefusedError('teste: rede bloqueada')
    return _connect(self, endereco)


def _connect_ex_trava(self, endereco):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _local(endereco):
        TENTATIVAS.append(endereco)
        return 111
    return _connect_ex(self, endereco)


def _gai_trava(host, *a, **k):
    if host not in (None, '127.0.0.1', 'localhost', '::1'):
        TENTATIVAS.append((host, 'dns'))
        raise socket.gaierror('teste: rede bloqueada')
    return _gai(host, *a, **k)


socket.socket.connect = _connect_trava
socket.socket.connect_ex = _connect_ex_trava
socket.getaddrinfo = _gai_trava

casos = []


def caso(f):
    casos.append(f)
    return f


def main():
    from PyQt5.QtCore import QPoint, QPointF, Qt, QTimer
    from PyQt5.QtGui import QWheelEvent
    from PyQt5.QtWidgets import QAbstractButton, QApplication, QMessageBox
    app = QApplication(sys.argv)
    spec = spec_from_file_location('correio', str(APP), loader=SourceFileLoader('correio', str(APP)))
    K = module_from_spec(spec)
    spec.loader.exec_module(K)
    import amostras
    import banco as B
    import chaveiro
    import html_seguro as HS
    import leitor as L
    import mime
    import motor
    import oauth
    import servidor_falso as SF
    import compor as CP
    # caixas de diálogo não bloqueiam os testes
    respostas = {'question': QMessageBox.Yes}
    QMessageBox.question = staticmethod(lambda *a, **k: respostas['question'])
    avisos = []
    QMessageBox.warning = staticmethod(lambda *a, **k: avisos.append(a[2] if len(a) > 2 else '') or QMessageBox.Ok)
    notificacoes = []

    def esperar(cond, t=8.0):
        fim = time.time() + t
        while time.time() < fim:
            app.processEvents()
            try:
                if cond():
                    return True
            except Exception:
                pass
            time.sleep(0.02)
        return False

    n = [0]

    def ambiente(popular=True, **kw):
        """Servidores falsos + controle + janela, com uma conta 'Outra' em 127.0.0.1."""
        n[0] += 1
        imap = SF.ImapFalso(senha=SENHA, **kw).iniciar()
        smtp = SF.SmtpFalso(senha=SENHA).iniciar()
        if popular:
            amostras.popular(imap)
        d = os.path.join(TMP, f'amb{n[0]}')
        os.makedirs(d)
        ctl = K.Controle(banco=B.Banco(os.path.join(d, 'c.db')), cfg_arq=os.path.join(d, 'cfg.json'))
        ctl.notificar = lambda t, c, i=None: notificacoes.append((t, c, i))
        conta = dict(id=f'c{n[0]}', provedor='outra', descricao='Exemplo', nome='Ana Lima',
                     email='ana@exemplo.test', usuario='ana@exemplo.test', imap=['127.0.0.1', imap.porta, 'nenhuma'],
                     smtp=['127.0.0.1', smtp.porta, 'nenhuma'], auth='senha', salvar_enviadas=True,
                     assinatura='Ana Lima\nExemplo Ltda.')
        chaveiro.gravar(conta['id'], 'imap', SENHA)
        ctl.contas().append(conta)
        ctl.gravar_cfg()
        j = K.Janela(ctl)
        j.resize(1200, 740)
        j.show()
        ctl.iniciar()
        assert esperar(lambda: ctl.ultima.get(conta['id']), 15), 'a primeira sincronização não terminou'
        esperar(lambda: not j.recarga.isActive(), 2)
        app.processEvents()
        return imap, smtp, ctl, j, conta

    def fechar(imap, smtp, ctl, j):
        ctl.parar()
        j.close()
        imap.parar()
        smtp.parar()

    def linha_com(j, trecho):
        for i in range(j.lista.count()):
            g = j.lista.item(i).data(Qt.UserRole)
            if trecho in (g['msg']['assunto'] or ''):
                return i, g
        return None, None

    # ------------------------------------------------------------ casos sem rede
    @caso
    def mime_cabecalhos_conversas_e_categorias():
        msgs = [mime.ler(d) for _, d, _ in amostras.conjunto()]
        enc = next(m for m in msgs if m['de_email'] == 'joao@exemplo.test')
        assert enc['assunto'] == 'Reunião de planejamento — ações', enc['assunto']
        assert enc['de_nome'] == 'João Conceição' and 'reunião de planejamento será às 14h' in enc['texto']
        almoco = [m for m in msgs if 'Almoço' in m['assunto']]
        assert len({m['fio'] for m in almoco}) == 1, 'a conversa não agrupou'
        news = next(m for m in msgs if 'Liquidação' in m['assunto'])
        assert news['categoria'] == 'promocoes' and news['html'] and news['lista']
        ped = next(m for m in msgs if 'pedido' in m['assunto'])
        assert ped['categoria'] == 'transacoes', ped['categoria']
        rel = next(m for m in msgs if 'Relatório' in m['assunto'])
        assert [a['nome'] for a in rel['anexos']] == ['Relatório Q4.pdf', 'foto da reunião.png']
        assert rel['previa'].startswith('Ana, segue o relatório'), rel['previa']
        assert mime.parte_bruta(amostras.conjunto()[4][1], rel['anexos'][1]['secao']) == amostras.PNG_1PX
        assert mime.nome_seguro('../../etc/passwd') == 'passwd'

    @caso
    def resposta_encaminhar_e_mailto():
        m = mime.ler(amostras.conjunto()[4][1])
        para, cc, assunto, corpo, irt, refs = mime.resposta(m, ['ana@exemplo.test'], todos=True)
        assert para == [('Carlos Mendes', 'carlos@empresa.test')] and cc == [('Bia Souza', 'bia@exemplo.test')]
        assert assunto.startswith('Re: ') and 'Carlos Mendes escreveu:' in corpo and '> Ana, segue' in corpo
        assert irt == m['msgid'] and m['msgid'] in refs
        a, c = mime.encaminhar(m)
        assert a.startswith('Fwd: ') and 'Início da mensagem encaminhada' in c
        d = mime.mailto('mailto:bia@exemplo.test,carlos@empresa.test?subject=Ol%C3%A1%20a%20todos&cc=joao@'
                        'exemplo.test&body=Linha%201%0ALinha%202')
        assert d['para'] == 'bia@exemplo.test, carlos@empresa.test' and d['assunto'] == 'Olá a todos'
        assert d['cc'] == 'joao@exemplo.test' and d['corpo'] == 'Linha 1\nLinha 2', d

    @caso
    def html_seguro_sem_script_e_sem_remoto():
        h, bloq, urls, _ = HS.limpar(amostras.newsletter_html())
        baixo = h.lower()
        for proibido in ('<script', '<iframe', '<form', '<input', 'onload', 'http-equiv', '<link', '@import',
                         'rastreio.test', 'cdn.loja.test'):
            assert proibido not in baixo, f'sobrou {proibido}'
        assert bloq >= 15 and not urls
        assert 'href="https://loja.test/oferta/0?utm_source=email"' in h, 'links devem continuar'
        h2, _, urls2, _ = HS.limpar(amostras.newsletter_html(), remoto=True)
        assert 'https://cdn.loja.test/logo.png' in urls2 and 'remoto:' in h2 and 'cdn.loja.test' not in h2
        assert 'javascript' not in HS.limpar('<a href="javascript:alert(1)">x</a>')[0]
        assert 'cid:convite' in HS.limpar('<img src="cid:convite">')[0]

    @caso
    def chaveiro_sem_senha_em_arquivo():
        assert isinstance(chaveiro.atual(), chaveiro.Memoria)
        chaveiro.gravar('x1', 'imap', 'segredo-123')
        assert chaveiro.ler('x1', 'imap') == 'segredo-123'
        chaveiro.apagar('x1')
        assert chaveiro.ler('x1', 'imap') is None
        ss = chaveiro.SecretService()
        assert ss._attrs('c', 'imap') == {'application': 'pomar-correio', 'conta': 'c', 'tipo': 'imap'}

    @caso
    def banco_busca_fts_e_inteligente():
        b = B.Banco(os.path.join(TMP, 'busca.db'))
        b.gravar_pasta('c', 'INBOX', '/', 'inbox')
        for i, (_, d, f) in enumerate(amostras.conjunto(), 1):
            lido = mime.ler(d)
            ident = b.gravar_cabecalho('c', 'INBOX', i, lido, ' '.join(f), len(d))
            b.gravar_corpo(ident, lido, d)
        assert [m['assunto'] for m in b.buscar('assunto:relatorio')] == ['Relatório trimestral e fotos da reunião']
        assert b.buscar('de:carlos') and b.buscar('planejamento') and not b.buscar('xyzinexistente')
        assert b.buscar('reuniao'), 'a busca devia ignorar acentos'
        s = b.sugestoes('bia')
        assert ('Bia Souza', 'bia@exemplo.test') in s['pessoas'], s
        r = b.inteligente([dict(campo='sinalizada'), dict(campo='anexo')], todas=True)
        assert [m['assunto'] for m in r] == ['Relatório trimestral e fotos da reunião']
        r = b.inteligente([dict(campo='de', op='contem', valor='loja'), dict(campo='de', op='contem',
                                                                             valor='feira')], todas=False)
        assert len(r) == 2
        assert b.consulta_fts('de:"a b" x') == 'de : ("a"* "b"*) AND ("x"*)'

    @caso
    def utf7_e_fetch():
        assert motor.utf7_codificar('Notícias') == 'Not&AO0-cias' and motor.utf7_decodificar('Not&AO0-cias') == \
            'Notícias'
        assert motor.conjunto([1, 2, 3, 7, 9, 10]) == '1:3,7,9:10'
        r = motor.ler_fetch([(b'1 (UID 5 RFC822.SIZE 10 BODY[HEADER] {3}', b'abc'), b' FLAGS (\\Seen))',
                             b'2 (UID 6 FLAGS ())'])
        assert r[0]['uid'] == 5 and r[0]['flags'] == '\\Seen' and r[0]['corpo'] == b'abc' and r[1]['uid'] == 6
        assert motor.bandeira_cor('\\Flagged $MailFlagBit0') == 1 and motor.bandeira_cor('\\Seen') is None
        assert motor.ler_list(b'(\\HasNoChildren \\Sent) "/" "Itens Enviados"') == ('Itens Enviados', '/',
                                                                                   {'\\hasnochildren', '\\sent'})

    # ------------------------------------------------------------ com os servidores falsos
    @caso
    def adicionar_conta_testa_e_guarda_no_chaveiro():
        imap = SF.ImapFalso(senha=SENHA).iniciar()
        smtp = SF.SmtpFalso(senha=SENHA).iniciar()
        d = K.A.AdicionarConta()
        d.grupo.buttons()[-1].setChecked(True)          # Outra Conta de Mail…
        d._seguir()
        assert d.servidores.isVisibleTo(d)
        d.nome.setText('Ana Lima')
        d.email.setText('ana@exemplo.test')
        d.senha.setText('senha-errada')
        d.imap_host.setText('127.0.0.1')
        d.imap_porta.setValue(imap.porta)
        d.imap_seg.setCurrentIndex(2)
        d.smtp_host.setText('127.0.0.1')
        d.smtp_porta.setValue(smtp.porta)
        d.smtp_seg.setCurrentIndex(2)
        d._seguir()
        assert esperar(lambda: 'recusou' in d.estado.text()), d.estado.text()
        assert d.conta is None
        d.senha.setText(SENHA)
        d._seguir()
        assert esperar(lambda: d.conta is not None), d.estado.text()
        c = d.conta
        assert chaveiro.ler(c['id'], 'imap') == SENHA and d.senha.text() == ''
        assert 'senha' not in {k.lower() for k in c} and SENHA not in repr(c)
        assert all(SENHA not in x for x in imap.log), 'a senha apareceu no log do servidor'
        # presets
        assert motor.PROVEDORES['gmail']['imap'] == ('imap.gmail.com', 993, 'ssl')
        assert motor.PROVEDORES['icloud']['smtp'] == ('smtp.mail.me.com', 587, 'starttls')
        try:
            motor.conectar_imap(dict(id='z', email='a@b', imap=('mail.exemplo.test', 143, 'nenhuma')), 'x')
            assert False, 'aceitou conexão sem TLS fora de 127.0.0.1'
        except motor.ErroCorreio:
            pass
        imap.parar()
        smtp.parar()


    # ------------------------------------------------------------ OAuth2 (Entrar com a Microsoft / com o Google)
    paginas = []

    def navegador(url):
        """O "navegador": abre a URL de autorização (o OAuth falso aprova e redireciona para o localhost do app)."""
        def ir():
            op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                with op.open(url, timeout=10) as r:
                    paginas.append((r.status, r.read().decode('utf-8')))
            except urllib.error.HTTPError as e:
                paginas.append((e.code, e.read().decode('utf-8', 'replace')))
            except Exception as e:
                paginas.append((0, repr(e)))
        threading.Thread(target=ir, daemon=True).start()

    oa_amb = {}

    def oauth_ambiente():
        """OAuth falso + IMAP/SMTP que só aceitam os tokens emitidos por ele; presets apontados para 127.0.0.1."""
        if oa_amb:
            return oa_amb
        oa = SF.OAuthFalso(client_id='cliente-teste-ms').iniciar()
        imap = SF.ImapFalso(senha=None, token=oa.aceita).iniciar()
        smtp = SF.SmtpFalso(senha=None, token=oa.aceita).iniciar()
        cfg = os.path.join(TMP, 'oauth.json')
        with open(cfg, 'w') as f:
            f.write('{"microsoft": {"client_id": "cliente-teste-ms"}, "google": {"client_id": ""}}')
        oauth.ARQUIVOS_CONFIG[:] = [cfg]
        oauth.PROVEDORES['microsoft'].update(autorizar=oa.base + '/authorize', token=oa.base + '/token')
        motor.PROVEDORES['outlook'].update(imap=('127.0.0.1', imap.porta, 'nenhuma'),
                                           smtp=('127.0.0.1', smtp.porta, 'nenhuma'))
        oauth.instalar()
        oa_amb.update(oa=oa, imap=imap, smtp=smtp, cfg=cfg)
        return oa_amb

    def botao(d, chave):
        return next(b for b in d.grupo.buttons() if b.property('chave') == chave)

    @caso
    def oauth_entrar_com_a_microsoft_cria_a_conta():
        e = oauth_ambiente()
        oa, imap, smtp = e['oa'], e['imap'], e['smtp']
        d = K.A.AdicionarConta()
        botao(d, 'outlook').setChecked(True)
        d._seguir()
        assert d.painel_oauth.isVisibleTo(d) and not d.campos.isVisibleTo(d) and d.b_seguir not in d.botoes.buttons()
        assert d.b_oauth.text() == 'Entrar com a Microsoft' and d.b_oauth.isEnabled(), d.estado.text()
        assert not d.b_senha_app.isVisibleTo(d)
        d.abrir_navegador = navegador
        paginas.clear()
        d.b_oauth.click()
        assert esperar(lambda: d.conta is not None, 15), d.estado.text()
        c = d.conta
        assert c['email'] == 'ana@exemplo.test' and c['nome'] == 'Ana Lima', c
        assert c['auth'] == 'oauth2' and c['oauth'] == 'microsoft' and c['provedor'] == 'outlook'
        q = oa.ultimo_pedido
        assert q['code_challenge_method'] == 'S256' and len(q['code_challenge']) == 43 and q['state']
        assert q['redirect_uri'].startswith('http://localhost:') and q['redirect_uri'].endswith('/')
        assert 'IMAP.AccessAsUser.All' in q['scope'] and 'offline_access' in q['scope']
        assert paginas and paginas[0][0] == 200 and 'Pronto, pode voltar ao Mail' in paginas[0][1], paginas
        rt = chaveiro.ler(c['id'], oauth.TIPO_REFRESH)
        assert rt and rt.startswith('rt-') and rt not in repr(c)
        assert imap.logins >= 1 and smtp.logins >= 1, 'a conta não foi testada no IMAP e no SMTP'
        assert ('token', 'authorization_code', 'ok') in oa.log
        for raiz, _, arqs in os.walk(TMP):       # nenhum token em arquivo
            for a in arqs:
                try:
                    assert rt.encode() not in Path(raiz, a).read_bytes(), f'refresh token em {a}'
                except OSError:
                    pass
        e['conta'] = c

    @caso
    def oauth_renova_vencido_recusado_rotacao_e_revogado():
        e = oauth_ambiente()
        oa, smtp, c = e['oa'], e['smtp'], e.get('conta')
        assert c, 'depende do caso anterior'
        n = len(oa.log)
        t1 = motor.token_oauth(c)
        assert len(oa.log) == n, 'renovou um token ainda válido'
        # vencido na memória: renova pelo refresh token, que é trocado (rotação) no chaveiro
        rt1 = chaveiro.ler(c['id'], oauth.TIPO_REFRESH)
        oauth._cache[c['id']] = (t1, time.time() - 5)
        t2 = motor.token_oauth(c)
        assert t2 != t1 and oa.log[-1] == ('token', 'refresh_token', 'ok')
        rt2 = chaveiro.ler(c['id'], oauth.TIPO_REFRESH)
        assert rt2 != rt1 and rt2 in oa.refreshs and rt1 not in oa.refreshs
        # o servidor recusa o token (a memória ainda o acha válido): renova e tenta de novo, sem erro
        oa.expirar_acessos()
        assert motor.testar_conta(c, None)
        assert oa.log[-1] == ('token', 'refresh_token', 'ok')
        msg = mime.montar(de=[('Ana Lima', c['email'])], para='bia@exemplo.test', assunto='Por OAuth', texto='oi')
        motor.enviar(c, msg)
        assert smtp.recebidas and smtp.recebidas[-1]['para'] == ['bia@exemplo.test']
        # revogado: erro claro, pedindo "Entrar de novo"
        oa.revogar()
        oauth.esquecer(c)
        try:
            motor.conectar_imap(c)
            assert False, 'entrou com o acesso revogado'
        except oauth.Revogado as ex:
            assert 'Entrar de novo' in str(ex), ex
        # Ajustes ▸ Contas ▸ Entrar de novo
        d = os.path.join(TMP, 'amb-oauth')
        os.makedirs(d, exist_ok=True)
        ctl = K.Controle(banco=B.Banco(os.path.join(d, 'c.db')), cfg_arq=os.path.join(d, 'cfg.json'), rede=False)
        ctl.contas().append(c)
        aj = K.A.Ajustes(ctl)
        aj.abas.setCurrentIndex(1)
        aj.show()
        app.processEvents()
        assert aj.c_oauth.isVisible() and not aj.c_senha.isVisible()
        aj.abrir_navegador = navegador
        aj.b_reentrar.click()
        assert esperar(lambda: 'Pronto' in aj.c_estado.text(), 15), aj.c_estado.text()
        assert esperar(lambda: ctl.ultima.get(c['id']), 15), 'não sincronizou depois de entrar de novo'
        assert motor.testar_conta(c, None)
        ctl.parar()
        aj.close()
        # remover a conta apaga o refresh token do chaveiro
        ctl.remover_conta(c['id'])
        assert chaveiro.ler(c['id'], oauth.TIPO_REFRESH) is None and c['id'] not in oauth._cache


    def textos_lateral(j):
        r = []

        def andar(it):
            for i in range(it.childCount()):
                r.append(it.child(i).text(0))
                andar(it.child(i))
        andar(j.arvore.invisibleRootItem())
        return r

    def dirigir_dialogo(passos):
        """Responde ao diálogo modal que vai abrir (exec_ bloqueia): passos(d) roda quando ele aparece."""
        def tentar():
            d = QApplication.activeModalWidget()
            if isinstance(d, K.A.AdicionarConta):
                passos(d)
            else:
                QTimer.singleShot(50, tentar)
        QTimer.singleShot(50, tentar)

    @caso
    def oauth_conta_nova_aparece_na_janela_sem_reiniciar():
        e = oauth_ambiente()
        imap = e['imap']
        amostras.popular(imap)
        d = os.path.join(TMP, 'amb-oauth-janela')
        os.makedirs(d, exist_ok=True)
        ctl = K.Controle(banco=B.Banco(os.path.join(d, 'c.db')), cfg_arq=os.path.join(d, 'cfg.json'))
        j = K.Janela(ctl)
        j.resize(1200, 740)
        j.show()
        ctl.iniciar()
        app.processEvents()
        assert not ctl.contas()

        def passos(dlg):
            botao(dlg, 'outlook').setChecked(True)
            dlg._seguir()
            dlg.abrir_navegador = navegador
            dlg.b_oauth.click()
        dirigir_dialogo(passos)
        c = ctl.adicionar_conta(j)
        assert c, 'a conta não foi criada'
        assert esperar(lambda: 'Outlook.com' in textos_lateral(j) and 'Caixa de Entrada' in textos_lateral(j)
                       and j.lista.count() > 0, 15), (textos_lateral(j), j.lista.count())
        assert c['id'] in ctl._progresso_t, 'a sincronização não avisou o progresso (a janela só veria no fim)'
        ctl.parar()
        j.close()


    @caso
    def oauth_google_sem_permissao_de_email_erro_visivel_e_diario():
        e = oauth_ambiente()
        oa = e['oa']
        with open(e['cfg'], 'w') as f:
            f.write('{"microsoft": {"client_id": "cliente-teste-ms"}, "google": {"client_id": "cliente-teste-ms", '
                    '"client_secret": "segredo-de-teste"}}')
        oa.client_secret = 'segredo-de-teste'
        g = oauth.PROVEDORES['google']
        antes = dict(g)
        g.update(autorizar=oa.base + '/authorize', token=oa.base + '/token')
        motor.PROVEDORES['gmail'].update(imap=('127.0.0.1', e['imap'].porta, 'nenhuma'),
                                         smtp=('127.0.0.1', e['smtp'].porta, 'nenhuma'))
        try:
            # consentimento granular do Google: a caixa do Gmail desmarcada → mensagem clara, nada guardado
            oa.escopos = 'openid https://www.googleapis.com/auth/userinfo.email'
            d = K.A.AdicionarConta()
            botao(d, 'gmail').setChecked(True)
            d._seguir()
            d.show()
            d.abrir_navegador = navegador
            paginas.clear()
            avisos.clear()
            d.b_oauth.click()
            assert esperar(lambda: 'Faltou permitir' in d.estado.text(), 15), d.estado.text()
            assert d.conta is None and d.estado.objectName() == 'erro'
            assert any('Faltou permitir' in a for a in avisos), avisos             # caixa de aviso também
            assert esperar(lambda: paginas, 5) and 'Não deu certo' in paginas[0][1], paginas  # e no navegador
            assert q_ok(oa.ultimo_pedido)
            # com a permissão: entra (o client secret vai na troca)
            oa.escopos = 'openid https://mail.google.com/ https://www.googleapis.com/auth/userinfo.email'
            d.b_oauth.click()
            assert esperar(lambda: d.conta is not None, 15), d.estado.text()
            assert d.conta['oauth'] == 'google' and d.conta['provedor'] == 'gmail'
            q = oa.ultimo_pedido
            assert q.get('access_type') == 'offline' and q.get('prompt') == 'consent'
            assert 'https://mail.google.com/' in q['scope']
            d.close()
            # código inválido na troca: não é "acesso revogado"
            try:
                oauth._post(oa.base + '/token', dict(grant_type='authorization_code', code='code-invalido',
                                                     client_id='cliente-teste-ms', client_secret='segredo-de-teste',
                                                     redirect_uri='http://localhost:1/', code_verifier='x'),
                            'Google', troca=True)
                assert False
            except oauth.ErroOAuth as ex:
                assert not isinstance(ex, oauth.Revogado) and 'código da entrada' in str(ex), ex
        finally:
            g.clear()
            g.update(antes)
            oa.escopos = None
            oa.client_secret = None
            with open(e['cfg'], 'w') as f:
                f.write('{"microsoft": {"client_id": "cliente-teste-ms"}, "google": {"client_id": ""}}')
        # o diário: existe, 0600, tem os passos e nenhum segredo
        import diario
        arq = diario.caminho()
        assert os.path.isfile(arq) and (os.stat(arq).st_mode & 0o777) == 0o600, arq
        t = Path(arq).read_text()
        assert 'oauth: Google: entrada iniciada' in t and 'Faltou permitir' in t and 'imap:' in t, t[-2000:]
        assert 'segredo-de-teste' not in t and 'code-invalido' not in t
        assert not re.search(r'\b(at|rt)-\d+-', t) and not re.search(r'code-\d+-', t), 'token no diário'
        assert diario.limpar('auth=Bearer abc.def x') == 'auth=Bearer *** x'
        assert 'abc' not in diario.limpar('{"refresh_token": "abc"}')

    def q_ok(q):
        return q.get('code_challenge_method') == 'S256' and q.get('redirect_uri', '').startswith('http://localhost:')

    @caso
    def oauth_state_errado_negado_tempo_pkce_e_sem_client_id():
        e = oauth_ambiente()
        oa = e['oa']
        # state errado: recusado (400), e nada é trocado no endpoint de token
        ent = oauth.Entrada('microsoft')
        res = []

        def forjado(url):
            def ir():
                time.sleep(0.2)
                try:
                    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                        f'http://127.0.0.1:{ent.porta}/?code=code-forjado&state=outro', timeout=5)
                    res.append(200)
                except urllib.error.HTTPError as ex:
                    res.append(ex.code)
                ent.cancelar()
            threading.Thread(target=ir, daemon=True).start()
        ent.abrir = forjado
        n = len(oa.log)
        try:
            ent.executar()
            assert False, 'aceitou state errado'
        except oauth.Cancelado:
            pass
        assert res == [400] and len(oa.log) == n, (res, oa.log[n:])
        # acesso negado pela pessoa
        oa.negar = True
        try:
            oauth.Entrada('microsoft', abrir=navegador).executar()
            assert False, 'seguiu com o acesso negado'
        except oauth.Cancelado as ex:
            assert 'negado' in str(ex), ex
        finally:
            oa.negar = False
        # tempo esgotado
        t0 = time.time()
        try:
            oauth.Entrada('microsoft', abrir=lambda u: None, tempo=0.6).executar()
            assert False, 'não acabou o tempo'
        except oauth.Cancelado as ex:
            assert 'tempo' in str(ex) and time.time() - t0 < 5, ex
        # PKCE: verificador errado é recusado pelo endpoint de token
        q = dict(client_id='cliente-teste-ms', response_type='code', code_challenge_method='S256',
                 code_challenge=oauth.pkce()[1], redirect_uri='http://localhost:1/', state='x')
        code = dict(__import__('urllib.parse').parse.parse_qsl(oa.autorizar(q).split('?', 1)[1]))['code']
        try:
            oauth._post(oa.base + '/token', dict(grant_type='authorization_code', code=code, client_id=q['client_id'],
                                                 redirect_uri=q['redirect_uri'], code_verifier='errado'), 'Microsoft')
            assert False, 'aceitou PKCE errado'
        except oauth.Revogado:
            pass
        # id_token
        assert oauth.ler_id_token('x.' + oauth._b64url(b'{"email":"a@b.test"}') + '.')['email'] == 'a@b.test'
        assert oauth.ler_id_token('lixo') == {}
        # sem client ID: mensagem clara (nada de abrir o navegador nem quebrar)
        oauth.ARQUIVOS_CONFIG[:] = [os.path.join(TMP, 'nao-existe.json')]
        try:
            assert not oauth.configurado('microsoft') and not oauth.configurado('google')
            try:
                oauth.Entrada('microsoft', abrir=lambda u: (_ for _ in ()).throw(AssertionError('abriu')))
                assert False, 'sem client ID e não avisou'
            except oauth.SemClientId as ex:
                assert 'client ID' in str(ex) and 'oauth.json' in str(ex), ex
            d = K.A.AdicionarConta()
            botao(d, 'gmail').setChecked(True)
            d._seguir()
            # Google sem configuração: nada de botão; vai direto para a senha de app, com um aviso curto
            assert d.campos.isVisibleTo(d) and not d.painel_oauth.isVisibleTo(d) and d.b_seguir in d.botoes.buttons()
            assert 'não está disponível' in d.ajuda.text() and 'senha de app' in d.ajuda.text(), d.ajuda.text()
            d.reject()
            # Outlook.com sem client ID: o botão fica, desligado, com a explicação
            d = K.A.AdicionarConta()
            botao(d, 'outlook').setChecked(True)
            d._seguir()
            assert d.painel_oauth.isVisibleTo(d) and not d.b_oauth.isEnabled()
            assert 'client ID' in d.estado.text(), d.estado.text()
            d.reject()
        finally:
            oauth.ARQUIVOS_CONFIG[:] = [e['cfg']]
        # Google com client ID e sem client_secret (a cópia pública): também vai para a senha de app
        cfg2 = os.path.join(TMP, 'oauth-sem-segredo.json')
        with open(cfg2, 'w') as f:
            f.write('{"google": {"client_id": "x.apps.googleusercontent.com", "client_secret": ""}}')
        oauth.ARQUIVOS_CONFIG[:] = [cfg2]
        try:
            assert not oauth.configurado('google')
            try:
                oauth.client('google')
                assert False, 'Google sem client_secret passou'
            except oauth.SemClientId as ex:
                assert 'client_secret' in str(ex) and 'senha de app' in str(ex), ex
            d = K.A.AdicionarConta()
            botao(d, 'gmail').setChecked(True)
            d._seguir()
            assert d.provedor_oauth() is None and not d.painel_oauth.isVisibleTo(d) and d.campos.isVisibleTo(d)
            assert 'senha de app' in d.ajuda.text(), d.ajuda.text()
            d.reject()
            with open(cfg2, 'w') as f:            # com o segredo: o botão volta
                f.write('{"google": {"client_id": "x.apps.googleusercontent.com", "client_secret": "s"}}')
            d = K.A.AdicionarConta()
            botao(d, 'gmail').setChecked(True)
            d._seguir()
            assert d.provedor_oauth() == 'google' and d.painel_oauth.isVisibleTo(d) and d.b_oauth.isEnabled()
            assert d.b_senha_app.isVisibleTo(d)
            d.reject()
        finally:
            oauth.ARQUIVOS_CONFIG[:] = [e['cfg']]
        oauth.ARQUIVOS_CONFIG[:] = [os.path.join(TMP, 'nao-existe.json')]
        try:
            # conta OAuth sem refresh token no chaveiro: erro claro
            try:
                oauth.token_para(dict(id='sem-rt', email='x@exemplo.test', auth='oauth2', oauth='microsoft'))
                assert False
            except oauth.ErroOAuth as ex:
                assert 'Entrar de novo' in str(ex) or 'client ID' in str(ex), ex
        finally:
            oauth.ARQUIVOS_CONFIG[:] = [e['cfg']]
        for k in ('oa', 'imap', 'smtp'):
            e[k].parar()

    @caso
    def tls_ssl_e_starttls_com_certificado_proprio():
        crt, key = os.path.join(TMP, 'srv.crt'), os.path.join(TMP, 'srv.key')
        if not os.path.exists(crt):
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', key, '-out', crt,
                            '-days', '2', '-subj', '/CN=localhost', '-addext', 'subjectAltName=IP:127.0.0.1'],
                           check=True, capture_output=True)
        for modo, porta_seg in (('ssl', 'ssl'), ('starttls', 'starttls')):
            imap = SF.ImapFalso(senha=SENHA, tls=modo, cert=(crt, key)).iniciar()
            smtp = SF.SmtpFalso(senha=SENHA, tls=modo, cert=(crt, key)).iniciar()
            conta = dict(id='t' + modo, email='ana@exemplo.test', imap=('127.0.0.1', imap.porta, porta_seg),
                         smtp=('127.0.0.1', smtp.porta, porta_seg), ca=crt)
            assert motor.testar_conta(conta, SENHA)
            sem_ca = dict(conta, ca=None)
            try:
                motor.testar_conta(sem_ca, SENHA)
                assert False, 'aceitou certificado não confiável'
            except motor.ErroCorreio as e:
                assert 'certificado' in str(e) or 'conectar' in str(e), e
            imap.parar()
            smtp.parar()

    @caso
    def sincroniza_caixas_unificada_conversas_e_previa():
        imap, smtp, ctl, j, conta = ambiente()
        b = ctl.banco
        esp = {p['nome']: p['especial'] for p in b.pastas(conta['id'])}
        assert esp['INBOX'] == 'inbox' and esp['Sent'] == 'sent' and esp['Trash'] == 'trash' and \
            esp['Notícias'] == '', esp
        assert j.titulo.text() == 'Caixa de Entrada'
        assert j.lista.count() == 6, j.lista.count()           # 7 na entrada, 2 numa conversa
        i, g = linha_com(j, 'Almoço')
        assert g['n'] == 2 and g['nao_lida'], g
        i2, g2 = linha_com(j, 'Reunião de planejamento')
        assert g2['msg']['de_nome'] == 'João Conceição' and g2['msg']['previa'].startswith('Bom dia!')
        assert j.subtitulo.text().startswith('7 mensagens'), j.subtitulo.text()
        j.selecionar_linha(i)
        assert esperar(lambda: len(j.leitor.cartoes) == 3), 'a conversa devia ter 3 mensagens (com a enviada)'
        assert esperar(lambda: '\\Seen' in imap.caixas['INBOX'].msgs[1]['flags']), 'não marcou como lida no servidor'
        nomes = [j.arvore.topLevelItem(k).text(0) for k in range(j.arvore.topLevelItemCount())]
        assert nomes[0] == 'Favoritos' and 'Exemplo' in nomes, nomes
        assert ctl.atualizar_dock() == b.nao_lidas('inbox')
        fechar(imap, smtp, ctl, j)


    @caso
    def previas_preenchidas_so_das_visiveis_e_aviso_unico():
        # text/plain vazio com HTML: a prévia vem do HTML (sem o enchimento invisível das newsletters)
        bruto = (b'From: a@b.test\r\nTo: c@d.test\r\nSubject: x\r\nMIME-Version: 1.0\r\nContent-Type: multipart/'
                 b'alternative; boundary="b"\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\n \r\n--b\r\nContent-Type: '
                 b'text/html; charset=utf-8\r\n\r\n<html><style>p{}</style><body><p>Ol\xc3\xa1 do HTML'
                 b'\xe2\x80\x8c\xc2\xa0\xe2\x80\x8c</p></body></html>\r\n--b--\r\n')
        assert mime.ler(bruto)['previa'] == 'Olá do HTML', mime.ler(bruto)['previa']
        n_ant = motor.PREVIA_N
        motor.PREVIA_N = 0                     # nenhum corpo vem junto na sincronização
        try:
            imap, smtp, ctl, j, conta = ambiente()
        finally:
            motor.PREVIA_N = n_ant
        try:
            assert esperar(lambda: j.lista.count() >= 5)
            imap.pedidos_body.clear()
            # a lista pede as prévias que faltam (só as visíveis), com BODY.PEEK[]<0.65536>, e se refaz
            assert esperar(lambda: all(j.lista.item(i).data(Qt.UserRole)['msg']['previa']
                                       for i in range(j.lista.count())), 15), \
                [j.lista.item(i).data(Qt.UserRole)['msg']['assunto'] for i in range(j.lista.count())
                 if not j.lista.item(i).data(Qt.UserRole)['msg']['previa']]
            assert imap.pedidos_body and all(p == 'BODY.PEEK[]<0.65536>' for p in imap.pedidos_body), \
                imap.pedidos_body
            reuniao = next(j.lista.item(i).data(Qt.UserRole)['msg'] for i in range(j.lista.count())
                           if 'planejamento' in (j.lista.item(i).data(Qt.UserRole)['msg']['assunto'] or ''))
            assert 'reunião' in reuniao['previa'].lower(), reuniao['previa']
            assert '\\Seen' not in reuniao['flags'], 'a prévia marcou como lida'
            n = len(imap.pedidos_body)
            j.recarregar()
            esperar(lambda: False, 1)
            assert len(imap.pedidos_body) == n, 'pediu de novo as mesmas prévias'
            # o aviso do meio: um só, que troca o texto (nada de avisos empilhados)
            w0 = j.leitor.widget()
            for t in ('Nenhuma Mensagem', 'Nenhuma Mensagem Selecionada', 'Nenhuma Mensagem'):
                j.leitor.vazio(t)
                app.processEvents()
            from PyQt5.QtWidgets import QLabel
            vis = [l for l in j.leitor.findChildren(QLabel) if l.objectName() == 'vazio' and l.isVisible()]
            assert j.leitor.widget() is w0 and len(vis) == 1 and vis[0].text() == 'Nenhuma Mensagem', \
                [l.text() for l in vis]
            assert j.leitor.widget().testAttribute(Qt.WA_StyledBackground)
        finally:
            fechar(imap, smtp, ctl, j)


    @caso
    def barra_lateral_em_arvore_ordem_natural_e_mover_para():
        # a árvore pura (motor): aninhamento, \Noselect, ordem natural sem acento, especiais primeiro, [Gmail]
        P = [dict(nome=n, delim='/', especial=e) for n, e in [
            ('INBOX', 'inbox'), ('INBOX/10 - Cursos', ''), ('INBOX/2 - Udemy', ''), ('INBOX/4 - Linux/Basic', ''),
            ('Deleted', 'trash'), ('Deleted/1 - Velhas', ''), ('Trash', ''), ('Archive', 'archive'),
            ('Arquivo Morto', ''), ('Sent', 'sent'), ('Drafts', 'drafts'), ('Junk', 'junk'), ('Ábaco', ''),
            ('abelha', ''), ('[Gmail]/Todos', 'all'), ('[Gmail]/Importante', '')]]
        arv = motor.arvore_pastas(P)
        nomes = [n['caminho'] for n in arv]
        assert nomes[:7] == ['INBOX', 'Drafts', 'Sent', 'Junk', 'Deleted', 'Archive', '[Gmail]/Todos'], nomes
        assert nomes[7:] == ['[Gmail]', 'Ábaco', 'abelha', 'Arquivo Morto', 'Trash'], nomes
        inbox = arv[0]
        assert [f['rotulo'] for f in inbox['filhos']] == ['2 - Udemy', '4 - Linux', '10 - Cursos']
        linux = inbox['filhos'][1]
        assert linux['pasta'] is None and [f['rotulo'] for f in linux['filhos']] == ['Basic']
        assert [f['rotulo'] for f in arv[4]['filhos']] == ['1 - Velhas']
        # na janela, com um servidor que tem subpastas e um pai \Noselect
        imap = SF.ImapFalso(senha=SENHA)
        for n in ('INBOX/10 - Cursos', 'INBOX/2 - Udemy', 'INBOX/Projetos/Ativos', 'Trash/1 - Velhas',
                  'Arquivo Morto'):
            imap.caixas[n] = SF.Caixa(n)
        imap.caixas['INBOX/Projetos'] = SF.Caixa('INBOX/Projetos', noselect=True)
        imap.entregar('INBOX/2 - Udemy', amostras.conjunto()[0][1])
        imap.iniciar()
        smtp = SF.SmtpFalso(senha=SENHA).iniciar()
        d = os.path.join(TMP, 'amb-arvore')
        os.makedirs(d, exist_ok=True)
        ctl = K.Controle(banco=B.Banco(os.path.join(d, 'c.db')), cfg_arq=os.path.join(d, 'cfg.json'), rede=False)
        conta = dict(id='arv', provedor='outra', descricao='Árvore', nome='Ana', email='ana@exemplo.test',
                     usuario='ana@exemplo.test', imap=['127.0.0.1', imap.porta, 'nenhuma'],
                     smtp=['127.0.0.1', smtp.porta, 'nenhuma'], auth='senha', salvar_enviadas=True, assinatura='')
        chaveiro.gravar('arv', 'imap', SENHA)
        ctl.contas().append(conta)
        j = K.Janela(ctl)
        j.show()
        ctl.iniciar()
        try:
            assert esperar(lambda: ctl.ultima.get('arv'), 15)
            esperar(lambda: not j.recarga.isActive(), 2)
            j.encher_lateral()
            sec = next(j.arvore.topLevelItem(i) for i in range(j.arvore.topLevelItemCount())
                       if j.arvore.topLevelItem(i).text(0) == 'Árvore')
            raiz = [sec.child(i).text(0) for i in range(sec.childCount())]
            assert raiz[:6] == ['Caixa de Entrada', 'Rascunhos', 'Enviadas', 'Lixo Eletrônico', 'Lixo', 'Arquivo'], raiz
            assert raiz[6:] == ['Arquivo Morto', 'Notícias'], raiz
            cx = sec.child(0)
            filhos = [cx.child(i).text(0) for i in range(cx.childCount())]
            assert filhos == ['2 - Udemy', '10 - Cursos', 'Projetos'], filhos
            proj = cx.child(2)
            assert not (proj.flags() & Qt.ItemIsSelectable) and proj.child(0).text(0) == 'Ativos'
            assert sec.child(4).child(0).text(0) == '1 - Velhas'          # subpasta do Lixo, dentro dele
            udemy = cx.child(0)
            assert udemy.data(0, Qt.UserRole + 2) == 1                     # não lidas na subpasta
            # aberta/fechada lembrada
            assert not cx.isExpanded()
            cx.setExpanded(True)
            assert 'arv\x00INBOX' in ctl.cfg.get('lateral_abertas', [])
            j.encher_lateral()
            sec = next(j.arvore.topLevelItem(i) for i in range(j.arvore.topLevelItemCount())
                       if j.arvore.topLevelItem(i).text(0) == 'Árvore')
            assert sec.child(0).isExpanded()
            # Mover para: a mesma árvore, subpastas em submenus
            j.escolher(('pasta', 'arv', 'INBOX/2 - Udemy'))
            assert esperar(lambda: j.lista.count() == 1)
            j.lista.setCurrentRow(0)
            from PyQt5.QtWidgets import QMenu
            m = QMenu()
            j._encher_mover(m)
            tops = [a.text() for a in m.actions()]
            assert tops[:6] == ['Caixa de Entrada', 'Rascunhos', 'Enviadas', 'Lixo Eletrônico', 'Lixo', 'Arquivo'], tops
            sub = m.actions()[0].menu()
            assert sub and 'Projetos' in [a.text() for a in sub.actions()], [a.text() for a in sub.actions()]
        finally:
            ctl.parar()
            j.close()
            imap.parar()
            smtp.parar()


    @caso
    def caixas_apagar_renomear_criar_com_confirmacao():
        from PyQt5.QtWidgets import QMessageBox, QInputDialog
        imap, smtp, ctl, j, conta = ambiente()
        cid = conta['id']
        try:
            for n in ('Projetos', 'Projetos/2026', 'Projetos/2026/Março', 'Velha'):
                imap.caixas[n] = SF.Caixa(n)
            msg = lambda a: mime.montar([('X', 'x@exemplo.test')], [('Ana', 'ana@exemplo.test')], a, 'corpo').as_bytes()
            imap.entregar('Projetos', msg('P1'))
            imap.entregar('Projetos/2026', msg('P2'))
            for i in range(3):
                imap.entregar('Projetos/2026/Março', msg(f'P3-{i}'))
            imap.entregar('Velha', msg('V1'))
            ctl.ultima.pop(cid, None)
            ctl.sincronizar(cid)
            assert esperar(lambda: ctl.ultima.get(cid) and ctl.banco.pasta(cid, 'Projetos/2026/Março'), 15)
            lixo_antes = len(imap.caixas['Trash'].msgs)

            # contar no servidor (STATUS): 5 mensagens, 2 subpastas
            r = []
            ctl.pedir(cid, 'contar_caixas', 'Projetos', ao_fim=lambda x, e: r.append((x, e)))
            assert esperar(lambda: r, 8) and r[0] == ({'mensagens': 5, 'subpastas': 2}, None), r

            # especiais: recusa (no menu fica desabilitado; pela sessão, erro claro; nada muda no servidor)
            assert not j._caixa_comum(('pasta', cid, 'INBOX')) and not j._caixa_comum(('pasta', cid, 'Trash'))
            assert j._caixa_comum(('pasta', cid, 'Projetos'))
            for esp in ('INBOX', 'Sent', 'Drafts', 'Trash', 'Junk', 'Archive'):
                r = []
                ctl.pedir(cid, 'apagar_pasta', esp, ao_fim=lambda x, e: r.append(e))
                assert esperar(lambda: r, 8) and r[0] and 'caixa especial' in r[0], (esp, r)
                assert esp in imap.caixas
            avisos = []
            orig_info = QMessageBox.information
            QMessageBox.information = staticmethod(lambda *a, **k: avisos.append(a[2]))
            try:
                j.apagar_caixa(('pasta', cid, 'INBOX'))
            finally:
                QMessageBox.information = orig_info
            assert avisos and 'caixa especial' in avisos[0], avisos

            # apagar com subpastas, pela janela: a confirmação diz quantas e que vão para o Lixo
            vistos = []

            def responder(clicar):
                def tentar():
                    d = QApplication.activeModalWidget()
                    if isinstance(d, QMessageBox) and d.objectName() == 'confirmar_apagar_caixa':
                        vistos.append(d.text() + ' ' + d.informativeText())
                        b = next(b for b in d.buttons() if b.text() == clicar)
                        b.click()
                    else:
                        QTimer.singleShot(30, tentar)
                QTimer.singleShot(30, tentar)
            responder('Cancelar')
            j.apagar_caixa(('pasta', cid, 'Projetos'))
            assert esperar(lambda: vistos, 8)
            esperar(lambda: False, 0.5)
            assert 'Projetos' in imap.caixas and len(imap.caixas['Trash'].msgs) == lixo_antes   # cancelou: nada
            assert '“Projetos”' in vistos[0] and '5 mensagens' in vistos[0] and '2 subpastas' in vistos[0] \
                and 'Lixo' in vistos[0], vistos[0]
            j.escolher(('pasta', cid, 'Projetos/2026'))
            vistos.clear()
            responder('Apagar')
            j.apagar_caixa(('pasta', cid, 'Projetos'))
            assert esperar(lambda: not any(k.startswith('Projetos') for k in imap.caixas), 15), list(imap.caixas)
            assert imap.apagadas[-3:] == ['Projetos/2026/Março', 'Projetos/2026', 'Projetos'], imap.apagadas
            assert len(imap.caixas['Trash'].msgs) == lixo_antes + 5                 # nada se perdeu
            assert esperar(lambda: not any(p['nome'].startswith('Projetos') for p in ctl.banco.pastas(cid)), 5)
            assert j.caixa == ('fav', 'inbox')                                       # saiu da caixa apagada
            esperar(lambda: False, 0.3)
            nomes = [j.arvore.topLevelItem(i).child(k).text(0) for i in range(j.arvore.topLevelItemCount())
                     for k in range(j.arvore.topLevelItem(i).childCount())]
            assert 'Projetos' not in nomes and 'Velha' in nomes, nomes
            assert esperar(lambda: len(ctl.banco.caixa(cid, 'Trash')) >= lixo_antes + 5, 8)  # Lixo atualizado

            # renomear (mantém a mãe e leva as subpastas)
            imap.caixas['Velha/Sub'] = SF.Caixa('Velha/Sub')
            r = []
            ctl.pedir(cid, 'listar_pastas', ao_fim=lambda x, e: r.append(e))
            esperar(lambda: r, 8)
            orig = QInputDialog.getText
            QInputDialog.getText = staticmethod(lambda *a, **k: ('Antiga 2', True))
            try:
                j.renomear_caixa(('pasta', cid, 'Velha'))
            finally:
                QInputDialog.getText = orig
            assert esperar(lambda: 'Antiga 2' in imap.caixas and 'Antiga 2/Sub' in imap.caixas, 8), list(imap.caixas)
            assert 'Velha' not in imap.caixas
            assert esperar(lambda: ctl.banco.pasta(cid, 'Antiga 2') and not ctl.banco.pasta(cid, 'Velha'), 8)
            assert esperar(lambda: len(ctl.banco.caixa(cid, 'Antiga 2')) == 1, 8)
            assert esperar(lambda: j.caixa == ('pasta', cid, 'Antiga 2'), 5), j.caixa
            # renomear especial: recusa
            r = []
            ctl.pedir(cid, 'renomear_pasta', 'INBOX', 'Outra', ao_fim=lambda x, e: r.append(e))
            assert esperar(lambda: r, 8) and 'caixa especial' in (r[0] or '')

            # nova caixa dentro de outra (o diálogo escolhe a mãe)
            d = K.A.NovaCaixa(j, ctl, cid, 'Antiga 2', K.NOMES_ESPECIAIS)
            assert d.pai() == 'Antiga 2' and not d.b_ok.isEnabled()
            assert d.c_onde.itemData(0) is None and d.c_onde.findData('INBOX') > 0
            d.c_nome.setText('Recibos')
            assert d.b_ok.isEnabled() and d.nome() == 'Recibos'
            r = []
            ctl.pedir(cid, 'criar_pasta', d.nome(), d.pai(), ao_fim=lambda x, e: r.append((x, e)))
            assert esperar(lambda: r, 8) and r[0] == ('Antiga 2/Recibos', None), r
            assert 'Antiga 2/Recibos' in imap.caixas and ctl.banco.pasta(cid, 'Antiga 2/Recibos')
        finally:
            fechar(imap, smtp, ctl, j)


    @caso
    def sair_durante_sincronizacao_grande_sem_queda():
        # ⌘Q no meio da primeira sincronização de uma caixa grande: os trabalhadores param e saem (antes, um deles
        # avisava o Controle do Qt já apagado e o app caía com SIGSEGV ao fechar)
        imap = SF.ImapFalso(senha=SENHA)
        base = mime.montar([('Loja', 'l@exemplo.test')], [('Ana', 'ana@exemplo.test')], 'Oferta 0', 'x').as_bytes()
        for i in range(3000):
            imap.entregar('INBOX', base.replace(b'Oferta 0', f'Oferta {i}'.encode()))
        imap.iniciar()
        d = os.path.join(TMP, 'amb-sair')
        os.makedirs(d, exist_ok=True)
        ctl = K.Controle(banco=B.Banco(os.path.join(d, 'c.db')), cfg_arq=os.path.join(d, 'cfg.json'), rede=False)
        conta = dict(id='gr', provedor='outra', descricao='Grande', nome='Ana', email='ana@exemplo.test',
                     usuario='ana@exemplo.test', imap=['127.0.0.1', imap.porta, 'nenhuma'],
                     smtp=['127.0.0.1', 1, 'nenhuma'], auth='senha', salvar_enviadas=False, assinatura='')
        chaveiro.gravar('gr', 'imap', SENHA)
        ctl.contas().append(conta)
        progresso = []
        ctl.progresso.connect(progresso.append)
        ctl.iniciar()
        try:
            assert esperar(lambda: progresso, 15), 'a sincronização não começou'
            ts = list(ctl.trabalhadores.values()) + list(ctl.previas.values())
            t0 = time.time()
            ctl.parar()
            assert time.time() - t0 < 4 and not any(t.is_alive() for t in ts), 'trabalhador não saiu'
            n = ctl.banco.db.execute("SELECT count(*) FROM msgs WHERE conta='gr'").fetchone()[0]
            assert n < 1500, f'não parou no meio ({n})'
            # o aviso de progresso depois de fechar não fala com o Qt: interrompe
            try:
                ctl._avisar('gr')
                assert False, 'deveria interromper'
            except motor.Interrompido:
                pass
        finally:
            imap.parar()

    @caso
    def bandeiras_lida_mover_arquivar_apagar():
        imap, smtp, ctl, j, conta = ambiente()
        cx = imap.caixas
        i, g = linha_com(j, 'Relatório')
        uid = g['msg']['uid']
        j.selecionar_linha(i)
        j.sinalizar(4, forcar=True)                           # azul = bit 2
        srv = lambda: next(m for m in cx['INBOX'].msgs if m['uid'] == uid)   # noqa: E731
        assert esperar(lambda: {'\\Flagged', '$MailFlagBit2'} <= srv()['flags'] and '$MailFlagBit0' not in
                       srv()['flags']), srv()['flags']
        assert esperar(lambda: linha_com(j, 'Relatório')[1]['cor'] == 4)
        j.selecionar_linha(linha_com(j, 'Relatório')[0])
        j.marcar_lida(False)
        assert esperar(lambda: '\\Seen' not in srv()['flags'])
        j.selecionar_linha(linha_com(j, 'Relatório')[0])
        j.arquivar()
        assert esperar(lambda: len(cx['Archive'].msgs) == 1 and all(m['uid'] != uid for m in cx['INBOX'].msgs))
        assert esperar(lambda: linha_com(j, 'Relatório')[0] is None)
        j.selecionar_linha(linha_com(j, 'Convite')[0])
        j.apagar()
        assert esperar(lambda: any('Convite' in mime.ler(m['dados'])['assunto'] for m in cx['Trash'].msgs)), \
            'Apagar devia mover para o Lixo'
        assert esperar(lambda: linha_com(j, 'Convite')[0] is None)
        j.selecionar_linha(linha_com(j, 'pedido')[0])
        j.spam()
        assert esperar(lambda: len(cx['Junk'].msgs) == 1)
        # apagar no Lixo apaga de vez
        j.escolher(('pasta', conta['id'], 'Trash'))
        assert esperar(lambda: j.lista.count() == 1)
        j.selecionar_linha(0)
        j.apagar()
        assert esperar(lambda: len(cx['Trash'].msgs) == 0)
        # arrastar para uma caixa (o mesmo caminho do soltar na barra lateral)
        j.escolher(('fav', 'inbox'))
        i, g = linha_com(j, 'Reunião')
        j.mover(g['ids'], 'Notícias', conta['id'])
        assert esperar(lambda: len(cx['Notícias'].msgs) == 2)
        fechar(imap, smtp, ctl, j)

    @caso
    def busca_com_sugestoes():
        imap, smtp, ctl, j, conta = ambiente()
        j.busca.setText('car')
        j.busca._editou('car')
        itens = [j.busca.sug.item(k).text() for k in range(j.busca.sug.count())]
        assert any(t.startswith('De: Carlos Mendes') for t in itens), itens
        assert 'Assunto contém: car' in itens
        k = next(k for k in range(j.busca.sug.count()) if j.busca.sug.item(k).text().startswith('De: Carlos'))
        j.busca.sug._clicou(j.busca.sug.item(k))
        assert j.titulo.text() == 'Resultados da Busca' and j.lista.count() == 1
        j.buscar('almoco')
        assert j.lista.count() == 1 and linha_com(j, 'Almoço')[1]['n'] >= 2
        j.buscar('')
        assert j.lista.count() == 6
        fechar(imap, smtp, ctl, j)

    @caso
    def escrever_enviar_com_anexo_e_cco():
        imap, smtp, ctl, j, conta = ambiente()
        w = ctl.nova_mensagem(para='Bia Souza <bia@exemplo.test>', assunto='Fotos da viagem ✈️',
                              corpo='Oi Bia,\nseguem as fotos.')
        assert 'Ana Lima\nExemplo Ltda.' in w.corpo.toPlainText(), 'faltou a assinatura'
        w.mostrar_campo('cco', True)
        w.cco.setText('carlos@empresa.test')
        arq = os.path.join(TMP, 'praia.png')
        with open(arq, 'wb') as f:
            f.write(amostras.PNG_1PX)
        w.anexar(arq)
        # completar endereços pelo histórico
        w.cc.setText('jo')
        w.cc._sugerir()
        assert any('joao@exemplo.test' in s for s in w.cc.modelo.stringList()), w.cc.modelo.stringList()
        w.cc.setText('')
        w.enviar()
        assert esperar(lambda: smtp.recebidas, 10), avisos[-1:] or 'não enviou'
        r = smtp.recebidas[0]
        assert set(r['para']) == {'bia@exemplo.test', 'carlos@empresa.test'}, r['para']
        lido = mime.ler(r['dados'])
        assert lido['assunto'] == 'Fotos da viagem ✈️' and [a['nome'] for a in lido['anexos']] == ['praia.png']
        assert b'carlos@empresa.test' not in r['dados'], 'o Cco foi junto no cabeçalho'
        assert esperar(lambda: len(imap.caixas['Sent'].msgs) == 2), 'não guardou em Enviadas'
        assert esperar(lambda: not w.isVisible())
        assert ('Bia Souza', 'bia@exemplo.test') in ctl.banco.completar('bia')
        # e os do app Contatos (um vCard por contato), sem duplicar e com o nome de lá
        dc = os.path.join(os.environ['XDG_DATA_HOME'], 'pomar', 'contatos')
        os.makedirs(dc, exist_ok=True)
        with open(os.path.join(dc, 'a.vcf'), 'w') as f:
            f.write('BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Márcia Ribeiro\r\nN:Ribeiro;Márcia;;;\r\n'
                    'item1.EMAIL;TYPE=INTERNET:marcia@exemplo.test\r\nEMAIL;TYPE=WORK:marcia.r\r\n @trabalho.test\r\n'
                    'END:VCARD\r\n')
        with open(os.path.join(dc, 'b.vcf'), 'w') as f:
            f.write('BEGIN:VCARD\nVERSION:4.0\nFN:Beatriz Souza\nEMAIL:bia@exemplo.test\nEND:VCARD\n')
        assert ('Márcia Ribeiro', 'marcia@exemplo.test') in ctl.banco.completar('marcia')
        assert ('Márcia Ribeiro', 'marcia.r@trabalho.test') in ctl.banco.completar('trabalho')
        bias = [x for x in ctl.banco.completar('bia') if x[1] == 'bia@exemplo.test']
        assert bias == [('Beatriz Souza', 'bia@exemplo.test')], bias
        # formatado: negrito vira HTML
        w2 = ctl.nova_mensagem(para='bia@exemplo.test', assunto='Formatado', corpo='texto')
        from PyQt5.QtGui import QTextCursor
        c = w2.corpo.textCursor()
        c.select(QTextCursor.Document)
        w2.corpo.setTextCursor(c)
        w2._fmt('negrito')
        m = w2.mensagem()
        assert m.get_body(('html',)) is not None and 'font-weight' in m.get_body(('html',)).get_content()
        w2.alternar_simples()
        assert w2.mensagem().get_body(('html',)) is None
        w2.fechar_sem_perguntar = True
        w2.close()
        # sem destinatário: avisa e não envia
        w3 = ctl.nova_mensagem(assunto='x')
        w3.enviar()
        assert any('destinatários' in a for a in avisos)
        w3.fechar_sem_perguntar = True
        w3.close()
        fechar(imap, smtp, ctl, j)

    @caso
    def rascunho_vai_para_rascunhos_e_troca_o_anterior():
        imap, smtp, ctl, j, conta = ambiente()
        w = ctl.nova_mensagem(para='bia@exemplo.test', assunto='Rascunho de teste', corpo='primeira versão')
        w.salvar_rascunho()
        assert esperar(lambda: w.rascunho_id is not None and len(imap.caixas['Drafts'].msgs) == 1)
        w.corpo.setPlainText('segunda versão')
        w.salvar_rascunho()
        assert esperar(lambda: len(imap.caixas['Drafts'].msgs) == 1 and b'segunda' in
                       imap.caixas['Drafts'].msgs[0]['dados'])
        assert '\\Draft' in imap.caixas['Drafts'].msgs[0]['flags']
        w.fechar_sem_perguntar = True
        w.close()
        j.escolher(('fav', 'drafts'))
        assert esperar(lambda: j.lista.count() == 1)
        fechar(imap, smtp, ctl, j)

    @caso
    def conteudo_remoto_bloqueado_sem_rede():
        imap, smtp, ctl, j, conta = ambiente()
        antes = len(TENTATIVAS)
        pedidos = []
        L.remoto().baixar = lambda urls: pedidos.append(list(urls)) or True
        i, g = linha_com(j, 'Liquidação')
        j.selecionar_linha(i)
        assert esperar(lambda: j.leitor.cartoes and j.leitor.cartoes[0].corpo is not None)
        cart = j.leitor.cartoes[0]
        faixas = [w.findChild(K.QLabel).text() for w in cart.findChildren(K.QFrame) if w.objectName() == 'faixa']
        assert 'Esta mensagem contém conteúdo remoto.' in faixas, faixas
        assert 'Esta mensagem é de uma lista de e-mails.' in faixas
        html = cart.corpo.toHtml()
        assert 'cdn.loja.test' not in html and 'rastreio.test' not in html
        for _ in range(5):
            app.processEvents()
        assert len(TENTATIVAS) == antes, f'tentou a rede: {TENTATIVAS[antes:]}'
        assert not pedidos
        assert not any(u.startswith(('http', '//')) for u in L.Corpo.pedidos_bloqueados), L.Corpo.pedidos_bloqueados
        j.leitor.liberar_remoto(g['msg'])
        assert pedidos and 'https://cdn.loja.test/logo.png' in pedidos[-1], pedidos
        assert len(TENTATIVAS) == antes
        fechar(imap, smtp, ctl, j)

    @caso
    def anexos_e_imagem_embutida():
        imap, smtp, ctl, j, conta = ambiente()
        i, g = linha_com(j, 'Relatório')
        j.selecionar_linha(i)
        assert esperar(lambda: j.leitor.cartoes and j.leitor.cartoes[0].findChildren(L.CartaoAnexo))
        cartoes = j.leitor.cartoes[0].findChildren(L.CartaoAnexo)
        assert [c.anexo['nome'] for c in cartoes] == ['Relatório Q4.pdf', 'foto da reunião.png']
        destino = os.path.join(TMP, 'salvo.png')
        j.leitor.salvar_anexo(g['msg'], cartoes[1].anexo, destino)
        assert esperar(lambda: os.path.exists(destino) and open(destino, 'rb').read() == amostras.PNG_1PX)
        # sem o bruto guardado: baixa só a seção pelo IMAP
        ctl.banco.db.execute('UPDATE corpos SET bruto=NULL WHERE id=?', (g['msg']['id'],))
        ctl.banco.commit()
        destino2 = os.path.join(TMP, 'salvo2.pdf')
        j.leitor.salvar_anexo(g['msg'], cartoes[0].anexo, destino2)
        assert esperar(lambda: os.path.exists(destino2) and open(destino2, 'rb').read().startswith(b'%PDF-1.4'))
        j.leitor.olhar(g['msg'], cartoes[1].anexo)
        assert esperar(lambda: getattr(j.leitor, 'olhada', None) and j.leitor.olhada.isVisible())
        j.leitor.olhada.close()
        i, g = linha_com(j, 'Convite')
        j.selecionar_linha(i)
        assert esperar(lambda: j.leitor.cartoes and j.leitor.cartoes[0].corpo is not None)
        corpo = j.leitor.cartoes[0].corpo
        assert corpo.recursos.get('convite@exemplo.test') == amostras.PNG_1PX, 'a imagem cid: não veio'
        fechar(imap, smtp, ctl, j)

    @caso
    def idle_avisa_mensagem_nova():
        imap, smtp, ctl, j, conta = ambiente()
        assert esperar(lambda: imap.idles >= 1, 8), 'o IDLE não começou'
        j.isActiveWindow = lambda: False          # o Mail só avisa com a janela em segundo plano
        antes = len(notificacoes)
        m = mime.montar([('Rita Alves', 'rita@exemplo.test')], 'ana@exemplo.test', 'Chegou agora',
                        'Mensagem entregue durante o IDLE.')
        imap.entregar('INBOX', m.as_bytes())
        assert esperar(lambda: linha_com(j, 'Chegou agora')[0] is not None, 10), 'o IDLE não trouxe a mensagem'
        esperar(lambda: len(notificacoes) > antes, 2)
        assert len(notificacoes) > antes and notificacoes[-1][0] == 'Rita Alves', notificacoes[-1:]
        fechar(imap, smtp, ctl, j)

    @caso
    def enviar_depois_e_lembrar_me():
        imap, smtp, ctl, j, conta = ambiente()
        w = ctl.nova_mensagem(para='bia@exemplo.test', assunto='Agendada', corpo='para amanhã')
        w.enviar_depois(time.time() + 86400)
        assert ctl.banco.agendadas() and not smtp.recebidas
        j.encher_lateral()
        j.escolher(('fav', 'agendadas'))
        assert j.lista.count() == 1 and j.titulo.text() == 'Enviar Depois'
        ctl.verificar_agendas(agora=time.time() + 90000)
        assert esperar(lambda: smtp.recebidas, 10) and not ctl.banco.agendadas()
        assert mime.ler(smtp.recebidas[0]['dados'])['assunto'] == 'Agendada'
        j.escolher(('fav', 'inbox'))
        i, g = linha_com(j, 'Relatório')
        j.selecionar_linha(i)
        j.lembrar(time.time() + 3600)
        assert ctl.banco.com_lembrete()
        antes = len(notificacoes)
        ctl.verificar_agendas(agora=time.time() + 7200)
        assert len(notificacoes) > antes and notificacoes[-1][0] == 'Lembrar-me'
        fechar(imap, smtp, ctl, j)

    @caso
    def caixa_inteligente_vips_e_categorias():
        imap, smtp, ctl, j, conta = ambiente()
        ctl.cfg['inteligentes'] = [dict(id='i1', nome='Com Anexos', regras=[dict(campo='anexo')], todas=True)]
        j.encher_lateral()
        j.escolher(('intel', 'i1'))
        assert j.titulo.text() == 'Com Anexos' and j.lista.count() == 1
        ctl.alternar_vip('bia@exemplo.test')
        j.escolher(('fav', 'vips'))
        assert j.lista.count() == 1 and linha_com(j, 'Almoço')[0] is not None
        j.escolher(('fav', 'sinalizadas'))
        assert j.lista.count() == 1
        ctl.cfg['categorias'] = True
        j.escolher(('fav', 'inbox'))
        assert j.cats.isVisibleTo(j)
        j.escolher_categoria('promocoes')
        assert j.lista.count() == 1 and linha_com(j, 'Liquidação')[0] is not None
        j.escolher_categoria('transacoes')
        assert linha_com(j, 'pedido')[0] is not None
        j.escolher_categoria('principal')
        assert linha_com(j, 'Liquidação')[0] is None
        ctl.cfg['categorias'] = False
        j.so_nao_lidas = False
        j.alternar_filtro()
        assert all(j.lista.item(k).data(Qt.UserRole)['nao_lida'] for k in range(j.lista.count()))
        fechar(imap, smtp, ctl, j)

    @caso
    def deslizar_com_dois_dedos():
        imap, smtp, ctl, j, conta = ambiente()
        i, g = linha_com(j, 'Reunião')
        r = j.lista.visualItemRect(j.lista.item(i))
        pos = QPointF(r.center())
        for _ in range(6):            # para a esquerda, curto: Sinalizar
            ev = QWheelEvent(pos, QPointF(j.lista.viewport().mapToGlobal(r.center())), QPoint(15, 0),
                             QPoint(45, 0), Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
            j.lista.wheelEvent(ev)
        assert j.lista.deslizes, 'o deslize não andou'
        j.lista._soltar()
        uid = g['msg']['uid']
        assert esperar(lambda: '\\Flagged' in next(m for m in imap.caixas['INBOX'].msgs if m['uid'] == uid)['flags'])
        i, g = linha_com(j, 'Reunião')
        j.lista.deslizes = {i: -200}
        j.lista._soltar()
        assert esperar(lambda: any(m['uid'] == uid for m in imap.caixas['Trash'].msgs) or
                       not any(m['uid'] == uid for m in imap.caixas['INBOX'].msgs))
        fechar(imap, smtp, ctl, j)

    @caso
    def mailto_abre_nova_mensagem():
        imap, smtp, ctl, j, conta = ambiente(popular=False)
        w = ctl.nova_mensagem(**mime.mailto('mailto:bia@exemplo.test?subject=Oi%20Bia&body=Tudo%20bem%3F'))
        assert w.para.text() == 'bia@exemplo.test' and w.assunto.text() == 'Oi Bia'
        assert w.corpo.toPlainText().startswith('Tudo bem?')
        w.fechar_sem_perguntar = True
        w.close()
        desk = AQUI / 'macbook-correio.desktop'
        if desk.exists():
            t = desk.read_text()
            assert 'x-scheme-handler/mailto' in t and 'Exec=macbook-correio %u' in t
        fechar(imap, smtp, ctl, j)

    # ------------------------------------------------------------ regras e apagar todas as mensagens
    def responder_modal(nome, clicar, ver=None, antes=None):
        """Responde a um diálogo modal (pelo objectName) clicando no botão `clicar`; ver recebe o diálogo."""
        def tentar():
            d = QApplication.activeModalWidget()
            if d is not None and d.objectName() == nome:
                if ver is not None:
                    ver.append(d)
                if antes:
                    antes(d)
                b = next(b for b in d.findChildren(QAbstractButton) if b.text().replace('&', '') == clicar)
                b.click()
            else:
                QTimer.singleShot(30, tentar)
        QTimer.singleShot(30, tentar)

    def servidor_assuntos(imap, caixa):
        return [mime.ler(m['dados'])['assunto'] for m in imap.caixas[caixa].msgs if '\\Deleted' not in m['flags']]

    @caso
    def regras_condicoes_acoes_arquivo_e_gancho():
        import regras as R
        m = dict(id=1, conta='c', de_nome='Loja Exemplo', de_email='Ofertas@Loja.test', assunto='Promoção de Verão',
                 para=[('Ana Lima', 'ana@exemplo.test')], cc=[('Bia', 'bia@exemplo.test')], anexo=1,
                 previa='Corpo com cupom', flags='')
        c = lambda campo, op='contem', valor='': dict(campo=campo, op=op, valor=valor)   # noqa: E731
        assert R.casa_condicao(c('de', 'contem', 'loja.test'), m)
        assert R.casa_condicao(c('de', 'e', 'ofertas@loja.test'), m)        # sem caixa
        assert R.casa_condicao(c('de', 'e', 'loja exemplo'), m)             # o nome inteiro também
        assert not R.casa_condicao(c('de', 'e', 'loja.test'), m)
        assert R.casa_condicao(c('assunto', 'contem', 'promocao de verao'), m)   # sem acento
        assert R.casa_condicao(c('assunto', 'nao_contem', 'boleto'), m)
        assert R.casa_condicao(c('para', 'contem', 'bia@'), m)              # Cc conta como Para
        assert R.casa_condicao(c('para', 'e', 'ana@exemplo.test'), m)
        assert R.casa_condicao(dict(campo='anexo'), m) and not R.casa_condicao(dict(campo='anexo'), dict(m, anexo=0))
        assert R.casa_condicao(c('corpo', 'contem', 'cupom'), m)            # sem corpo: a prévia
        assert R.casa_condicao(c('corpo', 'contem', 'segredo'), m, lambda: 'o segredo está aqui')
        r = dict(id='r1', condicoes=[c('de', 'contem', 'loja'), c('assunto', 'contem', 'boleto')], todas=True)
        assert not R.casa(r, m) and R.casa(dict(r, todas=False), m)
        assert not R.casa(dict(r, condicoes=[]), m)                       # sem condição: nunca (nada de "todas")
        # plano: bandeiras somam, o primeiro destino vale, "parar" corta as de baixo, as desligadas não entram
        lst = [dict(id='a', ativa=True, conta='', todas=True, condicoes=[c('de', 'contem', 'loja')],
                    acoes=[dict(tipo='lida')], parar=False),
               dict(id='b', ativa=True, conta='c', todas=True, condicoes=[c('assunto', 'contem', 'verão')],
                    acoes=[dict(tipo='mover', pasta='Promo'), dict(tipo='sinalizar', cor=4)], parar=True),
               dict(id='c', ativa=True, conta='', todas=True, condicoes=[c('de', 'contem', 'loja')],
                    acoes=[dict(tipo='lixo')], parar=False),
               dict(id='d', ativa=False, conta='', todas=True, condicoes=[c('de', 'contem', 'loja')],
                    acoes=[dict(tipo='lixo')], parar=False),
               dict(id='e', ativa=True, conta='outra', todas=True, condicoes=[c('de', 'contem', 'loja')],
                    acoes=[dict(tipo='lixo')], parar=False)]
        ativas = R.da_conta(lst, 'c')
        assert [x['id'] for x in ativas] == ['a', 'b', 'c']
        pl = R.plano(ativas, [m, dict(m, id=2, de_email='x@y.test', de_nome='X', assunto='Oi')], classificadores=[])
        assert list(pl) == [1], pl
        assert pl[1]['destino'] == ('pasta', 'Promo') and pl[1]['regras'] == ['a', 'b']
        assert pl[1]['mais'] == {'\\Seen', '\\Flagged', '$MailFlagBit2'}, pl[1]
        sem_parar = [dict(x, parar=False) for x in ativas]
        assert R.plano(sem_parar, [m], classificadores=[])[1]['destino'] == ('pasta', 'Promo')   # o 1º destino
        assert R.plano(ativas[2:], [m], classificadores=[])[1]['destino'] == ('lixo',)
        # gancho da classificação inteligente (futura): roda antes das regras, mesmo formato de ações
        g = R.plano([], [m], classificadores=[lambda msg, texto: [dict(tipo='mover', pasta='Propaganda')]
                                              if 'cupom' in texto() else None])
        assert g[1]['destino'] == ('pasta', 'Propaganda') and g[1]['regras'] == []
        assert R.plano([], [m], classificadores=[lambda *a: 1 / 0]) == {}     # classificador com erro: ignorado
        # validar
        boa = dict(id='x', nome='X', conta='c', todas=True, condicoes=[c('de', 'contem', 'a')],
                   acoes=[dict(tipo='mover', pasta='P')])
        assert R.validar(boa) is None
        assert 'conta' in R.validar(dict(boa, conta=''))
        assert 'condição' in R.validar(dict(boa, condicoes=[]))
        assert 'valor' in R.validar(dict(boa, condicoes=[c('de', 'contem', ' ')]))
        assert 'ação' in R.validar(dict(boa, acoes=[]))
        assert 'caixa' in R.validar(dict(boa, acoes=[dict(tipo='mover', pasta='')]))
        assert 'só uma' in R.validar(dict(boa, acoes=[dict(tipo='mover', pasta='P'), dict(tipo='lixo')]))
        assert R.validar(dict(boa, conta='', acoes=[dict(tipo='lixo'), dict(tipo='lida')])) is None
        # a partir de uma mensagem: remetente e assunto sem "Re:"
        n = R.de_mensagem(dict(m, assunto='RE: Fwd: Promoção de Verão'))
        assert n['conta'] == 'c' and n['condicoes'][0] == c('de', 'contem', 'Ofertas@Loja.test')
        assert n['condicoes'][1] == c('assunto', 'contem', 'Promoção de Verão') and n['acoes'][0]['tipo'] == 'mover'
        # arquivo: ao lado da configuração, 0600, sem campos estranhos; lixo no arquivo não derruba
        d = os.path.join(TMP, 'regras-arq')
        os.makedirs(d)
        arq = R.caminho(os.path.join(d, 'macbook-correio.json'))
        assert arq == os.path.join(d, 'macbook-correio', 'regras.json')
        assert R.ler(arq) == []
        R.gravar(arq, [dict(boa, senha='nao-grava', acoes=[dict(tipo='sinalizar', cor='9')])])
        assert oct(os.stat(arq).st_mode & 0o777) == '0o600'
        lido = R.ler(arq)
        assert 'senha' not in lido[0] and lido[0]['acoes'] == [dict(tipo='sinalizar', cor=6)], lido
        with open(arq, 'w') as f:
            f.write('{"regras": [1, {"condicoes": [{"campo": "xx"}], "acoes": [{"tipo": "formatar"}]}]}')
        assert [x['condicoes'] for x in R.ler(arq)] == [[]]
        with open(arq, 'w') as f:
            f.write('{quebrado')
        assert R.ler(arq) == []
        assert 'Se De contém “a”: mover para “P”' in R.resumo(boa)

    @caso
    def regras_nas_novas_aplicar_agora_e_janela():
        import regras as R
        imap, smtp, ctl, j, conta = ambiente()
        cid = conta['id']
        try:
            imap.caixas['Recibos'] = SF.Caixa('Recibos')
            r = []
            ctl.pedir(cid, 'listar_pastas', ao_fim=lambda x, e: r.append(e))
            assert esperar(lambda: r and ctl.banco.pasta(cid, 'Recibos'), 8)
            # a 1ª sincronização não aplicou nada (não há regras e as antigas não contam)
            assert any('Liquidação' in a for a in servidor_assuntos(imap, 'INBOX'))
            loja = dict(id='loja', nome='Loja', ativa=True, conta=cid, todas=True,
                        condicoes=[dict(campo='de', op='contem', valor='loja.test')],
                        acoes=[dict(tipo='mover', pasta='Recibos'), dict(tipo='lida')], parar=False)
            urg = dict(id='urg', nome='Urgente', ativa=True, conta='', todas=False,
                       condicoes=[dict(campo='assunto', op='contem', valor='urgente'),
                                  dict(campo='corpo', op='contem', valor='prazo hoje')],
                       acoes=[dict(tipo='sinalizar', cor=4)], parar=True)
            lixo = dict(id='lixo', nome='Lixo', ativa=True, conta='', todas=True,
                        condicoes=[dict(campo='assunto', op='contem', valor='urgente')],
                        acoes=[dict(tipo='lixo')], parar=False)
            ctl.gravar_regras([loja, urg, lixo])
            assert R.ler(ctl.regras_arq)[0]['id'] == 'loja'
            assert os.path.dirname(ctl.regras_arq).endswith(os.path.splitext(os.path.basename(ctl.cfg_arq))[0])
            j.isActiveWindow = lambda: False
            antes_n = len(notificacoes)
            de_loja = mime.montar([('Loja Exemplo', 'recibo@loja.test')], 'ana@exemplo.test', 'Seu recibo 123',
                                  'Obrigado pela compra.').as_bytes()
            urgente = mime.montar([('Chefe', 'chefe@exemplo.test')], 'ana@exemplo.test', 'Revisão',
                                  'O prazo hoje é às 18h.').as_bytes()
            outra = mime.montar([('Rita', 'rita@exemplo.test')], 'ana@exemplo.test', 'Oi', 'Tudo bem?').as_bytes()
            for b in (de_loja, urgente, outra):
                imap.entregar('INBOX', b)
            # chega pelo IDLE (ou a volta periódica): as regras agem sozinhas
            assert esperar(lambda: 'Seu recibo 123' in servidor_assuntos(imap, 'Recibos'), 12), \
                servidor_assuntos(imap, 'Recibos')
            rec = next(m for m in imap.caixas['Recibos'].msgs if b'Seu recibo 123' in m['dados'])
            assert '\\Seen' in rec['flags'], rec['flags']
            assert 'Seu recibo 123' not in servidor_assuntos(imap, 'INBOX')
            rev = lambda: next(m for m in imap.caixas['INBOX'].msgs if b'Revis' in m['dados'])   # noqa: E731
            assert esperar(lambda: {'\\Flagged', '$MailFlagBit2'} <= rev()['flags'], 8), rev()['flags']
            assert not any('Revisão' in a for a in servidor_assuntos(imap, 'Trash'))     # "parar" valeu
            assert 'Oi' in servidor_assuntos(imap, 'INBOX')
            esperar(lambda: len(notificacoes) > antes_n, 3)
            avisadas = [x[1] for x in notificacoes[antes_n:]]
            assert not any('Seu recibo' in a for a in avisadas), avisadas          # a movida não avisa
            assert any('Oi' in a for a in avisadas), avisadas
            assert esperar(lambda: any(m['assunto'] == 'Seu recibo 123' for m in ctl.banco.caixa(cid, 'Recibos')), 8)

            # Aplicar Agora (pelo Controle, com andamento): a Liquidação antiga (ofertas@loja.test) vai também
            andou, res = [], []
            ctl.pedir_longo(cid, 'aplicar_regras', [loja], 'INBOX', None, ao_andar=lambda f, t: andou.append((f, t)),
                            ao_fim=lambda x, e: res.append((x, e)))
            assert esperar(lambda: res, 10) and res[0][1] is None, res
            assert res[0][0]['casaram'] == 1 and res[0][0]['movidas'] == 1 and res[0][0]['marcadas'] == 1, res
            assert andou and andou[-1][0] == andou[-1][1] == 2, andou
            assert any('Liquidação' in a for a in servidor_assuntos(imap, 'Recibos'))
            # caixa que não existe mais: erro claro, nada se move
            sumida = dict(loja, acoes=[dict(tipo='mover', pasta='Sumida')], condicoes=[
                dict(campo='de', op='contem', valor='@')])
            res.clear()
            ctl.pedir(cid, 'aplicar_regras', [sumida], 'INBOX', None, ao_fim=lambda x, e: res.append(x))
            assert esperar(lambda: res, 8) and res[0]['movidas'] == 0 and 'não existe' in res[0]['erros'][0], res

            # a janela Regras: lista na ordem, ligar/desligar, subir/descer, editar, apagar, Aplicar Agora
            jr = K.ER.JanelaRegras(ctl, j)
            jr.show()
            assert jr.lista.count() == 3 and jr.lista.item(0).text().startswith('Loja')
            assert '“Recibos”' in jr.lista.item(0).text() and 'Exemplo' in jr.lista.item(0).text()
            jr.lista.item(2).setCheckState(Qt.Unchecked)
            assert [x['ativa'] for x in R.ler(ctl.regras_arq)] == [True, True, False]
            jr.lista.setCurrentRow(2)
            jr.mover(-1)
            assert [x['id'] for x in ctl.regras] == ['loja', 'lixo', 'urg'] and jr.lista.currentRow() == 1
            jr.mover(1)
            assert [x['id'] for x in ctl.regras] == ['loja', 'urg', 'lixo']
            # editar: o editor mostra as caixas da conta; regra de todas as contas não pode mover
            jr.lista.setCurrentRow(0)
            orig_exec = K.ER.EditarRegra.exec_
            vistos = []

            def editar_exec(d):
                vistos.append(d)
                w = d._linhas(d.acoes)[0]
                assert w.campos[1].currentData() == 'Recibos' and w.campos[1].findData('INBOX') >= 0
                d.conta.setCurrentIndex(0)                       # Todas as contas
                d.accept()
                assert not d.erro.isHidden() and 'conta' in d.erro.text(), d.erro.text()
                d.conta.setCurrentIndex(d.conta.findData(cid))
                d._linhas(d.acoes)[0].campos[1].setCurrentIndex(d._linhas(d.acoes)[0].campos[1].findData('Notícias'))
                d.nome.setText('Loja (editada)')
                d.accept()
                return d.result()
            K.ER.EditarRegra.exec_ = editar_exec
            try:
                jr.editar(jr.atual())
                # nova a partir de uma mensagem (clique direito na lista)
                criadas = []
                orig_abrir = j.abrir_regras
                j.abrir_regras = lambda nova=None: criadas.append(nova)
                j.escolher(('pasta', cid, 'INBOX'))
                assert esperar(lambda: linha_com(j, 'Oi')[0] is not None, 5)
                j.selecionar_linha(linha_com(j, 'Oi')[0])
                j.criar_regra_da_mensagem()
                j.abrir_regras = orig_abrir
                assert criadas and criadas[0]['condicoes'][0]['valor'] == 'rita@exemplo.test', criadas
                assert criadas[0]['conta'] == cid and criadas[0]['condicoes'][1]['valor'] == 'Oi'

                def nova_exec(d):
                    vistos.append(d)
                    assert d.conta.currentData() == cid and d.nome.text() == 'Rita'
                    d._linhas(d.acoes)[0].campos[1].setCurrentIndex(
                        d._linhas(d.acoes)[0].campos[1].findData('Recibos'))
                    d.accept()
                    return d.result()
                K.ER.EditarRegra.exec_ = nova_exec
                jr.editar(None, base=criadas[0])
            finally:
                K.ER.EditarRegra.exec_ = orig_exec
            assert [x['nome'] for x in ctl.regras] == ['Loja (editada)', 'Urgente', 'Lixo', 'Rita'], ctl.regras
            assert ctl.regras[0]['acoes'][0] == dict(tipo='mover', pasta='Notícias')
            # Aplicar Agora na janela: escolhe a caixa, andamento, resultado com os números
            jr.lista.setCurrentRow(3)
            orig_esc = K.ER.EscolherCaixa.exec_
            K.ER.EscolherCaixa.exec_ = lambda d: (d.c.setCurrentIndex(d.c.findData((cid, 'INBOX'))), 1)[1]
            vistos_r = []
            responder_modal('resultado_regras', 'OK', vistos_r)
            try:
                jr.aplicar_agora()
                assert esperar(lambda: vistos_r, 10)
            finally:
                K.ER.EscolherCaixa.exec_ = orig_esc
            assert jr.ultimo_resultado[0]['movidas'] == 1, jr.ultimo_resultado
            assert '1 de ' in jr.ultimo_resultado[1] and '1 movida' in jr.ultimo_resultado[1], jr.ultimo_resultado
            assert esperar(lambda: 'Oi' in servidor_assuntos(imap, 'Recibos'), 5)
            # apagar (com confirmação)
            jr.lista.setCurrentRow(3)
            responder_modal('confirmar_apagar_regra', 'Apagar')
            jr.apagar()
            assert [x['id'] for x in ctl.regras][-1] == 'lixo' and len(R.ler(ctl.regras_arq)) == 3
            # Ajustes ▸ Regras
            aj = K.A.Ajustes(ctl, j)
            assert aj.abas.tabText(aj.abas.count() - 1) == 'Regras' and '3 regras, 2 ativas' in aj.regras_txt.text()
            aj.reject()
            jr.close()
            # Mensagem ▸ Aplicar Regras nas selecionadas (as ativas, na ordem)
            ctl.gravar_regras([])                                  # sem regras: chega e fica
            imap.entregar('INBOX', mime.montar([('Loja', 'promo@loja.test')], 'ana@exemplo.test', 'Cupom novo',
                                               'Desconto.').as_bytes())
            ctl.sincronizar(cid, ['INBOX'])
            assert esperar(lambda: linha_com(j, 'Cupom novo')[0] is not None, 10)
            tb = ctl.trabalhadores[cid]
            esperar(lambda: False, 0.5)
            assert esperar(lambda: not tb.ocupado and tb.fila.empty(), 10)     # a sincronização terminou
            assert 'Cupom novo' in servidor_assuntos(imap, 'INBOX')
            ctl.gravar_regras([dict(loja, acoes=[dict(tipo='lixo')])])
            j.selecionar_linha(linha_com(j, 'Cupom novo')[0])
            estados = []
            orig_est = j._estado
            j._estado = lambda t: (estados.append(t), orig_est(t))
            j.aplicar_regras_selecionadas()
            assert esperar(lambda: 'Cupom novo' in servidor_assuntos(imap, 'Trash'), 8)
            assert esperar(lambda: any('1 para o Lixo' in t for t in estados), 5), estados
            j._estado = orig_est
            # menus: clique direito na mensagem e na caixa
            menus = []
            orig_m = K.QMenu.exec_
            K.QMenu.exec_ = lambda self, *a: menus.append([x.text() for x in self.actions()])
            try:
                j.selecionar_linha(0)
                j._menu_lista(j.lista.visualItemRect(j.lista.item(0)).center())
                for ch in (('pasta', cid, 'Notícias'), ('pasta', cid, 'Trash')):
                    j._selecionar_lateral(ch)
                    it = j.arvore.currentItem()
                    j._menu_lateral(j.arvore.visualItemRect(it).center())
            finally:
                K.QMenu.exec_ = orig_m
            assert 'Criar Regra a Partir desta Mensagem…' in menus[0] and 'Aplicar Regras' in menus[0], menus[0]
            assert 'Apagar Todas as Mensagens…' in menus[1], menus[1]
            assert 'Esvaziar o Lixo…' in menus[2] and 'Apagar Todas as Mensagens…' not in menus[2], menus[2]
        finally:
            fechar(imap, smtp, ctl, j)

    @caso
    def sincronizar_seguido_nao_recarrega_e_regras_so_nas_novas():
        # dois avisos do IDLE seguidos (a mesma caixa já selecionada): antes, o UIDVALIDITY lido era 0, o cache da
        # Caixa de Entrada era apagado e baixado de novo (e as regras veriam todas como novas)
        imap, smtp, ctl, j, conta = ambiente()
        cid = conta['id']
        try:
            tudo = dict(id='tudo', nome='Tudo', ativa=True, conta=cid, todas=True,
                        condicoes=[dict(campo='de', op='contem', valor='@')], acoes=[dict(tipo='sinalizar', cor=5)])
            ids0 = sorted(m['id'] for m in ctl.banco.caixa(cid, 'INBOX'))
            tb = ctl.trabalhadores[cid]
            for _ in range(3):
                r = []
                ctl.pedir(cid, 'sincronizar', ['INBOX'], ao_fim=lambda x, e: r.append(e))
                assert esperar(lambda: r, 8) and r[0] is None, r
            assert sorted(m['id'] for m in ctl.banco.caixa(cid, 'INBOX')) == ids0, 'o cache foi refeito'
            ctl.gravar_regras([tudo])
            for _ in range(2):
                r = []
                ctl.pedir(cid, 'sincronizar', ['INBOX'], ao_fim=lambda x, e: r.append(e))
                assert esperar(lambda: r, 8)
            assert not any('\\Flagged' in m['flags'] and '$MailFlagBit0' in m['flags']
                           for m in imap.caixas['INBOX'].msgs), 'regra aplicada nas antigas'
            # UIDVALIDITY novo: tudo é baixado de novo, mas nada conta como "novo" para as regras
            imap.caixas['INBOX'].uidvalidity += 1
            r = []
            ctl.pedir(cid, 'sincronizar', ['INBOX'], ao_fim=lambda x, e: r.append(e))
            assert esperar(lambda: r, 8)
            assert not any('$MailFlagBit0' in m['flags'] for m in imap.caixas['INBOX'].msgs)
            # e a que chega depois, sim
            imap.entregar('INBOX', mime.montar([('Rita', 'rita@exemplo.test')], 'ana@exemplo.test', 'Nova de verdade',
                                               'x').as_bytes())
            r = []
            ctl.pedir(cid, 'sincronizar', ['INBOX'], ao_fim=lambda x, e: r.append(e))
            assert esperar(lambda: r, 8)
            nova = lambda: next(m for m in imap.caixas['INBOX'].msgs if b'Nova de verdade' in m['dados'])  # noqa
            assert esperar(lambda: '$MailFlagBit0' in nova()['flags'], 8), nova()['flags']
            assert sum('$MailFlagBit0' in m['flags'] for m in imap.caixas['INBOX'].msgs) == 1
            esperar(lambda: not tb.ocupado and tb.fila.empty(), 5)
        finally:
            fechar(imap, smtp, ctl, j)

    @caso
    def apagar_todas_as_mensagens_e_esvaziar_o_lixo():
        imap = SF.ImapFalso(senha=SENHA)
        amostras.popular(imap)
        base = mime.montar([('Boletim', 'b@noticias.test')], 'ana@exemplo.test', 'Edição 0', 'texto').as_bytes()
        for i in range(1200):            # mais que o cache (400 na 1ª vez): todas saem, pelo servidor
            imap.entregar('Notícias', base.replace(b'Edi', f'N{i} Edi'.encode()), ['\\Seen'])
        imap.caixas['Notícias/Sub'] = SF.Caixa('Notícias/Sub')
        imap.entregar('Notícias/Sub', base)
        imap.caixas['Vazia'] = SF.Caixa('Vazia')
        imap.iniciar()
        n[0] += 1
        smtp = SF.SmtpFalso(senha=SENHA).iniciar()
        d = os.path.join(TMP, f'amb{n[0]}')
        os.makedirs(d)
        ctl = K.Controle(banco=B.Banco(os.path.join(d, 'c.db')), cfg_arq=os.path.join(d, 'cfg.json'))
        ctl.notificar = lambda *a, **k: None
        cid = f'c{n[0]}'
        conta = dict(id=cid, provedor='outra', descricao='Exemplo', nome='Ana', email='ana@exemplo.test',
                     usuario='ana@exemplo.test', imap=['127.0.0.1', imap.porta, 'nenhuma'],
                     smtp=['127.0.0.1', smtp.porta, 'nenhuma'], auth='senha', salvar_enviadas=True, assinatura='')
        chaveiro.gravar(cid, 'imap', SENHA)
        ctl.contas().append(conta)
        j = K.Janela(ctl)
        j.show()
        ctl.iniciar()
        try:
            assert esperar(lambda: ctl.ultima.get(cid), 20)
            assert len(ctl.banco.caixa(cid, 'Notícias', 5000)) < 1201
            lixo0 = len(imap.caixas['Trash'].msgs)
            log0 = len(imap.log)
            # cancelar: nada muda
            vistos = []
            responder_modal('confirmar_apagar_todas', 'Cancelar', vistos)
            j.apagar_todas(('pasta', cid, 'Notícias'))
            assert esperar(lambda: vistos, 8)
            txt = vistos[0].text() + ' ' + vistos[0].informativeText()
            assert vistos[0].defaultButton().text() == 'Cancelar'                 # Enter não apaga
            assert '“Notícias”' in txt and '1201 mensagens' in txt and 'Lixo' in txt and 'subpastas' in txt, txt
            esperar(lambda: False, 0.4)
            assert len(imap.caixas['Notícias'].msgs) == 1201 and len(imap.caixas['Trash'].msgs) == lixo0
            # apagar todas: em lotes, com andamento, para o Lixo; a subpasta fica
            andou = []
            orig = K.ER.Andamento._andou
            K.ER.Andamento._andou = lambda self, f, t: (andou.append((f, t)), orig(self, f, t))
            vistos.clear()
            responder_modal('confirmar_apagar_todas', 'Apagar Todas', vistos)
            j.escolher(('pasta', cid, 'Notícias'))
            j.apagar_todas()
            try:
                assert esperar(lambda: not imap.caixas['Notícias'].msgs, 20), len(imap.caixas['Notícias'].msgs)
                assert esperar(lambda: 'Para o Lixo: 1201 mensagens' in j.rodape.text(), 10), j.rodape.text()
            finally:
                K.ER.Andamento._andou = orig
            assert len(imap.caixas['Trash'].msgs) == lixo0 + 1201 and len(imap.caixas['Notícias/Sub'].msgs) == 1
            assert [f for f, _ in andou] == [0, 500, 1000, 1201] and all(t == 1201 for _, t in andou), andou
            moves = [x for x in imap.log[log0:] if x.startswith('UID MOVE')]
            assert [x.split()[2] for x in moves] == ['1:500', '501:1000', '1001:1201'], moves   # por UID, sem baixar
            assert ctl.banco.caixa(cid, 'Notícias') == [] and j.lista.count() == 0
            # caixa vazia: só avisa
            vistos.clear()
            responder_modal('caixa_vazia', 'OK', vistos)
            j.apagar_todas(('pasta', cid, 'Vazia'))
            assert esperar(lambda: vistos, 8)
            # Esvaziar o Lixo: confirmação mais forte (o botão só liga com a caixa marcada) e de vez
            vistos.clear()

            def marcar(dlg):
                b = next(b for b in dlg.buttons() if b.text() == 'Esvaziar o Lixo')
                vistos.append(b.isEnabled())
                dlg.checkBox().setChecked(True)
                vistos.append(b.isEnabled())
            ver = []
            responder_modal('confirmar_esvaziar_lixo', 'Esvaziar o Lixo', ver, antes=marcar)
            j.apagar_todas(('pasta', cid, 'Trash'))
            assert esperar(lambda: not imap.caixas['Trash'].msgs, 20), len(imap.caixas['Trash'].msgs)
            assert vistos == [False, True], vistos
            txt = ver[0].text() + ' ' + ver[0].informativeText()
            assert 'definitivamente' in txt and 'não pode ser desfeita' in txt and f'{lixo0 + 1201} mensagens' in txt, txt
            assert esperar(lambda: 'Lixo esvaziado' in j.rodape.text(), 5), j.rodape.text()
            # Parar antes do primeiro lote: nada sai
            import threading as TH
            ev = TH.Event()
            ev.set()
            r = []
            imap.entregar('Vazia', base)
            ctl.pedir(cid, 'esvaziar_pasta', 'Vazia', parar=ev, ao_fim=lambda x, e: r.append((x, e)))
            assert esperar(lambda: r, 8) and r[0][0]['parado'] and len(imap.caixas['Vazia'].msgs) == 1, r
        finally:
            ctl.parar()
            j.close()
            imap.parar()
            smtp.parar()
        # servidor sem MOVE: COPY + \Deleted + UID EXPUNGE
        imap, smtp, ctl, j, conta = ambiente(move=False)
        try:
            ntot = len(imap.caixas['INBOX'].msgs)
            r = []
            ctl.pedir(conta['id'], 'esvaziar_pasta', 'INBOX', ao_fim=lambda x, e: r.append((x, e)))
            assert esperar(lambda: r, 10) and r[0][1] is None and r[0][0]['feitas'] == ntot, r
            assert not imap.caixas['INBOX'].msgs and len(imap.caixas['Trash'].msgs) >= ntot
        finally:
            fechar(imap, smtp, ctl, j)

    @caso
    def tema_escuro_e_capturas():
        os.environ['MACBOOK_APARENCIA'] = 'escuro'
        try:
            imap, smtp, ctl, j, conta = ambiente()
            j._aparencia()
            assert K.tema_escuro()
            i, g = linha_com(j, 'Almoço')
            j.selecionar_linha(i)
            esperar(lambda: j.leitor.cartoes, 3)
            cap = os.environ.get('CAPTURAS')
            if cap:
                j.grab().save(os.path.join(cap, 'correio-escuro.png'))
            fechar(imap, smtp, ctl, j)
        finally:
            os.environ['MACBOOK_APARENCIA'] = 'claro'
        cap = os.environ.get('CAPTURAS')
        if cap:
            imap, smtp, ctl, j, conta = ambiente()
            i, g = linha_com(j, 'Liquidação')
            j.selecionar_linha(i)
            esperar(lambda: j.leitor.cartoes and j.leitor.cartoes[0].corpo is not None, 3)
            j.grab().save(os.path.join(cap, 'correio-claro.png'))
            i, g = linha_com(j, 'Almoço')
            j.selecionar_linha(i)
            esperar(lambda: len(j.leitor.cartoes) == 3, 3)
            j.grab().save(os.path.join(cap, 'correio-conversa.png'))
            w = ctl.nova_mensagem(para='Bia Souza <bia@exemplo.test>', assunto='Fotos', corpo='Oi Bia,')
            w.resize(720, 560)
            app.processEvents()
            w.grab().save(os.path.join(cap, 'correio-nova.png'))
            w.fechar_sem_perguntar = True
            w.close()
            fechar(imap, smtp, ctl, j)

    @caso
    def nenhuma_tentativa_de_rede_externa():
        assert not TENTATIVAS, f'tentativas de rede: {TENTATIVAS}'

    so = os.environ.get('SO', '')
    sel = [c for c in casos if so in c.__name__]
    ok = 0
    for c in sel:
        try:
            c()
            ok += 1
            print(f'OK    correio: {c.__name__.replace("_", " ")}', flush=True)
        except Exception as e:
            print(f'FALHA correio: {c.__name__.replace("_", " ")}\n        → {e!r}', flush=True)
            if os.environ.get('DEPURAR'):
                traceback.print_exc()
    print(f'== Correio: {ok}/{len(sel)} OK')
    shutil.rmtree(TMP, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0 if ok == len(sel) else 1)


if __name__ == '__main__':
    main()
