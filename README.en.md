[🇧🇷 Português](README.md) · 🇺🇸 English

# Pomar Mail

The macOS Mail app: IMAP accounts (iCloud, Gmail, Outlook.com, Yahoo and others), conversations, VIPs, flags and blocked remote content.

Part of **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, which brings the Mac way of working to any computer running Ubuntu 24.04, especially old Macs. Development happens in `pomar-os`; this repository is a copy synced on every release, for anyone who wants to study or reuse just this program. The interface is in Brazilian Portuguese (in Pomar OS this app is called **Correio**).

![Mail](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/correio.webp)

## What it does

- Unified Inbox, VIPs, Flagged, Drafts, Sent and every account’s mailboxes
- Two-line previews, threaded conversations, the blue unread dot, flags in Mail’s colours and the attachment clip
- Remote content blocked until “Load Remote Content”; no JavaScript and no hidden network requests
- New Message with Cc, Bcc, rich or plain text, drag-and-drop attachments, signatures and Send Later
- Mail arrives instantly (IMAP IDLE), with notifications and the unread count on the Dock
- Search with suggestions (From:, Subject:), Smart Mailboxes, Categories and Remind Me
- Outlook, Hotmail and Live with “Sign in with Microsoft”: you sign in in the browser (OAuth2 with PKCE) and the app never sees your password
- Gmail with “Sign in with Google” when the computer has a Google OAuth client configured; without one, with an app password
- Rules like Mail’s and Outlook’s: by sender, recipient, subject, body or attachment, they move incoming messages to a mailbox, mark them as read, flag them or send them to the Trash (while Mail is open); “Apply Now” on a mailbox and “Create Rule from This Message…”
- Delete All Messages in a mailbox (they go to the Trash, in batches on the server, with progress) and Empty Trash, with a confirmation
- Mailboxes as a tree in the sidebar, like Mail: subfolders inside their parent; New Mailbox, Rename and Delete Mailbox (messages go to the Trash)
- Two-line previews even for messages not downloaded yet; a new account shows up right away, without a restart
- Sign-in errors shown in red, and a log without passwords or tokens in ~/.local/state/pomar/correio.log
- Passwords and tokens only in the system keyring; iCloud and Yahoo with an app password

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
| ⌥⌘L | apply rules |

## Gmail: “Sign in with Google” or an app password

Google only completes the browser sign-in with the app secret (`client_secret`) of a Google OAuth client, and that secret is not part of the public code. So, on a regular install, Mail does not show “Sign in with Google”: it says so in one line and offers an **app password** instead (Google Account ▸ Security ▸ 2-Step Verification ▸ App passwords), which signs in through Gmail's IMAP and SMTP.

To get the button, create your own OAuth client in Google Cloud and put it on the computer:

1. Google Cloud ▸ APIs & Services ▸ OAuth consent screen: External, with the `https://mail.google.com/` scope (while the app is “Testing”, add the accounts that will use it).
2. Credentials ▸ Create credentials ▸ OAuth client ID ▸ type **Desktop app**.
3. Put the ID and secret in `/usr/local/share/pomar/correio/oauth.json` (for every user) or in `~/.config/macbook-correio/oauth.json` (just for you):

```json
{"google": {"client_id": "…apps.googleusercontent.com", "client_secret": "…"}}
```

Open Add Account again: “Sign in with Google” shows up. Reinstalling Mail leaves your client alone: when a `client_secret` is already installed, the installer keeps the computer's ID and secret pair.

## Use

The easiest way is to install the whole of Pomar OS: see the [install guide](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALL.en.md).

To study or run just this program on Ubuntu 24.04 with KDE Plasma 5, the code is in `src/` (with `src/comum/`, the library shared by the apps). Dependencies for each app are listed in step `75-macos.sh` of pomar-os.

The names shown on screen come from the brand package (`src/comum/marca.py`).

## Tests

The `teste_*.py` files run headless (`QT_QPA_PLATFORM=offscreen`) with fake data and services.

## License and authors

GPL-3.0. Created by **Alan Grossi** and **Claude** (Anthropic), 2026.

