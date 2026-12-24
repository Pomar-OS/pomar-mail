#!/usr/bin/env python3
"""Testes do Correio, sem tela e SEM REDE: servidores IMAP/SMTP falsos em 127.0.0.1 (servidor_falso.py), chaveiro
na memória, e uma trava que recusa qualquer conexão fora de 127.0.0.1 (e conta as tentativas).
Uso: python3 teste_correio.py [caminho/do/correio.py]     SO=trecho filtra os casos; DEPURAR=1 mostra o erro."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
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
os.environ['MACBOOK_APARENCIA'] = 'claro'
os.environ['POMAR_CORREIO_CHAVEIRO'] = 'memoria'
os.environ['MACBOOK_CORREIO_SERVIDOR'] = 'teste-correio-' + str(os.getpid())
os.environ.pop('DBUS_SESSION_BUS_ADDRESS', None)          # nada de notificações de verdade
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
    from PyQt5.QtCore import QPoint, QPointF, Qt
    from PyQt5.QtGui import QWheelEvent
    from PyQt5.QtWidgets import QApplication, QMessageBox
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
