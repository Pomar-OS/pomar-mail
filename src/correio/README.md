# Correio (o Mail do Pomar OS)

Cliente de e-mail próprio, no estilo do Mail do macOS Sequoia. O Mail da Apple é fechado; este é feito do zero em
PyQt5, com o motor só na biblioteca padrão do Python (imaplib, smtplib, email, sqlite3). Nome público "Correio";
com a marca `apple`, "Mail" (chave `mail`, ver INTEGRAR.md).

Binário: `macbook-correio` (`macbook-correio mailto:...` abre uma Nova Mensagem; `--nova` também).

## O que tem

- **Contas** IMAP/SMTP com TLS (TLS direto ou STARTTLS): iCloud, Google, Outlook.com, Yahoo! e Outra Conta de
  Mail… (servidores à mão). Sem TLS, só para 127.0.0.1.
- **Entrar com a Microsoft / com o Google** (Outlook.com, Hotmail, Live e Gmail): a entrada é no navegador, pelo
  OAuth2; o Correio nunca vê a senha. Ver "OAuth2" abaixo.
- **Senhas só no chaveiro** do sistema, pelo Secret Service (python3-secretstorage, sessão cifrada). No Plasma quem
  responde é o KWallet (kwalletd5 implementa a API). Nunca em arquivo, log, linha de comando ou saída de teste.
  A senha só é gravada depois que o servidor a aceita.
- **Barra lateral**: Favoritos (Caixa de Entrada unificada, com cada conta embaixo quando há mais de uma; VIPs;
  Sinalizadas; Rascunhos; Enviadas; Lembrar-me e Enviar Depois quando há itens), Caixas Inteligentes e as caixas
  de cada conta em árvore, como no Mail: as especiais primeiro (Caixa de Entrada, Rascunhos, Enviadas, Lixo
  Eletrônico, Lixo, Arquivo), depois as outras em ordem natural ("2 - …" antes de "10 - …", sem acento e sem caixa);
  subpastas dentro da mãe, com triângulo (aberta/fechada lembrada por conta), mãe \Noselect visível e não
  selecionável, não lidas em cada uma. Caixas parecidas com as especiais (um "Trash" além do "Deleted") ficam com o
  próprio nome. "Mover para" usa a mesma árvore.
- **Caixas de correio** (menu Caixa de Correio e clique direito na caixa): Nova Caixa de Correio… (escolhe a conta e
  a mãe), Renomear Caixa de Correio… (RENAME: as subpastas vão junto) e Apagar Caixa de Correio… (a confirmação diz
  quantas mensagens e subpastas, contadas no servidor; as mensagens vão antes para o Lixo da conta, das subpastas mais
  fundas para cima, e só então a caixa é apagada no servidor). As especiais não podem ser renomeadas nem apagadas.
- **Lista**: remetente (destinatário em Enviadas/Rascunhos), assunto, prévia de 2 linhas (0–5 em Ajustes), data
  como no Mail (14:05, Ontem, terça-feira, 12/10/26), ponto azul, estrela de VIP, bandeiras nas 7 cores do Mail
  (`$MailFlagBit0-2`, as mesmas do Mail, então as cores batem com o Mac e o iPhone), clipe de anexo e conversas
  com o número de mensagens. Filtro "Somente Não Lidas" (⌘L). Categorias opcionais (Principal, Transações,
  Atualizações, Promoções; regras locais pelos cabeçalhos). Deslizar com dois dedos numa linha: para a direita,
  Lida/Não Lida; para a esquerda curto, Sinalizar; longo, Lixo.
- **Mensagem**: a conversa inteira (inclui as suas respostas de Enviadas), a mais nova no alto e aberta, as não
  lidas abertas, as outras recolhidas (clique abre). Texto citado escondido em "Mostrar Mais". Aviso de lista de
  e-mails com "Cancelar Assinatura" (List-Unsubscribe). Anexos em cartões: clique = Olhada Rápida (imagens e texto
  na hora; o resto, "Abrir com o App Padrão"), clique duplo abre, menu com Salvar Anexo…
- **Privacidade**: HTML num QTextBrowser, sem JavaScript e sem rede (o motor de HTML do Qt não busca nada; o
  `loadResource` só responde com o que é da própria mensagem). Antes, o HTML passa por um filtro (`html_seguro.py`)
  que tira script, iframe, form, meta refresh, link, @import, on*= e javascript:. Imagens remotas ficam bloqueadas
  ("Esta mensagem contém conteúdo remoto." ▸ Carregar Conteúdo Remoto); liberadas, o próprio app as baixa (só
  http/https, até 5 MB cada). Em Ajustes ▸ Privacidade, "Proteger Atividade do Mail" (ligado) é esse bloqueio.
