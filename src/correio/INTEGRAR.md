# Integrar: Correio (o Mail do macOS)

Tudo está em `scripts/remote/arquivos/correio/`. Fora desta pasta nada foi alterado.
Nome público "Correio"; na marca `apple`, "Mail" (chave `mail`, seção 3). O app já lê `marca.nome('mail', 'Correio')`
(menu do app, "Sair do …", "Sobre …", notificações).

## 1. Instalação (75-macos.sh)

Depois do Calendário (antes do bloco "7) Aplica agora na sessão aberta"):

```bash
# Correio (estilo Mail): IMAP/SMTP, senhas só no chaveiro (Secret Service do KWallet), padrão de mailto:
bash "$ARQ/correio/instalar.sh" "$DESKTOP_USER" || aviso "Correio não instalado"
```

No bloco `--remover`:

```bash
  bash "$ARQ/correio/instalar.sh" --remover "$DESKTOP_USER" || true
```

Pacotes (o `instalar.sh` instala se faltar; podem ir na linha `apt_i`): `python3-secretstorage` (puxa
`python3-jeepney`; o `python3-cryptography` já vem no 24.04) e `python3-dbus` (já instalado; número na Dock).
Nada de QtWebEngine (ver DECISOES).

## 2. Padrões, Dock e Apps (não editei)

`70-usuario.sh`, junto dos outros `padrao` (o `instalar.sh` grava o mesmo; assim o 70-usuario continua a fonte única):

```bash
padrao macbook-correio.desktop x-scheme-handler/mailto
```

Dock: o Mail fica na Dock padrão do macOS logo depois do navegador (Finder, Launchpad, Safari, Mensagens, **Mail**,
Mapas, Fotos…). Proposta para a linha `for a in arquivos macbook-launchpad ...` do `70-usuario.sh`:

```
for a in arquivos macbook-launchpad google-chrome macbook-correio youtube firefox firefox_firefox macbook-musica vlc macbook-previa macbook-fotos macbook-lembretes macbook-notas macbook-calendario libreoffice-startcenter macbook-editor macbook-calculadora org.kde.konsole macbook-loja systemsettings; do
```

Apps: `macos/launchpad.py` já tem `'macbook-correio.desktop'` em `PRIMEIRA` (depois do Firefox), nada a fazer.
O `.desktop` tem `Categories=Network;Email;Office;Qt;` (cai em Produtividade/Social se sair da primeira página).

## 3. Marca (proposta; não editei os arquivos de marca)

As três mudanças juntas (o `teste_marca.py` confere que `PADRAO` = `marca/pomar/nomes`):

- `marca/pomar/nomes`: `mail=Correio` e `mail.genero=m`
- `marca/apple/nomes`: `mail=Mail` e `mail.genero=m`
- `comum/marca.py`, `PADRAO`: `'mail': 'Correio', 'mail.genero': 'm',`

O `macbook-correio.desktop` já tem `X-Pomar-Nome=mail` e `X-Pomar-Name[en]={mail}` (como o do Editor). **Se a chave
não entrar, tirar essas duas linhas** (o aplicar-marca.sh escreveria "mail" no nome).
Palavras de busca: o `.desktop` já tem `Keywords=correio;mail;e-mail;...`.

## 4. Testes (85-testes.sh)

```bash
teste_app "Correio"              correio/teste_correio.py /usr/local/bin/macbook-correio
chk "Correio: padrão de mailto:"       "[ \"\$(sess xdg-mime query default x-scheme-handler/mailto)\" = macbook-correio.desktop ]"
chk "Correio: chaveiro (secretstorage)" "python3 -c 'import secretstorage'"
chk "Correio: Secret Service na sessão" "sess qdbus org.freedesktop.secrets / >/dev/null"
```

O teste não usa rede nem contas reais (servidores falsos em 127.0.0.1, chaveiro na memória, trava que recusa
qualquer outro endereço); roda em ~15 s. Formato: linhas `OK    correio: …` / `FALHA correio: …` e
`== Correio: n/m OK`.

