"""Regras do Correio (sem Qt), como as do Mail e do Outlook: condições sobre a mensagem e ações automáticas.

Uma regra:
    {"id": "a1b2c3d4", "nome": "Recibos", "ativa": true, "conta": "" (todas) ou o id da conta,
     "todas": true (todas as condições) / false (qualquer uma),
     "condicoes": [{"campo": "de", "op": "contem", "valor": "loja.test"}, {"campo": "anexo"}],
     "acoes": [{"tipo": "mover", "pasta": "Recibos"}, {"tipo": "lida"}, {"tipo": "sinalizar", "cor": 0},
               {"tipo": "lixo"}],
     "parar": false}

- Campos: de (nome e endereço do remetente), para (Para e Cc), assunto, corpo (o texto já baixado: o corpo
  guardado ou a prévia; o Correio baixa junto o corpo das mensagens pequenas e recentes) e anexo (tem anexo).
- Operadores: contem, nao_contem, e (igual; no De e no Para, o endereço ou o nome inteiro). Sem acento e sem caixa.
- Ações: mover (para uma caixa da conta da regra; por isso exige uma conta), lida, sinalizar (cor do Mail, 0–6) e
  lixo (o Lixo da conta, o mesmo do Apagar: [Gmail]/Trash no Google, Deleted no Outlook). As regras rodam na
  ordem; as bandeiras de todas as que casam somam, e o destino é o da primeira que move. "parar": as regras de
  baixo não são avaliadas para essa mensagem.
- Arquivo: ~/.config/macbook-correio/regras.json (ao lado do oauth.json do usuário), 0600, sem segredos.

Gancho para a classificação inteligente (spam, propaganda, newsletters; ainda não feita): funções em
CLASSIFICADORES, chamadas antes das regras do usuário, recebem (msg, texto) e devolvem uma lista de ações (o mesmo
formato das regras) ou None. Assim ela reaproveita a execução (mover/lixo/marcar em lote no servidor).
"""
import json
import os
import re
import unicodedata
import uuid

VERSAO = 1
CAMPOS = [('de', 'De'), ('para', 'Para'), ('assunto', 'Assunto'), ('corpo', 'Corpo'), ('anexo', 'Tem anexo')]
OPS = [('contem', 'contém'), ('nao_contem', 'não contém'), ('e', 'é')]
ACOES = [('mover', 'Mover para a caixa'), ('lida', 'Marcar como lida'), ('sinalizar', 'Sinalizar'),
         ('lixo', 'Mover para o Lixo')]
COM_VALOR = {'de', 'para', 'assunto', 'corpo'}

# gancho: a classificação inteligente (futura) põe aqui funções (msg, texto) → [ações] ou None
CLASSIFICADORES = []


def caminho(cfg_arq):
    """~/.config/macbook-correio.json → ~/.config/macbook-correio/regras.json (o mesmo vale para os testes)."""
    return os.path.join(os.path.splitext(cfg_arq)[0], 'regras.json')


def novo_id():
    return uuid.uuid4().hex[:8]


def _limpar(r):
    """Uma regra lida do arquivo, só com o que o Correio conhece (arquivo editado à mão não derruba o app)."""
    if not isinstance(r, dict):
        return None
    conds = []
    for c in r.get('condicoes') or []:
        if isinstance(c, dict) and c.get('campo') in dict(CAMPOS):
            op = c.get('op') if c.get('op') in dict(OPS) else 'contem'
            conds.append(dict(campo=c['campo'], op=op, valor=str(c.get('valor') or '')))
    acoes = []
    for a in r.get('acoes') or []:
        if isinstance(a, dict) and a.get('tipo') in dict(ACOES):
            x = dict(tipo=a['tipo'])
            if a['tipo'] == 'mover':
                x['pasta'] = str(a.get('pasta') or '')
            if a['tipo'] == 'sinalizar':
                try:
                    x['cor'] = max(0, min(6, int(a.get('cor') or 0)))
                except (TypeError, ValueError):
                    x['cor'] = 0
            acoes.append(x)
    return dict(id=str(r.get('id') or novo_id()), nome=str(r.get('nome') or 'Regra'), ativa=bool(r.get('ativa', True)),
                conta=str(r.get('conta') or ''), todas=bool(r.get('todas', True)), condicoes=conds, acoes=acoes,
                parar=bool(r.get('parar', False)))