- **Barra de ferramentas**: Obter Mensagens, Nova Mensagem (⌘N), Arquivar (⌃⌘A), Apagar (⌘⌫, vai para o Lixo; no
  Lixo apaga de vez), Lixo Eletrônico (⇧⌘J), Responder (⌘R), Responder a Todos (⇧⌘R), Encaminhar (⇧⌘F),
  Sinalizar (⇧⌘L, com as cores) e Buscar (⌥⌘F) com sugestões: "Mensagens contendo", "De: pessoa",
  "Assunto contém". A busca é local (FTS5, sem acentos) e aceita `de:`, `para:`, `assunto:`.
- **Nova Mensagem**: Para, Cc, Cco e Responder a (Visualizar ou o botão de cabeçalhos), Assunto, De (a conta) e
  Assinatura; completa os endereços pelo histórico (quem você escreveu pesa mais) e pelo app Contatos (lê os
  vCards de `~/.local/share/pomar/contatos/`, só leitura, relidos quando a pasta muda; o nome de lá prevalece); texto formatado (Aa: tamanho,
  negrito, itálico, sublinhado, tachado, listas, link ⌘K) ou simples (⇧⌘T); anexos por arrastar e soltar ou
  ⇧⌘A; Enviar (⇧⌘D) e Enviar Depois (hoje 21:00, amanhã 8:00 ou data e hora). Rascunho gravado sozinho a cada 30 s
  e ao fechar ("Deseja salvar esta mensagem como rascunho?"), em Rascunhos no servidor, trocando o anterior.
- **Lembrar-me** (Mensagem ▸ Lembrar-me: 1 hora, hoje à noite, amanhã, data): na hora, notificação e a mensagem
  sobe na lista com o relógio. Local (como o Mail, que também guarda isso no próprio Mac).
- **Novas mensagens**: IMAP IDLE na Caixa de Entrada (chega na hora), e uma volta completa a cada 10 min (ou o
  intervalo de Ajustes ▸ Geral). Notificação pelo org.freedesktop.Notifications (Caixa de Entrada, VIPs, todas ou
  nenhuma) só com o app aberto e em segundo plano, como no Mail; clicar abre a mensagem. Número de não lidas na
  Dock pelo LauncherEntry do Unity, que o plank mostra.
- **Regras** (Correio ▸ Regras…, Ajustes ▸ Regras, clique direito na mensagem ▸ Criar Regra a Partir desta
  Mensagem…; `regras.py` e `editor_regras.py`): condições De, Para (e Cc), Assunto, Corpo (o texto já baixado, ou a
  prévia) e Tem anexo, com contém / não contém / é, sem acento e sem caixa; todas ou qualquer uma; numa conta ou em
  todas. Ações: mover para uma caixa (exige a conta), marcar como lida, sinalizar (cor) e mover para o Lixo (o mesmo
  do Apagar). Rodam de cima para baixo (arrastar ou ▲ ▼), ligam e desligam, e "Parar de avaliar outras regras".
  Agem nas mensagens que chegam à Caixa de Entrada (lidas ou não) a cada sincronização (IDLE, intervalo, Obter
  Mensagens), no trabalhador da conta, antes da notificação (a que saiu da Caixa de Entrada não avisa); a primeira
  sincronização de uma conta não as aplica nas antigas. "Aplicar Agora…" roda uma regra nas mensagens já baixadas
  de uma caixa, e Mensagem ▸ Aplicar Regras (⌥⌘L), todas nas selecionadas; ambas com andamento, Parar e o número do
  que foi feito. Em lote no servidor (UID STORE; UID MOVE, ou COPY + \Deleted + UID EXPUNGE). Arquivo
  `~/.config/macbook-correio/regras.json` (0600, sem segredos). Só com o app aberto: não há serviço em segundo plano.
  Gancho da classificação inteligente (spam, propaganda, newsletters; a fazer): `regras.CLASSIFICADORES`.
- **Apagar Todas as Mensagens…** (clique direito na caixa e menu Caixa de Correio): conta no servidor (STATUS), pede
  confirmação e manda TODAS para o Lixo da conta (não só as do cache), em lotes de 500 UIDs (UID SEARCH ALL + UID
  MOVE), sem baixar nada, com andamento e Parar; as subpastas não mudam. No Lixo vira **Esvaziar o Lixo…**: apaga de
  vez (\Deleted + UID EXPUNGE), e o botão só liga depois de marcar "Entendo que as mensagens não poderão ser
  recuperadas".
- **Mais**: Caixas Inteligentes (De, Para, Assunto, Conteúdo, não lida, sinalizada, com anexo, últimos N dias,
  categoria; todas ou qualquer uma), Nova Caixa de Correio…, Apagar Itens Apagados, Apagar Lixo Eletrônico,
  Marcar Todas como Lidas, VIPs, Fonte Original (⌥⌘U), Salvar Como… (.eml), Salvar Anexos…, Imprimir (⌘P),
  tema claro/escuro (~/.config/macbook-aparencia), uma instância só, mailto:.