Capturas (conta de exemplo em servidores falsos locais, dados temporários; não toca a conta real):

```bash
  POMAR_CORREIO_DEMO=1 app 46-correio        macbook-correio
  POMAR_CORREIO_DEMO=1 MACBOOK_APARENCIA=escuro app 46b-correio-escuro macbook-correio
```

(se o `app` não repassar variáveis, `app 46-correio env POMAR_CORREIO_DEMO=1 macbook-correio`, como no Relógio.)

## 5. docs/DECISOES.md

| Data | Decisão | Motivo |
|---|---|---|
| 2026-12-24 | Correio próprio (`macbook-correio`, PyQt5, estilo Mail do Sequoia), sem fork | O Mail da Apple é fechado; Thunderbird/KMail/Evolution trazem a interface deles. O nosso segue o Mail: Favoritos com Caixa de Entrada unificada, VIPs e Sinalizadas, lista com prévia de 2 linhas, conversas, bandeiras com as cores do Mail, categorias, Caixas Inteligentes, Lembrar-me e Enviar Depois |
| 2026-12-24 | Motor só com a biblioteca padrão: imaplib, smtplib, email, sqlite3 (FTS5); IDLE numa conexão própria com select() | O imaplib do Python 3.12 não tem IDLE; uma conexão separada na Caixa de Entrada, renovada a cada 25 min, traz a mensagem na hora sem travar a fila de comandos |
| 2026-12-24 | HTML das mensagens no QTextBrowser, não no QtWebEngine | Medido na VM com uma newsletter de 12 produtos: QTextBrowser 117 MB e 0,44 s de CPU num processo; QtWebEngine (JS desligado, interceptador bloqueando a rede) 458–473 MB em 4 processos e 1,35–1,46 s de CPU, e ainda exigiria python3-pyqt5.qtwebengine. O QTextBrowser não faz pedido de rede nenhum (o loadResource só entrega o que é da mensagem) e a newsletter fica legível. O QtWebEngine sem filtro chegou a seguir o meta refresh do e-mail |
| 2026-12-24 | Conteúdo remoto bloqueado por padrão (Proteger Atividade do Mail); liberado, quem baixa é o app (só imagens http/https, até 5 MB) | Pixels de rastreio e imagens remotas revelam quando e onde o e-mail foi aberto. O filtro html_seguro tira script, iframe, form, meta, link, @import, on*= e javascript: antes de mostrar |
| 2026-12-24 | Senhas só no chaveiro pelo Secret Service (python3-secretstorage), que no Plasma é o KWallet | Nada de senha em arquivo, log ou linha de comando. O kwalletd5 5.115 do 24.04 responde org.freedesktop.secrets; sem carteira padrão, o Correio usa a primeira coleção, ou cria uma (o KWallet mostra o assistente dele uma vez). Testado na VM com um Secret Service real (gnome-keyring numa sessão D-Bus particular, removido depois) |
| 2026-12-24 | Gmail/iCloud/Yahoo por senha de app; OAuth2 só como gancho (XOAUTH2) | OAuth exige um client ID registrado pelo dono; nada foi registrado. Outlook.com pessoal já não aceita senha: fica para quando houver o client ID |
| 2026-12-24 | Notificações e Enviar Depois/Lembrar-me só com o app aberto | Como o Mail (sem iCloud); um serviço em segundo plano fica para depois, se fizer falta |
| 2026-12-24 | Número de não lidas na Dock pelo com.canonical.Unity.LauncherEntry | O plank escuta esse sinal; sem custo e sem processo novo |

## 6. scripts/publicar/apps.py

