"""Mensagens de exemplo para os testes e as capturas (todas inventadas, domínios .test, sem rede)."""
import base64
import time
from email.utils import format_datetime, make_msgid
from datetime import datetime, timedelta, timezone

import mime

PNG_1PX = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')


def _data(dias=0, horas=0):
    return datetime.now(timezone.utc).astimezone() - timedelta(days=dias, hours=horas)


def newsletter_html(n_imagens=12):
    linhas = []
    for i in range(n_imagens):
        linhas.append(f'''<tr><td style="padding:12px 24px;border-bottom:1px solid #eee">
<table width="100%" cellpadding="0" cellspacing="0"><tr>
<td width="140"><img src="https://cdn.loja.test/produtos/{i}.jpg" width="120" height="90" alt="Produto {i}"
 style="border-radius:8px;display:block"></td>
<td style="font-family:Helvetica,Arial,sans-serif;font-size:15px;color:#333">
<h3 style="margin:0 0 6px;color:#111">Oferta {i + 1}: até {10 + i}% de desconto</h3>
<p style="margin:0">Aproveite os preços de verão em toda a loja. Frete grátis acima de R$ 99.</p>
<a href="https://loja.test/oferta/{i}?utm_source=email" style="color:#0a84ff">Ver oferta</a></td></tr></table>
</td></tr>''')
    return f'''<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="0;url=https://rastreio.test/r">
<link rel="stylesheet" href="https://cdn.loja.test/estilo.css">
<style>body{{background:#f4f4f4;margin:0}} .botao{{background:url(https://cdn.loja.test/fundo.png)}}
@import url("https://cdn.loja.test/mais.css");</style>
<script>fetch("https://rastreio.test/js")</script></head>
<body onload="alert(1)"><center><table width="600" cellpadding="0" cellspacing="0" style="background:#ffffff">
<tr><td style="background:#111;padding:20px 24px"><img src="https://cdn.loja.test/logo.png" width="140" alt="Loja"></td></tr>
<tr><td style="padding:24px;font-family:Helvetica,Arial,sans-serif"><h1 style="font-size:26px;margin:0">
Liquidação de Verão ☀️</h1><p style="font-size:16px;color:#555">As melhores ofertas da estação, só esta semana.</p>
<p><a class="botao" href="https://loja.test/?utm=1" style="display:inline-block;padding:12px 20px;background:#0a84ff;
color:#fff;border-radius:8px;text-decoration:none">Comprar agora</a></p></td></tr>
{''.join(linhas)}
<tr><td style="padding:20px;font-size:12px;color:#888;font-family:Helvetica,Arial,sans-serif">
Você recebeu este e-mail porque se cadastrou na Loja Exemplo. <a href="https://loja.test/sair">Descadastrar</a>
<iframe src="https://rastreio.test/frame"></iframe><form action="https://rastreio.test/f"><input name="x"></form>
<img src="https://rastreio.test/pixel.gif?u=123" width="1" height="1"></td></tr>
</table></center></body></html>'''


