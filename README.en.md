[🇧🇷 Português](README.md) · 🇺🇸 English

# Pomar Mail

The macOS Mail app: IMAP accounts (iCloud, Gmail, Yahoo and others), conversations, VIPs, flags and blocked remote content.

Part of **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, which brings the Mac way of working to any computer running Ubuntu 24.04, especially old Macs. Development happens in `pomar-os`; this repository is a copy synced on every release, for anyone who wants to study or reuse just this program. The interface is in Brazilian Portuguese (in Pomar OS this app is called **Correio**).

![Mail](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/correio.webp)

## What it does

- Unified Inbox, VIPs, Flagged, Drafts, Sent and every account’s mailboxes
- Two-line previews, threaded conversations, the blue unread dot, flags in Mail’s colours and the attachment clip
- Remote content blocked until “Load Remote Content”; no JavaScript and no hidden network requests
- New Message with Cc, Bcc, rich or plain text, drag-and-drop attachments, signatures and Send Later
- Mail arrives instantly (IMAP IDLE), with notifications and the unread count on the Dock
- Search with suggestions (From:, Subject:), Smart Mailboxes, Categories and Remind Me
- Passwords only in the system keyring; Gmail, iCloud and Yahoo with an app password

## Shortcuts

| Shortcut | What it does |
|---|---|
| ⌘N | new message |
| ⇧⌘N | get mail |
| ⌘R / ⇧⌘R | reply / reply all |
| ⇧⌘F | forward |
| ⌘⌫ | delete |
| ⌃⌘A | archive |
| ⇧⌘J | junk |
| ⇧⌘L | flag |
| ⇧⌘U | mark as unread |
| ⌥⌘F | search |
| ⌘L | filter unread |
| ⌘1…⌘5 | favourites |
| ⇧⌘D | send |
| ⌥⌘U | raw source |

## Use

The easiest way is to install the whole of Pomar OS: see the [install guide](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALL.en.md).

To study or run just this program on Ubuntu 24.04 with KDE Plasma 5, the code is in `src/` (with `src/comum/`, the library shared by the apps). Dependencies for each app are listed in step `75-macos.sh` of pomar-os.

The names shown on screen come from the brand package (`src/comum/marca.py`).

## Tests

The `teste_*.py` files run headless (`QT_QPA_PLATFORM=offscreen`) with fake data and services.

## License and authors

GPL-3.0. Created by **Alan Grossi** and **Claude** (Anthropic), 2026.

