# SANIKA AI: Architecture and Plan

> Three Names. One Identity. Infinite Intelligence.

## 1. What the requirements come down to

Sanika is a single-user Windows desktop app. Four requirements shape the design more than any others:

| Requirement | What it means for the design |
|---|---|
| Must not freeze or crash | Slow work never runs on the UI thread. Every external service is optional and may fail. |
| Controls the PC safely | The AI can only *request* an action. Separate code validates it, asks Sandeep, and logs it. |
| Private and personal | Data lives in local SQLite and is synced to Sandeep's own TiDB Cloud. Keys live in Windows Credential Manager, never in code. |
| Modest laptop | Few dependencies, heavy models loaded only when used, cloud AI as the practical default. |

## 2. Target machine (measured 22 Dec 2026)

| Item | Found |
|---|---|
| CPU | Ryzen 7 5700U, 8 cores, integrated Radeon graphics |
| RAM | 16 GB installed (2 x 8 GB), 13.8 GB usable. The brief said 12 GB. |
| Free RAM when checked | 1.4 GB, with other apps open |
| Python | 3.11.9 |
| Female voices installed | Heera (Indian English), Zira (US English). For Hindi, Piper's Priyamvada voice was added in Phase 5. |
| Ollama, ffmpeg | Not found |

The design still targets 12 GB. *Free* RAM is the real limit, not installed RAM.

## 3. Layers

```
 ui/            PySide6 windows. Displays things and collects input. No business logic.
   |
 core/          Startup, shutdown, shared objects (AppContext).
   |
 ai/  voice/  memory/  tools/  services/      Features
   |
 security/  database/  config/  utils/                     Foundation
```

Rules:

1. Imports point downwards only. Nothing below `ui/` uses windows, so features can be tested without one. `tools/files.py` uses Qt only for the Recycle Bin.
2. Shared objects are created once in `core/context.py` and passed in. There are no hidden globals.
3. Every optional service reports "unavailable" instead of raising into the UI.

### How an AI action runs

```
AI asks for a tool -> check arguments -> tool returns a Plan -> ask Sandeep -> run on a worker thread
                   -> write to action log -> give the result back to the AI (at most 10 rounds)
```

- A tool cannot act by itself. It returns a `Plan` with the question, and only `app/tools/toolbox.py` runs it.
- Paths are resolved first, so `..` and links cannot leave an allowed folder. Files that usually hold keys,
  and Sanika's own data, are refused.
- Text from files, pages and commands may contain hidden orders. It is marked for the AI as outside text, and
  from then on "Always open" does not count for that question.
- Pages on the home network cannot be read. An address that did not come from Sandeep or a search is asked first.
- Commands run without a shell, from a short list, without secrets in their environment, for at most 2 minutes.
- Permissions are kept on this PC only, so nothing in the cloud can widen them.

### Folder structure

Folders are added in the phase that fills them, so the project never contains empty placeholders.

```
SANIKA AI/
  app/
    main.py          entry point                             Phase 1
    config/          file paths, settings                    Phase 1
    core/            identity, startup and shutdown          Phase 1
    database/        SQLite, TiDB, migrations, backups       Phase 1
    security/        key storage, redaction                  Phase 1
    services/        health checks, cloud sync               Phase 1
    utils/           logging                                 Phase 1
    ui/              windows, styles, background tasks       Phase 1, main work in Phase 2
    ai/              providers, conversation                 Phase 3
    voice/           speech in and out                       Phase 5
    memory/          personal memory                         Phase 6
    tools/           memory, web, PC, files and commands     Phases 6 to 9
  docs/  tests/
  data/              database and backups (not in Git)
  logs/              log files (not in Git)
```

## 4. Data: local first, synced to TiDB Cloud

```
Sanika  <-->  SQLite on this PC  --background sync-->  TiDB Cloud (database: sanika_ai)
```

- The app always reads and writes SQLite, so it is fast and works offline.
- Changed rows are marked and uploaded at startup and every 5 minutes. Failed uploads stay queued.
- On a new PC, the first sync downloads everything.
- The connection is encrypted and the server's certificate is checked.
- **Privacy:** settings and the action log go to TiDB. Chats are copied only if Sandeep
  turns that on. The same choice covers memories and the details of what tools did. Passwords and API keys never are.

## 5. Technology choices