def conjunto():
    """[(caixa, bytes, flags)] com: texto simples, newsletter HTML com imagens remotas, anexos (PDF e imagem
    embutida por cid:), uma conversa de 3 mensagens, assuntos UTF-8 e encoded-words em português."""
    eu = ('Ana Lima', 'ana@exemplo.test')
    bia = ('Bia Souza', 'bia@exemplo.test')
    r = []
    m = mime.montar([bia], [eu], 'Almoço na sexta?', 'Oi Ana,\n\nVamos almoçar na sexta-feira no restaurante novo?\n'
                    'Pode ser ao meio-dia.\n\nBeijos,\nBia', data=_data(3))
    raiz = m['Message-ID']
    r.append(('INBOX', m.as_bytes(), ['\\Seen']))
    m2 = mime.montar([eu], [bia], 'Re: Almoço na sexta?', 'Combinado! Meio-dia está ótimo.\n\n> Vamos almoçar?',
                     em_resposta=raiz, referencias=raiz, data=_data(2, 20))
    r.append(('Sent', m2.as_bytes(), ['\\Seen']))
    m3 = mime.montar([bia], [eu], 'Re: Almoço na sexta?', 'Perfeito, reservei uma mesa para duas.\n\n> Combinado!',
                     em_resposta=m2['Message-ID'], referencias=f"{raiz} {m2['Message-ID']}", data=_data(2, 18))
    r.append(('INBOX', m3.as_bytes(), []))
    news = mime.montar([('Loja Exemplo', 'ofertas@loja.test')], [eu], 'Liquidação de Verão: até 70% off ☀️',
                       'Veja as ofertas em https://loja.test', html=newsletter_html(), data=_data(0, 5))
    news['List-Unsubscribe'] = '<https://loja.test/sair>'
    r.append(('INBOX', news.as_bytes(), []))
    rel = mime.montar([('Carlos Mendes', 'carlos@empresa.test')], [eu], 'Relatório trimestral e fotos da reunião',
                      'Ana, segue o relatório em anexo.\nAbraço,\nCarlos', cc=[bia],
                      anexos=[('Relatório Q4.pdf', 'application/pdf', b'%PDF-1.4\n%teste\n' + b'0' * 3000),
                              ('foto da reunião.png', 'image/png', PNG_1PX)], data=_data(1))
    r.append(('INBOX', rel.as_bytes(), ['\\Flagged']))
    # HTML com imagem embutida (cid:)
    emb = mime.montar([('Joana Prado', 'joana@exemplo.test')], [eu], 'Convite: aniversário 🎉',
                      'Você está convidada!', data=_data(0, 2))
    emb.get_payload()  # força a estrutura
    html = '<p>Você está <b>convidada</b>!</p><p><img src="cid:convite@exemplo.test" alt="convite"></p>'
    emb.add_alternative(html, subtype='html')
    emb.get_payload()[1].add_related(PNG_1PX, maintype='image', subtype='png', cid='<convite@exemplo.test>')
    r.append(('INBOX', emb.as_bytes(), []))
    # encoded-words feitos à mão (ISO-8859-1 e UTF-8 em B)
    cru = ('From: =?ISO-8859-1?Q?Jo=E3o_Concei=E7=E3o?= <joao@exemplo.test>\r\n'
           'To: ana@exemplo.test\r\n'
           'Subject: =?UTF-8?B?UmV1bmnDo28gZGUgcGxhbmVqYW1lbnRvIOKAlCBhw6fDtWVz?=\r\n'
           f'Date: {format_datetime(_data(0, 1))}\r\n'
           f'Message-ID: {make_msgid(domain="exemplo.test")}\r\n'
           'MIME-Version: 1.0\r\nContent-Type: text/plain; charset=iso-8859-1\r\n'
           'Content-Transfer-Encoding: quoted-printable\r\n\r\n'
           'Bom dia! A reuni=E3o de planejamento ser=E1 =E0s 14h na sala de confer=EAncia.\r\n').encode('ascii')
    r.append(('INBOX', cru, []))
    pedido = mime.montar([('Feira Online', 'nao-responda@feira.test')], [eu], 'Seu pedido #4821 foi enviado',
                         'Seu pedido saiu para entrega.', data=_data(4))
    pedido['List-Id'] = '<pedidos.feira.test>'
    r.append(('INBOX', pedido.as_bytes(), ['\\Seen']))
    r.append(('Notícias', mime.montar([('Boletim', 'boletim@noticias.test')], [eu], 'Boletim da semana',
                                      'As notícias da semana.', data=_data(6)).as_bytes(), ['\\Seen']))
    return r


def popular(servidor):
    for caixa, dados, flags in conjunto():
        servidor.entregar(caixa, dados, flags)
    return servidor


if __name__ == '__main__':
    import sys
    sys.stdout.write(newsletter_html())
