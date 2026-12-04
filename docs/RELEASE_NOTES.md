# Personal Assistant 1.31.14

A personal AI assistant for Windows: it talks, listens and gets things done on your PC, in English, Urdu or almost any language. Free.

## Download and install

| File | For whom |
|---|---|
| **`Personal-Assistant-Setup.exe`** | everyone: the one file you need |
| `Personal-Assistant-1.31.14.zip` | the same Setup in a folder with the instructions (if your browser blocks `.exe` files) |
| `SHA256.txt` | to check the download (optional) |
| *Source code (zip / tar.gz)* | developers only: **there is no app inside** |

1. Open `Personal-Assistant-Setup.exe`. If Windows says *"Windows protected your PC"*, press **More info → Run anyway** (the app isn't code-signed).
2. Press **Next** through the steps (every step already has a good answer), then **Install** and **Finish**. No admin password needed.
3. Open **Personal Assistant** from the Desktop or the Start Menu.

Windows 10 (1809 or newer) or 11, 64-bit. Updating: run this Setup; your settings, memories and keys stay. Problems: [Install help](https://github.com/gulmuhammad-sudo/Jarvis-Ai-Personal-Assistant/blob/main/docs/INSTALL.md).

**Urdu:** `Personal-Assistant-Setup.exe` download karke kholein. Windows roke to **More info → Run anyway**. Phir Next dabate jayen. *Source code* wali file mein app nahi hoti.

## 1.31.14: updated model and updated agent

- **Free AI on every PC, set up for you.** Setup now puts "Free AI on this PC" first (keys are optional). The app looks at the PC
  it's on (memory, graphics card, processor, free space), installs Ollama (free, about 2 GB, checked twice and its signature
  confirmed by Windows before it runs, no administrator needed) and downloads the Qwen 2.5 model that fits that PC: it talks and
  does work with the assistant's tools, offline, and nothing leaves the PC.
- Already installed? The app asks once: "Free AI on this PC?", with your PC's numbers. Or AI Models › Install and set up for me.

## 1.31.13: bugs and bugs fixed

- **Fixed:** after a headset was plugged in, hands-free could pick the wrong device and not start; error answers from news and the picture service left a connection open.
- **Cleaner code:** unused functions and imports taken out; every file checked.

## 1.31.10 to 1.31.12: updates, parts, a security audit

- **Settings › Updates:** looks for a new version only with your consent, checks a download twice, installs with a restore point first; go back to an earlier version with your data from then.
- **Parts of the app** you don't use can be turned off (their page and the AI's tools go, nothing is deleted).
- **Security audit:** no website can show the app inside its own page; vault addresses open only as web pages.

## 1.31.9: empty space is full

- The left menu fills its whole height; one group is open, in a tall window all three.

## 1.31.8: the language you ask for, a tidier window

- **"Urdu mein batao", "Hindi mein bolo", "translate to Arabic":** the answer stays in that language's own letters, typed and in Live calls. Otherwise Roman Urdu as always.
- **Top right:** Lock, Stop, Details, Settings; the rest in one menu. **Left menu** in groups that open.

## 1.31.7: other PCs and sync

- Pair your PCs with a code (Settings › Devices): ask each other, send files, sync memories, notes, tasks and calendar straight from PC to PC, no cloud.

## 1.31.6: phone, API, connections

- **Your phone** (Settings › Devices, off by default): chat, tasks and agenda in your own Wi-Fi, encrypted. Scan the picture, press Allow on the PC. The phone's browser warns once about the certificate: it is this PC's own.
- **API** for your own programs on this PC, with keys; **connections** to ntfy, Telegram, Discord, Slack, Home Assistant or any address, asked every time.

## 1.31.5: backup, health, repair

- **Backup** (Settings › Backup): one encrypted file, by button or by itself; put back all or parts, with a restore point first. Also before every new version.
- **Health** (Settings › Health): 22 parts looked at, Fix buttons, repairs, a report without names or keys.

## 1.31.4: Setup shows the theme you choose