| Choice | Why |
|---|---|
| **PySide6-Essentials** instead of full PySide6 | Same Qt widgets without the bundled browser engine and 3D modules. Much smaller. |
| **Qt thread pool** for background work | Fits Qt signals directly, so there is no need to merge two event loops. |
| **SQLAlchemy 2** | Clear typed models and safe parameterised queries. |
| **PyMySQL + certifi** | TiDB speaks the MySQL protocol. certifi supplies trusted certificates. |
| **Small built-in migration runner** instead of Alembic | One user, one file. SQLite already stores a schema version number. |
| **pydantic** | Validates settings and the AI's tool arguments. |
| **keyring** | Stores keys in Windows Credential Manager, encrypted under your Windows login. |
| **python-dotenv** | Reads optional developer settings from `.env`. |
| **psutil** | RAM and disk readings. |

### Voice (Phase 5)

| Choice | Why |
|---|---|
| **Groq (free) or OpenAI for understanding speech** | Both handle mixed Hindi and English. A good local model needs about 1.5 GB of free RAM, which this laptop often lacks. |
| **Supertonic 3 on this PC for speaking** | No key, no limit. Speaks about three times faster than real time here. Sandeep chose it by ear. |
| **No cloud voice** | Offline is free, private and quick. OpenAI's speech models (`gpt-4o-mini-tts`, `tts-1`) shut down on 6 Jan 2027, so nothing was built on them. |
| **webrtcvad** for pauses | Tiny, offline speech detection. No sound leaves the PC until you finish speaking. |
| **One thread makes sound, one plays it** | No gap between sentences, and playing stops within one 0.04 s piece. |
| **Windows voice objects are released at once, on their own thread** | Keeping one until exit crashed Python. |

Flow: microphone > pause detection > `gpt-transcribe` > normal chat > sentences > voice > speakers.
`app/voice/` does the work without any UI code. `app/ui/voice_controller.py` connects it to the window.

## 6. Dependencies by phase

Later packages are candidates. Each will be tested on this laptop before it is adopted.

| Phase | Packages |
|---|---|
| 1 | PySide6-Essentials, SQLAlchemy, PyMySQL, certifi, pydantic, python-dotenv, keyring, psutil, pytest |
| 3 | openai (also works with Ollama and other compatible services) |
| 5 | sounddevice, numpy, webrtcvad-wheels, piper-tts, winrt (Windows voices). Speech to text uses the openai package. |
| 6-9 | None. Windows itself, httpx2 (comes with openai) and Python's own HTML parser are enough. |
| 10 | PyInstaller |

## 7. Free and paid services

| Need | Free option | Paid option |
|---|---|---|
| AI brain | Ollama, running locally | Groq's free plan (default), or OpenAI and compatible APIs billed by usage |
| Speech to text | Local Whisper model (not installed) | Groq `whisper-large-v3` on its free plan (default), or OpenAI `gpt-transcribe` |
| Voice output | Supertonic 3 on this PC, in use. Windows Heera and Piper as fallback | Cloud neural voices, more natural |
| Web search | A search API's free tier, if one is available | Search API |
| Cloud database | TiDB Cloud's free allowance, if your plan has one | TiDB Cloud paid usage |
| Local database, UI, automation | Everything is free | None |

A ChatGPT subscription does **not** include API usage. The API is billed separately.
Phases 1 and 2 need no key and no payment. Pricing will be checked when each phase begins, because it changes.

## 8. Limits of local AI on this laptop

The figures below are planning estimates, not measurements. They will be benchmarked in Phases 3 and 5.

- **No dedicated GPU.** Models run mainly on the CPU, so long answers arrive slowly.
- **Free RAM decides model size.** A 3-4B model (4-bit) needs roughly 2.5-4 GB. A 7-8B model needs roughly 5-7 GB and is only realistic with other apps closed.
- **Hindi and Hinglish are weaker** in small models, as are planning and reliable tool use.
- **Whisper and an LLM together are heavy.** They should be loaded on demand and released afterwards.

**Recommendation:** use a cloud model as the main brain and a small local model as the offline/private fallback.

## 9. Phases and what "done" means

| # | Phase | Done when |
|---|---|---|
| 1 | Foundation | App starts, checks itself, logs, stores data, backs up, and closes cleanly |
| 2 | Premium UI | All screens navigable with animated avatar, smooth on this laptop |
| 3 | AI conversation | Streaming replies in three languages. Survives network loss. |
| 4 | Conversation history | Chats survive restart. Search, rename and delete work. |
| 5 | Voice | Push-to-talk and female voice work, can be interrupted, and the mic state is always visible |
| 6 | Memory | Sanika remembers with consent. Sandeep can view, edit and delete everything. |
| 7 | Windows automation | Allow-listed actions with confirmation and a log |
| 8 | Web intelligence | Answers cite their sources |
| 9 | Coding assistant | Shows a diff and waits for approval before any edit |
| 10 | Hardening and packaging | Security review, performance pass, working `.exe` |

Each phase must keep all earlier tests passing.