## Diário (diagnóstico)

`~/.local/state/pomar/correio.log` (0600, até 2 × 256 KB): cada passo da entrada OAuth2 (navegador aberto, volta
ao localhost, troca do código, escopos concedidos, renovação) e das conexões IMAP/SMTP, e os erros. Nunca leva
tokens, códigos, segredos nem senhas (são cortados antes de gravar). Os erros de entrada também aparecem em
vermelho no diálogo, numa caixa de aviso e na própria página do navegador.

## Cache

`~/.local/share/pomar/correio/correio.db` (SQLite em WAL, 0600): cabeçalhos, marcadores, corpos (os pequenos e
recentes vêm junto, para a prévia; os outros ao abrir), índice de busca, histórico de endereços, Enviar Depois e
Lembrar-me. As prévias que faltam (mensagens grandes, ou além das 60 por pasta da
sincronização) são pedidas só para as linhas visíveis da lista, até 40 por vez, com os primeiros 64 KB de cada
mensagem (`BODY.PEEK[]<0.65536>`, não marca como lida); text/plain vazio usa o HTML. Mensagens até 1 MB guardam o bruto comprimido (anexos sem rede); nas maiores, o anexo é baixado sozinho
(`BODY.PEEK[seção]`) quando você o abre. Mensagens acima de 8 MB só baixam com o botão. Anexos abertos ficam em
`~/.cache/pomar/correio/anexos` (0600). Configuração (sem senhas) em `~/.config/macbook-correio.json`.

## Contas: Gmail, iCloud, Yahoo, Outlook

- **Google (Gmail)**: botão "Entrar com o Google" (OAuth2, abaixo), só quando o computador tem o client ID **e** o
  `client_secret` de um cliente OAuth do Google (o Google não troca o código pelo token sem o segredo). Sem eles (a
  cópia pública traz só o client ID, com o segredo vazio), o botão some: o diálogo diz em uma linha que a entrada
  pelo Google não está disponível e já mostra os campos da senha de app. Com o botão, também dá para escolher
  "Usar uma senha de app" (Conta Google ▸ Segurança ▸ Verificação em duas etapas ▸ Senhas de app; a senha normal
  não funciona por IMAP). Gmail já guarda as enviadas: o Correio não duplica.
- **Outlook.com / Hotmail / Live**: botão "Entrar com a Microsoft" (OAuth2). A Microsoft desligou a senha
  (autenticação básica) para IMAP/SMTP das contas pessoais.
- **iCloud**: senha de app em appleid.apple.com ▸ Iniciar Sessão e Segurança ▸ Senhas Específicas de App.
- **Yahoo!**: senha de app em Segurança da Conta ▸ Gerar senha de app.

## OAuth2 (oauth.py)

Como no Mail do macOS: escolha o provedor ▸ "Entrar com a Microsoft"/"Entrar com o Google" ▸ o navegador abre a
página do provedor ▸ você entra e permite ▸ a página diz "Pronto, pode voltar ao Mail" ▸ a conta aparece com o nome
e o endereço já preenchidos (vêm do id_token).

- Fluxo Authorization Code com **PKCE (S256)**, cliente público (app de desktop). A resposta volta para um servidor
  HTTP de uma vez só em 127.0.0.1/::1, porta livre qualquer, pelo endereço `http://localhost:<porta>/`; o `state`
  é conferido (resposta com outro `state` é recusada). Espera até 5 minutos; o botão vira "Cancelar".
- Escopos: Microsoft `https://outlook.office.com/IMAP.AccessAsUser.All https://outlook.office.com/SMTP.Send
  offline_access openid email profile` (autoridade `consumers`: contas pessoais); Google
  `https://mail.google.com/ openid email profile`, com `access_type=offline&prompt=consent`.
- Servidores: Outlook `outlook.office365.com:993` (TLS) e `smtp-mail.outlook.com:587` (STARTTLS); Gmail
  `imap.gmail.com:993` e `smtp.gmail.com:465` (TLS). Autenticação XOAUTH2 no IMAP, no IDLE e no SMTP.
- **Só o refresh token vai para o chaveiro** (item `application=pomar-correio, conta=<id>, tipo=oauth2-refresh`),
  e só depois que o IMAP e o SMTP aceitam a entrada. O token de acesso fica na memória, com a validade; vencido, ou
  recusado pelo servidor, é renovado sozinho (e o pedido, repetido uma vez). Se o provedor devolve um refresh token
  novo (rotação), ele substitui o antigo. Remover a conta apaga o item.
