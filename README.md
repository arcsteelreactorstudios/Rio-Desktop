# RioFlow

An AI assistant for Windows that runs on your own PC. It talks, writes and runs code, uses a browser, researches the web and
can be used from your phone. You choose the AI model: a free one from Hugging Face, another local one, or a service you have an API key for.

*Made by Arcsteel Reactor Studios.* *It was called Rio before version 1.0.35. Some file and folder names still say Rio, so that updates keep working.*

![RioFlow](docs/screenshot.png)

## What it does

- **Chats that do the work.** RioFlow reads and edits files, runs commands, keeps a task list and starts helpers that work side by side. A new project gets
  a folder of its own in Documents.
- **Any model.** Choose one from Hugging Face when RioFlow first opens; it runs on your PC with llama.cpp. You can also connect Ollama, LM Studio or another
  OpenAI-compatible server, or use keys for OpenAI, Anthropic, Gemini, OpenRouter, Groq, Mistral, DeepSeek or xAI.
- **Deep research.** Many searches at once, pages compared, sources linked. Add a screenshot of a website and RioFlow looks for the site it shows.
- **Rewind.** Go back to any of your messages: the conversation, the files RioFlow changed with its own file tools, or both.
- **Files in the chat.** Videos, sounds, pictures, PDFs and documents that RioFlow makes play and open right under its reply, also on the phone.
- **Knowledge.** Give RioFlow files or a website. The model reads every page, writes down what it says without menus and log-in pages, and connects
  the things in it in a graph. Every chat can look things up there. A small search model (133 MB, optional) finds them by meaning.
- **Automations.** Teach RioFlow a job once, in words or with a screen recording of up to 2 hours. It asks when it is stuck, remembers what helped, and starts the job
  by hand, at set times or when a program opens. A video needs a model that can see pictures, and a one-time download of Whisper (1.8 or 6.2 GB).
- **Plans.** Hand over a plan document for a big job. A coordinator splits it into tasks, a fresh worker does each one, and it goes on after a crash or restart.
  Also from a command line: `Rio.exe run --plan plan.md`.
- **Surveillance.** Cameras of the PC or the network watch your home. When something moves, a model that can see pictures looks at it, and RioFlow alerts you
  about strangers or tells you later what happened. It can mistake people: it is a help, not an alarm system.
- **Messengers.** Use RioFlow from Telegram, Discord, Slack or WhatsApp with a bot of your own. The settings show the steps.
- **An API for your models.** Share the models of this PC with other programs on your network, as an OpenAI-compatible server with a key. Off by default.
- **Library, Study and Compare.** Saved prompts, assistants and notes; flashcards, quizzes, mind maps and spoken conversations; one question to up to 4 models.
- **Changes.** See, review and commit what changed in a git project, or let a chat work on a copy.
- **Your data.** Bring in chats from ChatGPT or Claude, make backups, save chats as files, and use folders, pins, branches and temporary chats.
- **Browser and desktop control.** A browser pane that you and RioFlow share, and Sky Wave, which lets RioFlow use the PC's screen after you allow it.
- **Tools.** MCP servers, email, skills, scheduled tasks and tools that RioFlow makes for itself.
- **PC check and smart home.** It can look for crashes, driver errors and full drives, and use WLED, Shelly, Tasmota, Philips Hue, Roku and Home Assistant
  devices that you connect.
- **Memory and voice.** It remembers things between chats, and can talk with you using voices that run on the PC.
- **Phone and laptop.** An Android app, RioFlow Companion for Windows laptops and a web page show the same chats. RioFlow can also
  work on that laptop instead of the PC, once you switch it on there. Other people can have their own account on your PC.
- **Updates itself.** RioFlow and the Companion install new releases from this page. Only releases signed by the maker are accepted, and you can switch it off.
- **KaliBridge** (optional). A Kali Linux computer in Docker for RioFlow. Only use it on systems you own or are allowed to test.

## Install it