def ler(arq):
    try:
        with open(arq, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    lst = d.get('regras') if isinstance(d, dict) else d
    return [x for x in (_limpar(r) for r in (lst if isinstance(lst, list) else [])) if x]


def gravar(arq, regras):
    os.makedirs(os.path.dirname(arq), exist_ok=True)
    tmp = arq + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(dict(versao=VERSAO, regras=[_limpar(r) for r in regras]), f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, arq)


def validar(r):
    """Texto do problema (para o editor), ou None se a regra está boa."""
    if not r.get('condicoes'):
        return 'Acrescente pelo menos uma condição.'
    for c in r['condicoes']:
        if c['campo'] in COM_VALOR and not c.get('valor', '').strip():
            return f'Preencha o valor da condição “{dict(CAMPOS)[c["campo"]]}”.'
    if not r.get('acoes'):
        return 'Acrescente pelo menos uma ação.'
    for a in r['acoes']:
        if a['tipo'] == 'mover':
            if not r.get('conta'):
                return 'Para mover para uma caixa, escolha a conta da regra (cada conta tem as suas caixas).'
            if not a.get('pasta'):
                return 'Escolha a caixa para onde mover.'
    if sum(1 for a in r['acoes'] if a['tipo'] in ('mover', 'lixo')) > 1:
        return 'Use só uma ação de mover (para uma caixa ou para o Lixo).'
    return None


def de_mensagem(msg):
    """Regra nova a partir de uma mensagem (Criar Regra a Partir desta Mensagem…): o remetente e o assunto."""
    conds = []
    if msg.get('de_email'):
        conds.append(dict(campo='de', op='contem', valor=msg['de_email']))
    assunto = re.sub(r'^\s*((re|enc|fwd?|res)\s*:\s*)+', '', msg.get('assunto') or '', flags=re.I).strip()
    if assunto:
        conds.append(dict(campo='assunto', op='contem', valor=assunto))
    nome = msg.get('de_nome') or msg.get('de_email') or 'Regra'
    return dict(id=novo_id(), nome=nome, ativa=True, conta=msg.get('conta') or '', todas=True,
                condicoes=conds or [dict(campo='de', op='contem', valor='')], acoes=[dict(tipo='mover', pasta='')],
                parar=False)


def _norm(t):
    t = unicodedata.normalize('NFKD', t or '')
    return ' '.join(''.join(c for c in t if not unicodedata.combining(c)).casefold().split())


def _testar(op, alvos, valor):
    v = _norm(valor)
    if op == 'e':
        return any(_norm(a) == v for a in alvos)
    tem = any(v in _norm(a) for a in alvos)
    return not tem if op == 'nao_contem' else tem


def casa_condicao(c, msg, texto=None):
    """texto: função sem argumentos que devolve o corpo já baixado (só chamada se a condição for de corpo)."""
    campo = c.get('campo')
    if campo == 'anexo':
        return bool(msg.get('anexo'))
    if campo == 'de':
        alvos = [msg.get('de_email') or '', msg.get('de_nome') or '']
        if c.get('op') != 'e':
            alvos = [f"{msg.get('de_nome') or ''} <{msg.get('de_email') or ''}>"]
    elif campo == 'para':
        pessoas = list(msg.get('para') or []) + list(msg.get('cc') or [])
        if c.get('op') == 'e':
            alvos = [x for p in pessoas for x in p]
        else:
            alvos = [' '.join(f'{n} <{e}>' for n, e in pessoas)]
    elif campo == 'assunto':
        alvos = [msg.get('assunto') or '']
    elif campo == 'corpo':
        alvos = [(texto() if callable(texto) else texto) or msg.get('previa') or '']
    else:
        return False
    return _testar(c.get('op', 'contem'), alvos, c.get('valor', ''))


def casa(regra, msg, texto=None):
    conds = regra.get('condicoes') or []
    if not conds:
        return False
    r = (casa_condicao(c, msg, texto) for c in conds)
    return all(r) if regra.get('todas', True) else any(r)


def da_conta(regras, cid):
    """As regras ativas que valem para a conta (as de "todas as contas" e as dela), na ordem."""
    return [r for r in regras if r.get('ativa', True) and r.get('conta', '') in ('', cid)]


def plano(regras, msgs, texto_de=None, classificadores=None):
    """O que fazer com cada mensagem: {id: dict(mais={flags}, destino=('pasta', nome) | ('lixo',) | None,
    regras=[ids das regras que casaram])}. Só entram as mensagens com alguma ação. Nada acessa a rede aqui."""
    from motor import flags_cor          # as cores das bandeiras do Mail ($MailFlagBit0-2)
    saida = {}
    classificadores = CLASSIFICADORES if classificadores is None else classificadores
    for m in msgs:
        memo = {}

        def texto(m=m, memo=memo):
            if 't' not in memo:
                memo['t'] = texto_de(m) if texto_de else (m.get('previa') or '')
            return memo['t']
        mais, destino, quais = set(), None, []
        etapas = [(None, f) for f in classificadores] + [(r, None) for r in regras]
        for r, f in etapas:
            if f is not None:
                try:
                    acoes = f(m, texto)
                except Exception:
                    acoes = None
                if not acoes:
                    continue
                parar = False
            else:
                if not casa(r, m, texto):
                    continue
                acoes, parar = r.get('acoes') or [], r.get('parar')
                quais.append(r['id'])
            for a in acoes:
                t = a.get('tipo')
                if t == 'lida':
                    mais.add('\\Seen')
                elif t == 'sinalizar':
                    mais |= {'\\Flagged'} | flags_cor(int(a.get('cor') or 0))
                elif t == 'mover' and destino is None and a.get('pasta'):
                    destino = ('pasta', a['pasta'])
                elif t == 'lixo' and destino is None:
                    destino = ('lixo',)
            if parar:
                break
        if mais or destino:
            saida[m['id']] = dict(mais=mais, destino=destino, regras=quais)
    return saida


def resumo(regra, nomes_contas=None, rotulo_pasta=None):
    """Uma linha para a lista da janela Regras: "Se De contém x e Assunto contém y: mover para “Recibos”"."""
    ops = dict(OPS)
    partes = []
    for c in regra.get('condicoes') or []:
        nome = dict(CAMPOS).get(c['campo'], c['campo'])
        partes.append(nome if c['campo'] == 'anexo' else f"{nome} {ops.get(c.get('op'), 'contém')} “{c.get('valor', '')}”")
    acoes = []
    for a in regra.get('acoes') or []:
        if a['tipo'] == 'mover':
            p = a.get('pasta') or ''
            acoes.append(f"mover para “{rotulo_pasta(regra.get('conta'), p) if rotulo_pasta else p}”")
        elif a['tipo'] == 'lida':
            acoes.append('marcar como lida')
        elif a['tipo'] == 'sinalizar':
            acoes.append('sinalizar')
        elif a['tipo'] == 'lixo':
            acoes.append('mover para o Lixo')
    junta = ' e ' if regra.get('todas', True) else ' ou '
    conta = ''
    if nomes_contas is not None:
        conta = ' (' + (nomes_contas.get(regra.get('conta')) or 'todas as contas') + ')'
    return f"Se {junta.join(partes) or '—'}: {', '.join(acoes) or '—'}{conta}"
