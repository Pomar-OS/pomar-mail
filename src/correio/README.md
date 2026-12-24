# Correio (o Mail do Pomar OS)

Cliente de e-mail próprio, no estilo do Mail do macOS Sequoia. O Mail da Apple é fechado; este é feito do zero em
PyQt5, com o motor só na biblioteca padrão do Python (imaplib, smtplib, email, sqlite3). Nome público "Correio";
com a marca `apple`, "Mail" (chave `mail`, ver INTEGRAR.md).

Binário: `macbook-correio` (`macbook-correio mailto:...` abre uma Nova Mensagem; `--nova` também).

## O que tem

- **Contas** IMAP/SMTP com TLS (TLS direto ou STARTTLS): iCloud, Google, Outlook.com, Yahoo! e Outra Conta de
  Mail… (servidores à mão). Sem TLS, só para 127.0.0.1.
- **Senhas só no chaveiro** do sistema, pelo Secret Service (python3-secretstorage, sessão cifrada). No Plasma quem
  responde é o KWallet (kwalletd5 implementa a API). Nunca em arquivo, log, linha de comando ou saída de teste.
  A senha só é gravada depois que o servidor a aceita.
- **Barra lateral**: Favoritos (Caixa de Entrada unificada, com cada conta embaixo quando há mais de uma; VIPs;
  Sinalizadas; Rascunhos; Enviadas; Lembrar-me e Enviar Depois quando há itens), Caixas Inteligentes e as caixas
  de cada conta (Caixa de Entrada, Rascunhos, Enviadas, Lixo Eletrônico, Lixo, Arquivo e as outras), com as não lidas.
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
- **Mais**: Caixas Inteligentes (De, Para, Assunto, Conteúdo, não lida, sinalizada, com anexo, últimos N dias,
  categoria; todas ou qualquer uma), Nova Caixa de Correio…, Apagar Itens Apagados, Apagar Lixo Eletrônico,
  Marcar Todas como Lidas, VIPs, Fonte Original (⌥⌘U), Salvar Como… (.eml), Salvar Anexos…, Imprimir (⌘P),
  tema claro/escuro (~/.config/macbook-aparencia), uma instância só, mailto:.

## Cache

`~/.local/share/pomar/correio/correio.db` (SQLite em WAL, 0600): cabeçalhos, marcadores, corpos (os pequenos e
recentes vêm junto, para a prévia; os outros ao abrir), índice de busca, histórico de endereços, Enviar Depois e
Lembrar-me. Mensagens até 1 MB guardam o bruto comprimido (anexos sem rede); nas maiores, o anexo é baixado sozinho
(`BODY.PEEK[seção]`) quando você o abre. Mensagens acima de 8 MB só baixam com o botão. Anexos abertos ficam em
`~/.cache/pomar/correio/anexos` (0600). Configuração (sem senhas) em `~/.config/macbook-correio.json`.

## Contas: Gmail, iCloud, Yahoo, Outlook

- **Gmail**: precisa de uma **senha de app** (Conta Google ▸ Segurança ▸ Verificação em duas etapas ▸ Senhas de
  app). A senha normal não funciona por IMAP. Gmail já guarda as enviadas: o Correio não duplica.
- **iCloud**: senha de app em appleid.apple.com ▸ Iniciar Sessão e Segurança ▸ Senhas Específicas de App.
- **Yahoo!**: senha de app em Segurança da Conta ▸ Gerar senha de app.
- **Outlook.com / Hotmail / Live**: a Microsoft desligou a senha (autenticação básica) para IMAP/SMTP das contas
  pessoais; precisa de OAuth2. Fica o gancho abaixo.

### Gancho OAuth2 (XOAUTH2)

Nada foi registrado em provedor nenhum: OAuth precisa de um client ID do dono. O motor já fala XOAUTH2 no IMAP, no
IDLE e no SMTP para contas com `"auth": "oauth2"` (Outra Conta ▸ "Autenticar com OAuth2"). O token de acesso vem de:

1. `motor.registrar_oauth(func)`: `func(conta)` devolve o token (um módulo que faça o fluxo OAuth com o client ID
   registrado pelo dono, e a renovação com o refresh token, guardado no chaveiro); ou
2. um item no chaveiro com os atributos `application=pomar-correio`, `conta=<id>`, `tipo=oauth2` (por exemplo,
   colocado por uma ferramenta externa).

## Testes

`python3 teste_correio.py [/usr/local/bin/macbook-correio]` — offscreen, **sem rede**: `servidor_falso.py` sobe um
IMAP4rev1 (IDLE, MOVE, UIDPLUS, SPECIAL-USE, STARTTLS, APPEND, XOAUTH2) e um SMTP (AUTH, STARTTLS) em 127.0.0.1;
`amostras.py` gera as mensagens (texto, newsletter HTML com imagens remotas, script, iframe e pixel de rastreio,
anexos, imagem cid:, conversa de 3, assuntos UTF-8 e encoded-words ISO-8859-1). O chaveiro é o da memória e uma
trava recusa qualquer conexão fora de 127.0.0.1 (o último caso confere que ninguém tentou). TLS é testado com um
certificado próprio gerado pelo openssl na hora (e que sem a CA o certificado é recusado).

`POMAR_CORREIO_DEMO=1 macbook-correio` abre com uma conta de exemplo nesses servidores falsos (para as capturas).

## Limites

- Sem Exchange (EWS) e sem OAuth pronto (ver o gancho). Outlook.com pessoal não entra por senha.
- Enviar Depois e Lembrar-me só disparam com o app aberto (o Mail também precisa dele, ou do iCloud).
- Sem Desfazer (⌘Z) para Apagar/Mover; sem regras de filtro; sem S/MIME/PGP.
- O HTML é o do QTextDocument: tabelas, cores, fontes e imagens, mas CSS limitado (sem float, flex, max-width);
  newsletters ficam legíveis, não idênticas a um navegador. Ver DECISOES (medição contra o QtWebEngine).
- Olhada Rápida própria (imagens e texto); os Arquivos não têm uma linha de comando para a dele.
- Rascunhos e conversas são por conta. A busca é no cache local (o que já foi baixado).
