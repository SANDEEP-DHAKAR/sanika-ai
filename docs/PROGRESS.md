# Progress

| Phase | Status |
|---|---|
| 1 Foundation | Built and tested. TiDB login and sync confirmed on 22 Dec 2026. |
| 2 Premium UI | Built and tested |
| 3 AI conversation | Built and tested. Real replies from Groq confirmed on 22 Dec 2026. |
| 4 Conversation history | Built and tested |
| 5 Voice | Built and tested, except the wake word. Real speech recognition is still to be confirmed. |
| 6 Memory | Built and tested |
| 7 PC control | Built and tested |
| 8 Web | Built and tested. Weather, page reading and short facts were tried on the real internet. |
| 9 Coding assistant | Built and tested |
| 10 Security, speed, packaging | Built and tested. `Sanika.exe` starts, and all three voices work in it. |

Tried with the real Groq model on 22 Dec 2026: it saved a memory, gave the weather, and found, fixed and tested
a bug in a small project (10 requests, 21 s). It also claimed to have opened an app that was refused, and answered
from memory when a search found nothing. The app now states both facts itself. These fixes were
tested with prepared answers, not yet with the real model.

## Works today (version 0.10.2, 22 Dec 2026)

- Seven screens: Dashboard, Chat, Memory, Automation, AI settings, Voice settings, Activity.
- Animated avatar and voice waves. They stop using CPU when hidden and follow the Windows
  "Animation effects" setting.
- Live CPU, memory, disk and service status.
- AI and voice preferences are saved. Keys and passwords can be added or removed in the app.
- Activity shows the real action log, with a filter.
- Streaming AI replies with Markdown, code and tables. Stop, Try again and Copy buttons.
- Hindi, Hinglish and English, with recent messages sent as context.
- Groq's free plan for chat and speech (the default), OpenAI, Ollama or another compatible service. Each has its own key, never mixed.
- Clear messages for a wrong key, no credit, no internet, a busy service or a cut connection.
- Chats are saved as they happen and survive a restart, including a half-finished reply.
- Search in titles and messages, rename, and delete with confirmation.
- Copying chats to TiDB is off until it is turned on in AI settings.
- Measured with 500 chats and 20,000 messages: search 0.17 s, opening a chat about 0.25 s.
- Talk by microphone button (stops when you pause) or push-to-talk with F8.
- The microphone needs permission once and is shown in red whenever it is on.
- Sanika reads replies aloud sentence by sentence while they are being written. Code is skipped.
- A natural offline female voice (Supertonic F3, chosen by Sandeep) for Hindi and English together.
  Replies that are read aloud are written with Hindi in Devanagari, because it cannot read Roman Hindi.
- Basic voices as a fallback: Priyamvada for Hindi script, Heera for English and Hinglish.
- Speed, volume, voice, and "when I ask by voice / always / never".
- Interrupt with the microphone or F8. Esc and Stop end the conversation. Measured: silent after 0.07 s.
- The halo and voice waves follow the real loudness.
- Desktop icon and Ctrl+Alt+S open Sanika without a terminal, or show the window that is open.
- Memory: view, add, edit, delete. Asks before saving. Refuses passwords, codes, card and ID numbers.
- 22 tools for memory, web, apps, files, code and commands. Every action is shown and confirmed first,
  except plain reading inside allowed places and apps or sites marked "Always open".
- Code changes are shown as a coloured difference, checked against later edits, and can be undone.
- Continues on a second free Groq model when the first reaches its limit.
- `pip-audit` found no known weakness in the packages on 22 Dec 2026.
- `Sanika.exe`: about 177 MB RAM in a new, empty profile. About 15% of one core while the Dashboard is in front,
  almost nothing on the Chat screen. The animation rests while another app is in front (tested, CPU not measured).
- Continuous conversation: one press, then Sanika listens again after every reply until it is ended.
  Tested with 12 rounds in a row, failed replies, lost connection, noise, interruption and typing in between.
- Premium look: new portrait with a halo that follows the real voice, glass panels, round meters,
  suggestions on an empty chat, title bar in the colours of the app. Every screen checked by eye in two sizes.
- One steady voice: sentences are spoken together and always with the Hindi accent. Before, the pitch jumped
  between sentences.
- Changes in a chat go to TiDB about 2 seconds later instead of within 5 minutes, and connecting asks one
  question instead of about ten. The new time with the real TiDB is not measured yet; the log shows it.
- 321 automated tests pass. The screens were also checked by eye.
- Measured: about 180-205 MB RAM. After both voices had spoken, a separate voice test used 508 MB. The Dashboard uses 14-26% of one CPU core, which is 1-2% of the
  whole processor. The Chat screen uses about 0-1% of one core.

## Not built

- Wake word "Hey Sanika". It needs an offline listening model, which was not downloaded.
- Sending WhatsApp or other messages. Email is prepared, and Sandeep sends it.

## Not verified yet

- OpenAI with a real key. (Groq gave Sandeep a real reply on 22 Dec 2026.)
- Understanding real speech. This needs the API key and Sandeep's own voice. The microphone was not
  opened during testing; Windows only confirmed that it supports the recording format.
  Pause detection was tested with computer-made voices.
- How the voices sound. They were played on the real speaker device at volume 0.
- Web search with a real Tavily key. Ordinary chat after a long task with the real model.
- Ollama, which is not installed.
- Downloading from TiDB to a new PC. Real uploads work; downloading was tested only with a stand-in.

## Known limits

- Groq's free plan allows about 100 requests a day for each of the two models. Tasks with tools use several.
- Without a Tavily key there is no news or full web search, only short facts that may be out of date.
- Wikipedia is not used directly: it refuses programs that do not give a contact address.
- Sanika cannot see screenshots or pictures, and reads only text files (not PDF or Word).
- A confirmed command can do whatever that program can do. Only the start folder is limited.
- Without internet or a Groq or OpenAI key, Sanika can speak but cannot listen.
- The natural voice uses about 400 MB of memory while in use and frees it after 5 quiet minutes.
- Sanika does not listen while she speaks, so she is interrupted with a click, not by voice.
- In a conversation, a TV or other people can be taken for the user.
- F8 works only while Sanika's window is in front.
- A deleted chat stays inside older daily backups until those are replaced.
- On `gpt-6-luna`, tool calling through this API requires thinking depth "Quick".
- Sync is designed for one PC. A new PC downloads everything on its first sync, but two PCs
  in use at once would not see each other's later changes.