```python
    dict(repo='pomar-mail', nome='Correio', en='Mail', pagina='correio',
         papel='Mail', papel_en='Mail',
         fontes=['correio'], bin='macbook-correio',
         imagens=['correio', 'correio-escuro', 'correio-nova'],
         resumo='O Mail do macOS: contas IMAP (iCloud, Gmail, Yahoo e outras), conversas, VIPs, bandeiras e conteúdo remoto bloqueado.',
         resumo_en='The macOS Mail app: IMAP accounts (iCloud, Gmail, Yahoo and others), conversations, VIPs, flags and blocked remote content.',
         itens=['Caixa de Entrada unificada, VIPs, Sinalizadas, Rascunhos, Enviadas e as caixas de cada conta',
                'Lista com prévia de duas linhas, conversas agrupadas, ponto azul, bandeiras nas cores do Mail e clipe de anexo',
                'Conteúdo remoto bloqueado até “Carregar Conteúdo Remoto”; sem JavaScript e sem pedidos de rede escondidos',
                'Nova Mensagem com Cc, Cco, texto formatado ou simples, anexos por arrastar, assinatura e Enviar Depois',
                'Chega na hora (IMAP IDLE), com notificação e o número de não lidas na Dock',
                'Busca com sugestões (De:, Assunto:), Caixas Inteligentes, Categorias e Lembrar-me',
                'Senhas só no chaveiro do sistema; Gmail, iCloud e Yahoo por senha de app'],
         itens_en=['Unified Inbox, VIPs, Flagged, Drafts, Sent and every account’s mailboxes',
                   'Two-line previews, threaded conversations, the blue unread dot, flags in Mail’s colours and the attachment clip',
                   'Remote content blocked until “Load Remote Content”; no JavaScript and no hidden network requests',
                   'New Message with Cc, Bcc, rich or plain text, drag-and-drop attachments, signatures and Send Later',
                   'Mail arrives instantly (IMAP IDLE), with notifications and the unread count on the Dock',
                   'Search with suggestions (From:, Subject:), Smart Mailboxes, Categories and Remind Me',
                   'Passwords only in the system keyring; Gmail, iCloud and Yahoo with an app password'],
         atalhos=[('⌘N', 'nova mensagem', 'new message'), ('⇧⌘N', 'obter mensagens', 'get mail'),
                  ('⌘R / ⇧⌘R', 'responder / responder a todos', 'reply / reply all'), ('⇧⌘F', 'encaminhar', 'forward'),
                  ('⌘⌫', 'apagar', 'delete'), ('⌃⌘A', 'arquivar', 'archive'), ('⇧⌘J', 'lixo eletrônico', 'junk'),
                  ('⇧⌘L', 'sinalizar', 'flag'), ('⇧⌘U', 'marcar como não lida', 'mark as unread'),
                  ('⌥⌘F', 'buscar', 'search'), ('⌘L', 'filtrar não lidas', 'filter unread'),
                  ('⌘1…⌘5', 'favoritos', 'favourites'), ('⇧⌘D', 'enviar', 'send'), ('⌥⌘U', 'fonte original', 'raw source')]),
```

EQUIVALENCIAS (macOS → Pomar):

| pt | en |
|---|---|
| Mail → Correio (`macbook-correio`) | Mail → Correio (`macbook-correio`) |
| Mail ▸ Ajustes ▸ Privacidade ▸ Proteger Atividade do Mail → o mesmo (bloqueia o conteúdo remoto) | Mail ▸ Settings ▸ Privacy ▸ Protect Mail Activity → the same (blocks remote content) |
| Senhas do Mail no Acesso às Chaves → no chaveiro do sistema (KWallet, pelo Secret Service) | Mail passwords in Keychain Access → in the system keyring (KWallet, via Secret Service) |
| Contas da Internet (Google, iCloud) → Correio ▸ Adicionar Conta… (senha de app) | Internet Accounts (Google, iCloud) → Correio ▸ Add Account… (app password) |
| Leitor de e-mail padrão → Ajustes ▸ Geral do Correio (mailto:) | Default email reader → Correio Settings ▸ General (mailto:) |
| Enviar Depois / Lembrar-me / Categorias → os mesmos (Enviar Depois e Lembrar-me com o app aberto) | Send Later / Remind Me / Categories → the same (Send Later and Remind Me while the app is open) |
