# Rio Desktop

An AI assistant for Windows that runs on your own PC. It chats, writes and runs code, uses a browser, researches the web and
can be used from your phone. It comes with its own model, and works with other local models or your own API keys too.

*Made by Arcsteel Reactor Studios.*

![Rio Desktop](docs/screenshot.png)

## What it does

- **Chat and Code modes.** In Code mode Rio reads and edits files, runs commands, keeps a task list and starts helpers that work side by side.
- **Any model.** Rio-9B runs locally with llama.cpp. You can also download models from a catalogue, connect Ollama, LM Studio or another
  OpenAI-compatible server, or use keys for OpenAI, Anthropic, Gemini, OpenRouter, Groq, Mistral, DeepSeek or xAI.
- **Deep research.** Many searches at once, pages compared, sources linked. Add a screenshot of a website and Rio looks for the site it shows.
- **Rewind.** Go back to any of your messages: the conversation, the files Rio changed with its own file tools, or both.
- **Browser and desktop control.** A browser pane that you and Rio share, and Sky Wave, which lets Rio use the PC's screen after you allow it.
- **Tools.** MCP servers, email, skills, scheduled tasks and tools that Rio makes for itself.
- **Memory and voice.** It remembers things between chats, and can talk with you using voices that run on the PC.
- **Phone and laptop.** An Android app, Rio Companion for Windows laptops and a web page show the same chats. Other people can have their own account on your PC.
- **KaliBridge** (optional). A Kali Linux computer in Docker for Rio. Only use it on systems you own or are allowed to test.

## Install it

Get the files from the [Releases page](../../releases/latest):

| File | For |
|---|---|
| `RioSetup-….exe` | the PC that runs Rio (64-bit Windows 10 or 11). Rio downloads its model, about 6 GB, the first time |
| `RioCompanionSetup-….exe` | a Windows laptop that should use the Rio on that PC |
| `Rio-….apk` | an Android phone (Android 11 or newer) |

Windows may warn that the publisher is unknown, because the installers aren't signed.

**Laptop:** on the PC, open Rio's settings, then Advanced, and press "Connect a computer". Type the address it shows in Rio Companion,
compare the safety code, and sign in with the other code.

**Phone:** the first time, plug the phone into the PC with USB debugging on and connect it in Rio's settings. That installs the app and
links it to your PC. The APK alone can't do the linking.

Away from home, both need [Tailscale](https://tailscale.com) on the PC and on the device.

## Run it from source

You need 64-bit Windows 10 or 11, Python 3.11 and Microsoft Edge. Rio-9B is a download of about 6 GB, and an 8 GB graphics card is
recommended for it. You don't need it if you use another model.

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
5. Rio Companion: `.venv\Scripts\python packaging\companion\build.py`, then `ISCC.exe packaging\companion\companion.iss`

## Safety

- Rio can run commands and change files with your rights. By default it asks first. **Auto-approve** turns most of those questions off, so use it with care.
- Web pages, emails and files can hold instructions meant to trick an AI. Settings has a protection for that, which is off by default.
- Rewind and Undo only cover Rio's own file tools, not what commands change.
- Only connect phones and people you trust. Don't open Rio's port to the internet; use a private network such as Tailscale.

## Where things are

| Folder | What it holds |
|---|---|
| `desktop` | the app: the local server, the tools and the page (`desktop/web`) |
| `agent` | the basic tools, shared with the training scripts |
| `kalibridge` | the optional Kali Linux add-on |
| `packaging` | the installer, the Android app and Rio Companion |
| `tests` | the tests |
| `data`, `eval`, `tools`, `train.py` | how the Rio-9B model was trained and measured: see [docs/MODEL.md](docs/MODEL.md) |

## Licence

[MIT](LICENSE). Parts made by others are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
