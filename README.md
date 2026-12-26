🇧🇷 Português · [🇺🇸 English](README.en.md)

# Pomar Correio

O Mail do macOS: contas IMAP (iCloud, Gmail, Outlook.com, Yahoo e outras), conversas, VIPs, bandeiras e conteúdo remoto bloqueado.

Faz parte do **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, que dá o jeito do Mac a qualquer computador com Ubuntu 24.04, principalmente aos Macs antigos. O desenvolvimento acontece no `pomar-os`; este repositório é uma cópia sincronizada a cada versão, para quem quer estudar ou reaproveitar só este programa.

![Correio](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/correio.webp)

## O que faz

- Caixa de Entrada unificada, VIPs, Sinalizadas, Rascunhos, Enviadas e as caixas de cada conta
- Lista com prévia de duas linhas, conversas agrupadas, ponto azul, bandeiras nas cores do Mail e clipe de anexo
- Conteúdo remoto bloqueado até “Carregar Conteúdo Remoto”; sem JavaScript e sem pedidos de rede escondidos
- Nova Mensagem com Cc, Cco, texto formatado ou simples, anexos por arrastar, assinatura e Enviar Depois
- Chega na hora (IMAP IDLE), com notificação e o número de não lidas na Dock
- Busca com sugestões (De:, Assunto:), Caixas Inteligentes, Categorias e Lembrar-me
- Outlook, Hotmail e Live com “Entrar com a Microsoft”: a entrada é no navegador (OAuth2 com PKCE) e o Correio nunca vê a sua senha
- Gmail com “Entrar com o Google” quando o computador tem um cliente OAuth do Google configurado; sem ele, por senha de app
- Regras como as do Mail e do Outlook: pelo remetente, destinatário, assunto, corpo ou anexo, movem para uma caixa, marcam como lidas, sinalizam ou mandam para o Lixo as mensagens que chegam (com o Correio aberto); “Aplicar Agora” numa caixa e “Criar Regra a Partir desta Mensagem…”
- Apagar Todas as Mensagens de uma caixa (vão para o Lixo, em lotes no servidor, com andamento) e Esvaziar o Lixo, com confirmação
- Caixas em árvore na barra lateral, como no Mail: subpastas dentro da mãe; Nova Caixa, Renomear e Apagar Caixa de Correio (as mensagens vão para o Lixo)
- Prévias de duas linhas também nas mensagens que ainda não foram baixadas; conta nova aparece na hora, sem reiniciar
- Erros de entrada visíveis, em vermelho, e um diário sem senhas nem tokens em ~/.local/state/pomar/correio.log
- Senhas e tokens só no chaveiro do sistema; iCloud e Yahoo por senha de app

## Atalhos

| Atalho | O que faz |
|---|---|
| ⌘N | nova mensagem |
| ⇧⌘N | obter mensagens |
| ⌘R / ⇧⌘R | responder / responder a todos |
| ⇧⌘F | encaminhar |
| ⌘⌫ | apagar |
| ⌃⌘A | arquivar |
| ⇧⌘J | lixo eletrônico |
| ⇧⌘L | sinalizar |
| ⇧⌘U | marcar como não lida |
| ⌥⌘F | buscar |
| ⌘L | filtrar não lidas |
| ⌘1…⌘5 | favoritos |
| ⇧⌘D | enviar |
| ⌥⌘U | fonte original |
| ⌥⌘L | aplicar regras |

## Gmail: “Entrar com o Google” ou senha de app

O Google só conclui a entrada pelo navegador com o segredo do app (`client_secret`) de um cliente OAuth do Google, e esse segredo não vai no código público. Por isso, numa instalação comum, o Correio não mostra “Entrar com o Google”: avisa em uma linha e oferece a **senha de app** (Conta Google ▸ Segurança ▸ Verificação em duas etapas ▸ Senhas de app), que entra pelo IMAP e pelo SMTP do Gmail.

Para ter o botão, crie o seu próprio cliente OAuth no Google Cloud e coloque-o no computador:

1. Google Cloud ▸ APIs e serviços ▸ Tela de consentimento OAuth: tipo Externo, com o escopo `https://mail.google.com/` (enquanto o app estiver “Em teste”, cadastre as contas que vão usar).
2. Credenciais ▸ Criar credenciais ▸ ID do cliente OAuth ▸ tipo **App para computador**.
3. Ponha o ID e o segredo em `/usr/local/share/pomar/correio/oauth.json` (para todos os usuários) ou em `~/.config/macbook-correio/oauth.json` (só para você):

```json
{"google": {"client_id": "…apps.googleusercontent.com", "client_secret": "…"}}
```

Abra o Adicionar Conta de novo: “Entrar com o Google” aparece. Reinstalar o Correio não mexe no seu cliente: com um `client_secret` já instalado, o instalador mantém o par (ID e segredo) do computador.

## Usar

O jeito mais simples é instalar o Pomar OS inteiro: veja o [guia de instalação](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALAR.md).

Para estudar ou rodar só este programa num Ubuntu 24.04 com KDE Plasma 5, o código está em `src/` (com `src/comum/`, a biblioteca comum dos apps). As dependências de cada app estão na etapa `75-macos.sh` do pomar-os.

Os nomes que aparecem na tela vêm do pacote de marca (`src/comum/marca.py`).

## Testes

Os arquivos `teste_*.py` rodam sem tela (`QT_QPA_PLATFORM=offscreen`), com dados e serviços falsos.

## Licença e autores

GPL-3.0. Criado por **Alan Grossi** e **Claude** (Anthropic), 2026.