- Google com "consentimento granular": se a caixa de acesso ao Gmail ficar desmarcada, o Correio avisa ("Faltou
  permitir o acesso ao e-mail") em vez de criar uma conta que não entra.
- Acesso revogado (senha trocada, app removido da conta): a barra de estado pede Ajustes ▸ Contas ▸ **Entrar de
  novo**, que refaz a entrada com o endereço sugerido.
- Uma conta "Outra Conta de Mail…" com "Autenticar com OAuth2" continua lendo o token de acesso de um item
  `tipo=oauth2` no chaveiro (posto por uma ferramenta externa).

### Onde ficam os client IDs

Nada de client ID no código. O Correio lê, nesta ordem (o último vale mais):

1. `/usr/local/share/pomar/correio/oauth.json`: o do sistema. O `instalar.sh` o instala só se existir um
   `correio/oauth.json` preenchido no repositório (modelo vazio: `oauth.json.exemplo`).
2. `~/.config/macbook-correio/oauth.json`: o do usuário.

```json
{"microsoft": {"client_id": "…"}, "google": {"client_id": "…", "client_secret": "…"}}
```

- **Microsoft** (portal Azure ▸ Registros de aplicativo): contas pessoais da Microsoft; plataforma "Aplicativos
  móveis e de área de trabalho" com o URI de redirecionamento `http://localhost` (a Microsoft aceita qualquer
  porta nele). Sem segredo de cliente. As permissões são pedidas na entrada (consentimento dinâmico); se quiser
  listá-las: Microsoft Graph ▸ delegadas ▸ `IMAP.AccessAsUser.All`, `SMTP.Send`, `offline_access`, `openid`,
  `email`, `profile`.
- **Google** (Google Cloud ▸ APIs e serviços ▸ Credenciais): ID do cliente OAuth do tipo "App para computador";
  tela de consentimento com o escopo `https://mail.google.com/`. O "client secret" desse tipo de app vai no
  arquivo do computador (o Google o trata como pouco secreto, mas o Pomar não o publica). Enquanto o app estiver "Em teste", só entram os
  usuários de teste cadastrados, e o refresh token vence em 7 dias.

O `client_secret` do Google não entra em repositório nenhum: fica só no `oauth.json` do computador. O
`instalar.sh` junta o `oauth.json` do repositório ao instalado e, se o computador já tem um `client_secret` (e o
repositório não), mantém o par ID + segredo do computador. Quem quiser o botão numa instalação própria cria o seu
cliente "App para computador" e põe ID e segredo num dos dois arquivos acima.

Sem client ID da Microsoft, o botão "Entrar com a Microsoft" fica desligado e o Correio explica onde colocá-lo. Sem
o cliente do Google (ID e segredo), o Gmail vai direto para a senha de app.

## Testes

`python3 teste_correio.py [/usr/local/bin/macbook-correio]` — offscreen, **sem rede**: `servidor_falso.py` sobe um
IMAP4rev1 (IDLE, MOVE, UIDPLUS, SPECIAL-USE, STARTTLS, APPEND, XOAUTH2), um SMTP (AUTH, STARTTLS, XOAUTH2) e um
OAuth2 falso (autorização e token, com PKCE, renovação, rotação e revogação) em 127.0.0.1;
`amostras.py` gera as mensagens (texto, newsletter HTML com imagens remotas, script, iframe e pixel de rastreio,
anexos, imagem cid:, conversa de 3, assuntos UTF-8 e encoded-words ISO-8859-1). O chaveiro é o da memória e uma
trava recusa qualquer conexão fora de 127.0.0.1 (o último caso confere que ninguém tentou). TLS é testado com um
certificado próprio gerado pelo openssl na hora (e que sem a CA o certificado é recusado).

`POMAR_CORREIO_DEMO=1 macbook-correio` abre com uma conta de exemplo nesses servidores falsos (para as capturas).

## Limites

- Sem Exchange (EWS). OAuth2 só para Microsoft (contas pessoais) e Google, e só com os client IDs no oauth.json.
- Enviar Depois e Lembrar-me só disparam com o app aberto (o Mail também precisa dele, ou do iCloud).
- Sem Desfazer (⌘Z) para Apagar/Mover; sem S/MIME/PGP. Regras só com o app aberto e no cliente (não são as do
  servidor do Gmail/Outlook).
- O HTML é o do QTextDocument: tabelas, cores, fontes e imagens, mas CSS limitado (sem float, flex, max-width);
  newsletters ficam legíveis, não idênticas a um navegador. Ver DECISOES (medição contra o QtWebEngine).
- Olhada Rápida própria (imagens e texto); os Arquivos não têm uma linha de comando para a dele.
- Rascunhos e conversas são por conta. A busca é no cache local (o que já foi baixado).
