🇧🇷 Português · [🇺🇸 English](README.en.md)

# Pomar Correio

O Mail do macOS: contas IMAP (iCloud, Gmail, Yahoo e outras), conversas, VIPs, bandeiras e conteúdo remoto bloqueado.

Faz parte do **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, que dá o jeito do Mac a qualquer computador com Ubuntu 24.04, principalmente aos Macs antigos. O desenvolvimento acontece no `pomar-os`; este repositório é uma cópia sincronizada a cada versão, para quem quer estudar ou reaproveitar só este programa.

![Correio](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/correio.webp)

## O que faz

- Caixa de Entrada unificada, VIPs, Sinalizadas, Rascunhos, Enviadas e as caixas de cada conta
- Lista com prévia de duas linhas, conversas agrupadas, ponto azul, bandeiras nas cores do Mail e clipe de anexo
- Conteúdo remoto bloqueado até “Carregar Conteúdo Remoto”; sem JavaScript e sem pedidos de rede escondidos
- Nova Mensagem com Cc, Cco, texto formatado ou simples, anexos por arrastar, assinatura e Enviar Depois
- Chega na hora (IMAP IDLE), com notificação e o número de não lidas na Dock
- Busca com sugestões (De:, Assunto:), Caixas Inteligentes, Categorias e Lembrar-me
- Senhas só no chaveiro do sistema; Gmail, iCloud e Yahoo por senha de app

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

## Usar

O jeito mais simples é instalar o Pomar OS inteiro: veja o [guia de instalação](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALAR.md).

Para estudar ou rodar só este programa num Ubuntu 24.04 com KDE Plasma 5, o código está em `src/` (com `src/comum/`, a biblioteca comum dos apps). As dependências de cada app estão na etapa `75-macos.sh` do pomar-os.

Os nomes que aparecem na tela vêm do pacote de marca (`src/comum/marca.py`).

## Testes

Os arquivos `teste_*.py` rodam sem tela (`QT_QPA_PLATFORM=offscreen`), com dados e serviços falsos.

## Licença e autores

GPL-3.0. Criado por **Alan Grossi** e **Claude** (Anthropic), 2026.