- Light, Dark or Auto on Setup's Look page changes Setup itself, at once. An update opens in the theme you already use.

## 1.31.3: look and feel

- **Every page in the middle**, with its tabs across it, like Settings.
- **Activity:** take one thing out, or clear all.
- **Command Center panels open large** and close again, with a movement and a fade.
- **Voice box:** one layout at every size. The waves beside the talk button move with **your** voice only.
- **Memory graph:** drag, zoom, click a dot to read and change it, fold, find, open large.
- The app's first answer never waits for the internet.

## 1.31.2: vault and privacy lock

- **Vault:** passwords, cards, documents, notes and files, encrypted on your PC; the AI has no way in. Opens with your master password, Windows Hello, or the recovery code (write it down).
- **Privacy lock:** lock the whole app with Windows Hello or a PIN, from the button, Ctrl+L, or by itself.

## Theme glitch fix (1.31.1)

- After changing an option (theme, voice, model, any switch) it jumped back to the old one and forth again. Every option now changes once and stays.
- The app's status is answered at once (1.5 seconds before), so the whole window feels quicker.

## New in 1.31

A new **Privacy** page:

- **Going out:** which services the app talked to, how often, what goes there. **Local only:** one switch, and nothing the app does leaves the PC.
- **Microphone & screen:** when the app used them and why, a sign while the microphone is in use, and Windows' own list for all programs.
- **Permissions** (also for one hour), **who may read what**, **what is kept** and for how long.
- **Timeline:** everything day by day, with search, CSV and "Ask again".

## New in 1.30.0

A new **Studio** page:

- **Media:** what is playing on your PC, its controls and the volume; your own music and videos with playlists; free internet radio. It gets quieter by itself while someone speaks or something rings.
- **Recorder:** record the screen, a window or a tab, with the computer's sound and your microphone if you want. Never silent: only its button starts it, Windows asks what to share, a red bar and a small REC window stay visible.
- **Images:** crop, turn, size, colours, text (Urdu too), see-through background, on your PC; and make pictures online for free.

## New in 1.29.0

- **Travel:** trips with a day-by-day plan, packing lists (also Umrah, business, family), papers, budget, weather and the time there. Nothing is booked.
- **Meetings:** agenda, notes, decisions and actions that become tasks. It can write down what is said: only if you start it and everyone agrees, with a red bar on every page; sound is never saved.
- **People:** birthdays with reminders, notes, an optional daily check-in, and how the assistant talks with you (butler, warm, cheerful, calm, professional).

## New in 1.28.0

- **Learn:** flashcards that come back just before you would forget them. Study with the mouse, the keyboard or by voice ("quiz me"); import from text, CSV or Anki.
- **Fitness:** water, steps, sleep, weight and workouts, with daily targets, charts and reminders. Private: the assistant can't read it until you allow it.

## If you come from 1.7.1


- **A new look:** glass panels everywhere, light and dark.
- **Daily page:** timers that survive a restart, stopwatch, focus rounds, alarms that ring until stopped, world clock, and news with your own sources.
- **Planner:** calendar, tasks, notes, goals and habits, a private journal, your own record of money, and Gmail (reading and drafts; it can't send).
- **Documents:** reads and makes Word, Excel, PowerPoint and PDF, and searches inside the folders you choose.
- **Voices:** Pakistani voices, men's and women's; voices and speech recognition that work offline on your PC (optional downloads).
- **Agents, automations and plans:** specialists, routines, and longer tasks shown step by step. Local AI with Ollama if you want.
- **Windows and PC care:** windows side by side, workspaces, app updates through winget, internet check.
- **Safer:** approvals per kind of action (Ask / Allow / Never), encrypted keys, Emergency Stop, text from the web never counts as an instruction.
- **Setup:** an update never leaves you without a working app, clear messages when something is missing (WebView2, free space), and a picture while it unpacks.

Every change: [CHANGELOG](https://github.com/gulmuhammad-sudo/Jarvis-Ai-Personal-Assistant/blob/main/docs/CHANGELOG.md).