Get the files from the [Releases page](../../releases/latest):

| File | For |
|---|---|
| `RioFlowSetup-….exe` | the PC that runs RioFlow (64-bit Windows 10 or 11). You choose the AI model when it first opens |
| `RioFlowCompanionSetup-….exe` | a Windows laptop that should use the RioFlow on that PC |
| `RioFlow-….apk` | an Android phone (Android 11 or newer) |

Windows may warn that the publisher is unknown, because the installers aren't signed.

**Laptop:** on the PC, open RioFlow's settings, then Advanced, and press "Connect a computer". Type the address it shows in RioFlow Companion,
compare the safety code, and sign in with the other code. To let RioFlow work on the laptop, tick "Let RioFlow work on this computer" at the bottom of that window.

**Updates:** from version 1.0.43 on, RioFlow looks for new releases every few hours and installs them when nothing is running and you are away. The Companion
installs them when its window is closed. Older versions have to be updated by hand once. `update.signed` on the Releases page is for the apps, not for you.

**Phone:** the first time, plug the phone into the PC with USB debugging on and connect it in RioFlow's settings. That installs the app and
links it to your PC. The APK alone can't do the linking.

Away from home, both need [Tailscale](https://tailscale.com) on the PC and on the device.

## Run it from source

You need 64-bit Windows 10 or 11, Python 3.11 and Microsoft Edge. Most models are a download of 3 to 6 GB, and an 8 GB graphics card is
recommended. You need neither if your model runs somewhere else.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\pythonw -m desktop.main
```

Chats and settings are kept in `%USERPROFILE%\.rio`, and API keys in Windows Credential Manager. The app's engine goes in
`tools\llama-b13544`: unpack the Windows x64 Vulkan zip of [llama.cpp b13544](https://github.com/ggml-org/llama.cpp/releases/tag/b13544) there.

## Test it

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python tests\run.py            # everything, or: tests\run.py rewind people
```

The tests use made-up data in a temporary folder. They don't touch your chats, a running model or the graphics card.

## Build the installer

1. Put llama.cpp in `tools\llama-b13544`, as above.
2. Build the phone app (needs a JDK and the Android SDK): `.venv\Scripts\python packaging\android\build.py`
   The first build makes your own signing key in `packaging\android`. Back it up and **never publish it**: whoever has it can make updates
   that phones accept as yours. Git ignores it.
3. Build the program: `.venv\Scripts\pyinstaller packaging\rio.spec --noconfirm --distpath packaging\dist --workpath packaging\build`
4. Build the installer with [Inno Setup 6](https://jrsoftware.org/isinfo.php): `ISCC.exe packaging\rio.iss`
5. RioFlow Companion: `.venv\Scripts\python packaging\companion\build.py`, then `ISCC.exe packaging\companion\companion.iss`

## Safety

- RioFlow can run commands and change files with your rights. By default it asks first. **Auto-approve** turns most of those questions off, so use it with care.
- Web pages, emails and files can hold instructions meant to trick an AI. Settings has a protection for that, which is off by default.
- Rewind and Undo only cover RioFlow's own file tools, not what commands change.
- Surveillance pictures stay on the PC and are deleted after a few days, but an online model gets the ones it looks at. Follow your country's rules for cameras.
- Only connect phones and people you trust. Don't open RioFlow's port to the internet; use a private network such as Tailscale.

## Where things are

| Folder | What it holds |
|---|---|
| `desktop` | the app: the local server, the tools and the page (`desktop/web`) |
| `agent` | the basic tools, shared with the training scripts |
| `kalibridge` | the optional Kali Linux add-on |
| `packaging` | the installer, the Android app and RioFlow Companion |
| `tests` | the tests |
| `data`, `eval`, `tools`, `train.py` | how Rio-9B, a separate model from the first versions, was trained and measured: see [docs/MODEL.md](docs/MODEL.md) |

## Licence

[MIT](LICENSE). Parts made by others are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
