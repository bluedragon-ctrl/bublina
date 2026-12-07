# Bublina – a small voice assistant for children

Bublina runs as a web page served by a small Python server. A child holds a big button (or the space bar), asks a question, and hears a short, friendly answer.

```
browser mic ─▶ /api/voice ─▶ ElevenLabs speech-to-text (Scribe v3)
                               │
typed text ─▶ /api/chat ───────┴─▶ safety filter ─▶ Claude (Haiku 5.5) ─▶ safety filter
                                                    ▲   │ tools        │
                                                    └───┘ calculator, weather, encyclopedia, drawing (and changing pictures), music, sounds, word game, memory game, pong
                                                                   │
browser ◀── text + mp3 ◀── ElevenLabs text-to-speech (Flash v2.5) ◀┘   (skipped in "Text only" mode)
```

API keys stay on the server and are never sent to the browser.

## Setup

You need Python 3.10 or newer.

**Windows shortcut:** double-click `start.bat`. It creates `.venv` (or, on a PC without Python, a portable Python: see [Windows without Python](#windows-without-python-portable)), installs the requirements (and reinstalls them whenever `requirements.txt` changes), and creates `.env` from `.env.example` on the first run. Then it starts `run.py`. Any arguments go to `run.py`, for example `start.bat --http`. The manual steps are below.

```bash
python -m venv .venv
```

```bash
source .venv/bin/activate        # Windows: .venv\Scripts\activate
```

```bash
pip install -r requirements.txt
```

```bash
cp .env.example .env
```

Fill in `.env` (see below), then start the server:

```bash
uvicorn app.server:app --reload
```

Open <http://localhost:8000>.

**Test without ElevenLabs:** with only `ANTHROPIC_API_KEY` set, open the gear icon ⚙︎ and choose *Input: Text* and *Reply: Text only*. The voice options stay greyed out until the ElevenLabs settings are filled in.

### Windows without Python (portable)

On a Windows PC where Python is not installed and you cannot install it, just double-click `start.bat`. When it finds no Python, it runs `scripts\setup-portable.bat`, which:

1. downloads the official *Windows embeddable package* of Python from python.org (about 11 MB) and unpacks it into the `python` folder,
2. points it at the Bublina folder (in its `python3XX._pth` file) and adds pip,
3. installs the requirements into `python\Lib\site-packages`.

Nothing is installed on the computer: no installer, no admin rights, no registry entries, no PATH changes. Delete the `python` folder and it is gone. From then on `start.bat` always uses `python\python.exe` if that folder exists.

It needs Windows 10 (version 1803 or newer) or 11, 64-bit, because it uses the built-in `curl` and `tar`. The Bublina folder must be writable, since `.env`, `logs` and `cache` live there.

**PC without access to python.org or PyPI:** run `scripts\setup-portable.bat` on any other Windows PC with internet, then copy the whole Bublina folder, `python` included, to the target PC (for example on a USB stick). Bublina itself still needs internet access to the Anthropic and ElevenLabs APIs. Leave `.env` out of copies you share, because it holds your API keys.

**Another Python version:** the default is Python 3.13.9. Run `set PYTHON_VERSION=3.14.2` (any version on <https://www.python.org/ftp/python/> that has an `embed-amd64.zip`) in a Command Prompt before `scripts\setup-portable.bat`, after deleting the old `python` folder.

**Tests with the portable Python:** `python\python.exe -m pytest`.

### Getting the keys

| Setting | Where to get it |
|---|---|
| `ANTHROPIC_API_KEY` | <https://console.anthropic.com> → **API Keys** → *Create Key*. Add a little credit under **Billing**. Haiku is very cheap: a typical reply costs a tiny fraction of a cent. |
| `ELEVENLABS_API_KEY` | <https://elevenlabs.io> → your profile (bottom left) → **API Keys** → *Create*. Allow *Speech to Text* and *Text to Speech*. |
| `ELEVENLABS_VOICE_ID` | <https://elevenlabs.io/app/voice-library> → pick a warm, friendly voice that sounds good in Czech → *Add to my voices*. Then in **My Voices**, open the voice's menu → *Copy voice ID*. |
| `ELEVENLABS_VOICE_ID_EN` | Optional, the same way: a native English voice for the English teacher. Empty = the voice above. |

### All settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `CLAUDE_MODEL` | `claude-haiku-5-5` | Claude model. |
| `STT_MODEL` / `TTS_MODEL` | `scribe_v3` / `eleven_flash_v2_5` | ElevenLabs models. `eleven_v4_turbo` sounds more natural but is a bit slower. |
| `ASSISTANT_NAME` | `Bublina` | Name used in the prompt and on the page. |
| `LANGUAGE` | `cs` | Main language. English is always accepted too. |
| `MAX_REPLY_TOKENS` | `300` | Hard cap on reply length. The prompt already keeps replies to 1–3 sentences. |
| `MAX_HISTORY_TURNS` | `10` | How many earlier exchanges Claude sees word for word. |
| `SUMMARIZE_HISTORY` | `true` | Fold older exchanges into short memory notes instead of forgetting them (`false` = simply forget them). |
| `MAX_TURNS_PER_DAY` | `50` | Daily limit for the whole server (`0` = no limit). It survives restarts. |
| `COUNT_BLOCKED_TURNS` | `true` | Blocked questions count toward the limit. |
| `COUNT_TEXT_ONLY_TURNS` | `true` | Text-only replies count toward the limit. |
| `TIMEZONE` | `Europe/Prague` | Decides when "today" starts, for the limit and the logs. |
| `WEATHER_PLACE` | – | Town name for the weather tool, e.g. `Praha`. |
| `WEATHER_LATITUDE` / `WEATHER_LONGITUDE` | – | The town's coordinates. Leave them empty to turn the weather tool off. |
| `ENCYCLOPEDIA` | `true` | Offer the Wikipedia tool (`false` turns it off). |
| `DRAWING` | `true` | Offer the drawing tool. Set `false` on a device without a screen. |
| `MUSIC` | `true` | Offer the music tool (tunes on a piano in the browser). |
| `SOUNDS` | `true` | Offer the sound tool (animal, weather and other sound effects in the browser). |
| `WORD_GAME` | `true` | Offer the word game (like hangman, with bubbles). Set `false` on a device without a screen. |
| `MEMORY_GAME` | `true` | Offer the memory game (pexeso, 5×5 bubble cards). Set `false` on a device without a screen. |
| `PONG` | `true` | Offer pong against Bublina (3 bubbles as lives). Set `false` on a device without a screen. |
| `WIKIPEDIA_USER_AGENT` | `Bublina/1.0 (children's voice assistant; https://github.com/bluedragon-ctrl/bublina)` | How Bublina introduces itself to Wikipedia. It must contain a contact (web address or e-mail), or Wikipedia answers HTTP 403. |
| `PARENT_PIN` | – | PIN for `/parent`. The page stays disabled until you change it from `change-me`. |
| `LOG_RETENTION_DAYS` | `0` | Delete logs older than N days (`0` = keep forever). |
| `API_TRACE_TURNS` | `20` | How many recent turns keep their full API calls for *Under the hood* on the parent page (in memory only; `0` = off). |
| `API_TRACE_DAYS` | `1` | Also save every turn's full API calls to `logs/api/YYYY-MM-DD.jsonl` for analysis, and delete files older than N days besides today (`1` = today and yesterday; `0` = don't save). |
| `DEFAULT_INPUT` / `DEFAULT_REPLY` | `voice` / `spoken` | Starting mode. A browser remembers its own choice after that. |
| `CLAUDE_PRICE_INPUT` / `CLAUDE_PRICE_OUTPUT` | `0.10` / `0.50` | US dollars per million tokens, for the cost estimate on `/parent` (Haiku 5.5 prices). |
| `TTS_PRICE_PER_1K_CHARS` | – | US dollars per 1,000 characters of speech on your ElevenLabs plan. Empty = the parent page shows only the character count. |

## Using it

- **Hear it again:** the speaker button on an answer replays it, and the **R** key replays the newest answer. In *Text only* mode the button reads the answer aloud on request, so speech only costs something when a child wants to hear it.
- **Talk:** hold the big button or the space bar, speak, then let go. The button's label and Bublina's face show what is happening: listening (ripples, raised brows), thinking (thought dots) and speaking (moving mouth). Pressing again while it speaks stops the speech.
- **Greeting:** Bublina's first chat line says hello for the time of day. It only lives in the page: it isn't sent to Claude and doesn't count as a turn.
- **Who to talk to** (the first button in the header, e.g. 🫧 *Bublina* or 🇬🇧 *Angličtina · A1*): pick a persona and, for the English teacher, a level. See [Personas](#personas).
- **Gear icon ⚙︎** (top right): *Input* Voice/Text, *Reply* Spoken/Text only, and *Sky* Live/Always night. Every input and reply combination works and they all share the same history, safety checks, limit and log.
- **↺ New conversation** clears what Bublina remembers, memory notes included.
- **Parent page:** <http://localhost:8000/parent>. Enter the PIN to read the log for any day: what the child said, the reply, whether something was filtered, and how long each step took. A box on top sums up the day: turns, blocked questions, which tools were used, Claude tokens (and how much came from the prompt cache), characters of speech, and roughly what the day cost.
- **Under the hood:** <http://localhost:8000/parent/api> (linked from the parent page) shows how a chatbot works, with real data, for explaining it to adults. For each recent turn it lists every request the server sent (to Claude and ElevenLabs) and the response that came back, as HTTP and JSON, exactly as sent: the instructions, the tool descriptions and the whole conversation that go with *every* Claude request (the model remembers nothing), Claude's `tool_use` request, the tool the server ran and the follow-up request with the `tool_result`, `stop_reason` and the token `usage`. Short notes in plain English explain each step; a question stopped by the word filter or audio from the cache shows that no call was made. API keys are replaced with dots and the audio itself is left out. Only the newest `API_TRACE_TURNS` turns are kept, in server memory, and they are gone after a restart.

## Personas

Bublina can be someone else for a while: an **English teacher** or a **painter** now, maybe a Spanish or maths teacher later. The button at the start of the header lists the personas; a persona with levels shows them as chips under its name. The browser remembers the choice (and the level of each persona).

- **Switching the persona starts a new conversation** (history, memory notes and an open game are forgotten), and the new persona says its own greeting. **Switching the level** keeps the conversation going: the next reply follows the new level.
- The page sends the persona and level with every turn; the server keeps nothing about the children. Each turn's log entry has `persona` (and `level`), and the parent page shows them in the *Mode* column.
- **English teacher** (`prompts/personas/english/`): speaks only English, even when the child answers in Czech (then it helps in English: an easier question, a choice, the start of a sentence). Every reply ends with a question the child can answer. Four levels:

  | Level | Replies | Corrections | `max_tokens` | Speech speed |
  |---|---|---|---|---|
  | Starter | 1–2 very short sentences, yes/no and either/or questions | only says the right version back | 150 | 0.85 |
  | A1 | 2–3 short sentences, simple open questions | says the right version back | 250 | 0.9 |
  | A2 | 3–4 sentences, "why?", "tell me more" | + now and then a short tip | 400 | 1.0 |
  | B1 | 4–6 sentences, discussion | a short tip on one important mistake | 500 | 1.0 |

  **Correction cards:** for a real mistake in the child's last message, Claude adds a tag at the end of its reply, `[fix: I goed to zoo → I went to the zoo | the past of go is went]` (the part after `|` is optional). The server takes it out of the reply, so it is never spoken, and the page shows a green *💡 Řekni to takhle* card under the child's words: their words crossed out, the right version, and the short why. Starter gets no cards; A1 gets cards without the why; A2 and B1 with it. At most one per reply (the code accepts two), only grammar and word choice (never spelling or punctuation, since a machine writes down what the child said). Cards pass through the blocklist with the reply, are logged as `corrections`, and the parent page shows them with ✏️. Claude keeps seeing its own tags in the history, so it keeps writing them the same way.

  Speech-to-text listens for English first and Czech second, so a Czech answer is still understood (not turned into nonsense English). Fixed lines are the English ones, games from the menu use English words, and `ELEVENLABS_VOICE_ID_EN` can give it a native English voice. Edit the texts in `talk.md` and `levels.md`; the numbers are in `persona.json`.
- **Painter** (`prompts/personas/painter/`): Bublina and the child make pictures together. It has only the drawing tools (`draw_picture`, `edit_picture`) and draws bigger pictures: whole scenes of 50–120 shapes (at most 160), each object in its own group so it can be moved or taken away at once. The child then changes the picture bit by bit ("add a sun", "make the house blue"). Questions on other topics get no answer in words: the painter offers to draw them instead ("Shall I draw you a volcano?") and says that plain Bublina is in the menu. Its limits are in `persona.json` (`drawing`): a picture may use up to 8,000 more output tokens, so a big one takes longer than with Bublina, and Claude keeps seeing it for 20 turns. Compare the pictures with `python scripts/draw_samples.py --persona bublina --persona painter`.

  **The easel:** with the painter (`"easel": true` in `persona.json`) the picture on the screen is shown big in place of Bublina's face, which gets small (above the picture on a wide screen, beside it on a phone); the cards in the chat keep each version, small. Under the picture are two buttons. **Zpět** (undo) takes back the last drawing or change, up to 20 steps, without asking Claude (`POST /api/picture/undo`); on its next turn Claude is told that the child pressed undo and sees the picture as it is now. Ids of shapes are never reused, so an id Claude saw earlier never means another shape. **Uložit** (save) downloads the picture as a 1000×1000 PNG. After the page is reloaded, the easel asks the server for the picture (`GET /api/picture`). Undo is not logged.

**How a persona is built.** The system prompt is `prompts/common.md` (who Bublina is, safety, tools, the face; shared by all) followed by the persona's `talk.md` ("How you talk") and the level's section of its `levels.md`. Both parts are cached separately, so switching the level reuses the cached start. A persona is a folder in `prompts/personas/`, with no code:

```
prompts/personas/<id>/
  persona.json   title (cs/en), icon, language, stt, voice_env, tools, greeting, drawing, easel, levels
  talk.md        how this persona talks
  levels.md      one "## <level id>" section per level (only with levels)
  lines.json     fixed lines for a language lines.json lacks (e.g. "es")
  blocklist.txt  blocked words in that language
```

`persona.json` fields, all optional:

| Field | Meaning |
|---|---|
| `title` | Name in the menu, per page language: `{"cs": "Angličtina", "en": "English"}`. `{ASSISTANT_NAME}` works. |
| `icon` | An emoji for the button and the menu. |
| `language` | The persona always answers in this language (and uses its fixed lines). `null` = the child's language, Czech or English. |
| `stt` | `{"primary": "en", "secondary": "cs"}`: the languages speech-to-text listens for. Default: `LANGUAGE` and the other one. |
| `voice_env` | Name of a `.env` setting with this persona's ElevenLabs voice, e.g. `ELEVENLABS_VOICE_ID_EN`. Empty or missing = the normal voice. |
| `tools` | The tools it may use, e.g. `["calculate", "draw_picture"]`. `null` = all enabled tools. |
| `greeting` | Its first line in the chat (not sent to Claude): one line, or one per page language (`{"cs": "Ahoj!", "en": "Hi!"}`). Default: Bublina's greeting. |
| `easel` | `true`: the page shows the picture big, with undo and save buttons (see the painter). |
| `drawing` | How big its pictures may be, e.g. `{"max_shapes": 160, "max_svg_chars": 24000, "extra_tokens": 8000, "keep_turns": 20}`. Defaults: 80 shapes, 8,000 characters, 2,400 extra output tokens while drawing is offered, the picture shown to Claude for 6 turns. With more than 80 shapes, the drawing tool's description no longer says "15 to 30 shapes" but points to the persona's `talk.md`, which should say how big to draw. A request that may write many tokens gets a longer timeout than the usual 20 s (about 150 tokens a second). |
| `levels` | `[{"id": "a1", "title": "A1", "max_tokens": 250, "tts_speed": 0.9}, ...]`. `max_tokens` replaces `MAX_REPLY_TOKENS`; `tts_speed` is 0.7–1.2. The first level is the default. |
| `order` | Position in the menu (Bublina is always first). |

**Adding a persona:** make the folder, restart the server. `tests/test_personas.py` checks every persona: valid JSON, prompt files, known tool names, a `levels.md` section for each level, and for a language other than Czech or English its fixed lines and a `blocklist.txt`. The blocklists of all personas are merged into one list that applies everywhere, so keep entries specific enough not to block innocent words in the other languages. A new language also needs a voice that speaks it well.

## The sky

The background shows the time of day (dawn, day, dusk, night) and the weather (clear, clouds, fog, rain, snow, storm) at home. There is no AI call: the server works it out from today's real sunrise and sunset and the current weather, taken from the same Open-Meteo forecast and cache as the weather tool (`GET /api/sky`, code in `app/sky.py`). The page asks again every 10 minutes and crossfades slowly. Without weather settings, or when Open-Meteo can't be reached, the clock decides the time of day and the sky stays clear.

Bublina, the buttons and the chat keep the same colours on every sky; only the background changes. Rain, snow, clouds and fog move slowly and stop when the device is set to reduce motion. There is no lightning. To keep the night sky all the time, choose *Sky: Always night* under the gear icon.

To preview a sky, add `?sky=phase-weather` to the address, for example <http://localhost:8000/?sky=dusk-rain> or `?sky=night-snow`.

## Tools

Claude can call small programs ("tools") when it needs an exact answer. The page shows each call as a yellow card between the question and the answer, with a friendly line on top. The **?** on the card shows the real call underneath, for example `calculate(expression="347 * 28") → "9716"` or `draw_picture(title="Liška")`. Big chatbots work the same way.

- **Date and time** are not a tool: one line with the current day, date and time (in `TIMEZONE`) is added to the end of the system prompt on every request.
- **Calculator** (`calculate`): `+ - * / // % **`, parentheses, `sqrt`, `abs`, `round`, `floor`, `ceil`, `min`, `max`, plus:
  - `random(a, b)`: a random whole number for dice, coin flips and games.
  - `days_until(day, month)`: days to the next birthday, Christmas and so on.
  - `convert(value, "from", "to")`: units from school: `mm cm dm m km`, `mg g dkg kg q t`, `ml cl dl l hl cm3 dm3 m3`, `mm2 cm2 dm2 m2 a ha km2`, `s min h day week`, and temperatures `C F K`.
  - `is_prime(n)`, `gcd(a, b)`, `lcm(a, b)` and `times_table(n)` for homework and for practising the times tables.

  It parses the expression itself and never uses Python's `eval`, so only arithmetic can run.
- **Weather** (`get_weather`): the current weather and the forecast for today, tomorrow and the day after, for the one town set in `.env`. It uses [Open-Meteo](https://open-meteo.com), which is free for non-commercial use and needs no API key. Only the town's coordinates are sent. Answers are cached for 15 minutes. If the service is down or slow (over 4 s), Bublina says she can't find out right now.
- **Encyclopedia** (`lookup_encyclopedia`): for homework and facts. Claude searches for a topic in one to three words. The tool takes the best-matching article from [Czech Wikipedia](https://cs.wikipedia.org), or from [Simple English Wikipedia](https://simple.wikipedia.org) for English questions, and returns its title, short description and first paragraph (at most 1,500 characters). The card shows the article title and that paragraph, so a child can read more than Bublina says. Bublina explains it in her own words and says she looked it up.
  - **Safety:** the search words, article titles and every sentence pass through the blocklist *before* Claude sees them. An unsuitable article is skipped (the next search hit is tried), and unsuitable sentences are dropped. Pages that list several meanings of a word are skipped too.
  - **Privacy:** only Claude's short search words are sent, with the User-Agent from `.env`. No pictures are loaded.
  - It is free and needs no key. Answers are cached for a day. If Wikipedia is down or slow (over 5 s for the whole lookup), Bublina says she can't find out right now.
- **Drawing** (`draw_picture`): Claude draws a picture (a 100×100 canvas, 15–30 flat shapes in layers: thick outlines, features, thin-line patterns, soft highlights and a bit of setting, like a picture-book illustration) when the child asks, or for an "I draw, you guess" game. The picture is written as SVG in the tool's input, in the same Claude call, so no extra API call is made. It costs about 600–1,200 output tokens, about a tenth of a cent, and makes the turn only a little slower (the parent log shows the timings of each turn). Tap a picture to see it bigger.
  - **Security:** Claude's SVG is never shown as it is. `clean_svg` parses it and builds a new SVG from allowed shapes (`circle ellipse rect line polyline polygon path g`) and attributes (numbers, colours, simple `transform`) only. Scripts, links, styles, text, images and `<!DOCTYPE>` are removed or rejected. The page shows the result as an `<img>`, where an SVG cannot run anything anyway. The limits are 8,000 characters and 80 shapes.
  - While the drawing tool is offered, the reply budget grows by 2,400 tokens so a picture fits. The spoken text is then capped in code instead. A picture that is cut off anyway is not shown, and Bublina says it didn't work out.
  - **Samples:** `python scripts/draw_samples.py --compare main` asks for the same 12 subjects ("Nakresli mi slona.") through the real pipeline, with `main` and with this checkout, and writes a before/after sheet to `logs/drawing-samples/<time>/index.html` with shapes, characters, output tokens and seconds per picture (and `sheet.png` when Python Playwright is installed). Name subjects to draw only those; `--repeat 3` draws each several times; `--persona painter` draws as that persona (given twice, each persona gets a column). It uses `ANTHROPIC_API_KEY` from `.env`.
  - **Changing a picture** (`edit_picture`): the server keeps the picture on the screen for each conversation and gives every shape a short id (`s1`, `s2`, …, inside groups too). For the next 6 turns after Bublina last drew or changed it, Claude sees it again with those ids, at the end of the system prompt (after the cached part). When the child says "make it blue" or "give it a hat", Claude sends only the change: shapes to `remove`, attributes to `change` (`{"id": "s3", "fill": "royalblue"}`), and new shapes to `add` (on top, or `behind` a shape). The rest of the picture stays exactly as it was, and a change costs far fewer output tokens than a new drawing. The page shows the changed picture as a new card; the card and the log show what changed (`removed`, `changed`, `added`), not the SVG.
    - New shapes and values go through the same cleaning as a drawing, and the picture keeps the same limits. A change that fails (an unknown id, a value that isn't allowed, too many shapes) changes nothing, and Claude gets the reason. A picture the child never saw (the reply was blocked, or Claude failed) is undone, so it can't be changed later. **↺ New conversation**, another persona or a server restart forgets the picture.
    - A persona offers `edit_picture` with `draw_picture`, so both belong in its `tools` list. The code is in `app/drawing.py`.
  - Pictures are logged, and the parent page shows them.
- **Music** (`play_music`): Bublina plays a tune on a piano when the child asks for music, a song or a "guess the song" game. The tune plays in the browser right after the spoken reply; the tool card shows the notes (Czech names c¹ d¹ … h¹ c², as children learn them on the recorder) and they light up as they play. The card's button plays the tune again or stops it.
  - **Known songs** come from a songbook, `app/songs.json`: 14 public-domain tunes such as *Bratře Kubo*, *Rolničky*, *Tichá noc*, *Óda na radost* and *Happy Birthday*. Claude only picks a song's id, so the melody is always right. For any other existing song Bublina says she doesn't know it. To add a song, add an entry with notes in the format below; the tests check that every song can be played.
  - **New tunes:** Claude writes notes as text in the tool's input, in the same call: one note per word, e.g. `C4/4 E4 G4/2 R/4 A4/8.` (letter with octave, `#`/`b`, `R` for a rest, `/1 /2 /4 /8 /16` for the length, a dot for half as long again; a note without a length keeps the previous one). `app/music.py` checks the tune: at most 64 notes and 40 seconds, tempo 50–200. A tune is moved by whole octaves to fit C4–B5. A tune costs about 50–200 output tokens. While the music tool is offered (without drawing), the reply budget grows by 400 tokens.
  - **Sound:** the Splendid Grand Piano samples (16 Ogg files, 1.4 MB, public domain) played by [smplr](https://github.com/danigb/smplr) (MIT). Both are served from `static/` (taken from the Piano project), so nothing is loaded from other sites. The samples load when the first tune arrives. Where Ogg doesn't play (older Safari on iPhone and iPad) or the samples fail to load, a simple built-in synth plays instead.
- **Sounds** (`play_sound`): Bublina plays sound effects when the child asks how an animal or a thing sounds, plays "guess the sound", or now and then in a story. Claude picks 1–4 sounds from a fixed catalogue, `app/sounds.json`: 51 sounds of farm and wild animals, weather, vehicles, things at home (doorbell, clock, phone…) and fun sounds (applause, fanfare, boing, sneeze…). They play one after another right after the spoken reply. The tool card shows each sound's emoji and name, lit while it plays; in a guessing game it shows ❓ until the child taps it. The input is a few ids, so the tool costs almost nothing and needs no bigger reply budget.
  - **How they sound:** every sound has a recipe in `static/js/sounds.js` that makes it in the browser from oscillators, filters and noise. Nothing is downloaded, but the animals sound cartoon-like. A recording in `static/sounds/<id>.mp3` (or `.ogg`, `.wav`) is played instead when it exists.
  - **Recordings:** `python scripts/make_sounds.py` makes the missing ones with ElevenLabs sound effects from each sound's description, using `ELEVENLABS_API_KEY` (it spends ElevenLabs credits; `--dry-run` lists what it would make; `python scripts/make_sounds.py cow` makes one again). Or add your own recordings (your own, CC0 or public domain) and note their source in `static/sounds/README.md`.
  - **Adding a sound:** add an entry to `app/sounds.json` and a recipe in `static/js/sounds.js`; a test checks that every sound has one.
- **Games in a window:** some tools open a game the child plays on the screen, without Claude. Claude only starts it (one turn); after Bublina's reply a window opens. Each move goes to `POST /api/game/move` and is handled by the server, which costs nothing and doesn't count toward the daily limit. When the child closes the window (*Hotovo* after the game, or *Konec hry* to stop early), `POST /api/game/end` sends Claude one note with the result and Bublina comments on it (`input_mode` `game` in the log). A whole game is two turns. One game runs at a time per conversation; **↺ New conversation** or a server restart forgets it. Whatever Claude passes to start a game (a secret word, a hint) goes through the blocklist first. Secrets stay on the server until the game is over, so the page and the tool card can't give them away; *Under the hood* still shows them, in Claude's real request.
  - **Word game** (`word_game`): hangman (*šibenice*), but nobody hangs: 8 bubbles float under the board, and every wrong letter pops one. Claude picks the word (3–12 letters, one word) and a hint such as *zvíře*; the child taps letters or types them. Accents don't matter: *C* also uncovers *Č*, so the keyboard has just A–Z. After a lost game the missing letters show in orange. `WORD_GAME=false` turns it off.
  - **Memory game** (`memory_game`): pexeso on a 5×5 grid: 12 pairs of bubble cards and Bublina in the middle square. Each card is a bubble with a colour and a face (happy, laughing, surprised, winking, silly, sleepy, in love, cool); a pair matches in both. The child turns two cards; a pair stays up, two different cards turn back after a moment. Claude only picks the level: *easy* gives every pair its own colour, *normal* uses six colours on two pairs each, so the faces matter. The layout stays on the server. `MEMORY_GAME=false` turns it off.
  - **Pong** (`pong`): the child against Bublina. The child's paddle is at the bottom (finger, mouse or arrow keys), Bublina's at the top, and the ball is a bubble. When the ball gets past Bublina the child scores; when it gets past the child, one of their 3 bubbles pops. 5 points win, 3 popped bubbles lose. The ball moves too fast for a request per frame, so the page plays the rallies and sends the totals after each point; the server keeps the score and decides when it's over. Claude only picks the level: *easy* has a slow ball and a slow Bublina, *normal* is faster. `PONG=false` turns it off.
  - **Sounds:** the games make short, quiet sound effects, synthesized in the browser (`static/js/game_sfx.js`, no files): a chime for a found letter and a pop for a wrong one, a click for each turned card and a chime for a pair, a blip for each pong hit and a sound for each point, and a little tune when a game is won or lost.
  - **Game menu:** the 🎮 *Hry* button in the header lists the enabled games (word game, pexeso, harder pexeso, pong, faster pong). A game picked there starts at once through `POST /api/game/start`, **without Claude**: the word game takes a random word and hint from `prompts/words.json` (edit freely; Czech and English, one word of 3–12 letters each), pexeso and pong take the level from the menu. When the window closes, Bublina says a fixed line from `prompts/lines.json` (`game_won`, `game_lost` or `game_stopped`) instead of asking Claude, so a menu game costs nothing (the spoken lines are cached like the other fixed lines) and never counts toward the daily limit. It's still logged with `input_mode` `game`. Games Claude starts from the conversation work as before.
  - **Adding a game:**
    1. `app/games/<kind>.py`: a subclass of `Game` (`app/games/base.py` explains each method). `tool()` is the description and input Claude sees, `start()` builds the game from Claude's input, `move()` handles one move from the page, `state()` is what the page draws (no secrets while playing), and `result()` tells Claude how it went. Set `status` to `won`, `lost` or `done` when it's over.
    2. Add the class to `GAMES` in `app/games/__init__.py`, and a setting to turn it off if you like (`enabled()`).
    3. `static/js/games/<kind>.js`: `subtitle()` is a short line for the window and the tool card, `mount()` and `update()` draw the window and send moves, `key()` handles a real keyboard (`static/js/game.js` explains each). Import it in `game.js`, and add its title to `tool` and its texts in `i18n.js`. To offer it in the game menu too, give the class a `from_menu()` (start without Claude) and add an entry to `GAME_MENU` in `main.js`.
    4. A test checks that every game has its tool and its page part.

Claude may use tools at most twice per turn. Each use adds a second Claude call, about 0.5–1 s, so questions that need no tool aren't slowed down. Tool inputs and results pass through the blocklist like the reply does. They are logged, and the parent page shows them under each reply. The code is in `app/tools.py`.

## Keeping costs down

- **Prompt caching:** the tool definitions and the system prompt are the same on every request, so they are sent with a cache marker. Claude then reads them from its cache at a tenth of the price (the cache lasts five minutes after the last use). The date line changes every minute, so it comes after the marker. In a turn that uses tools, the follow-up request also reuses everything before it. The parent page shows how much was read from the cache.
- **Spoken replies are cached:** every reply's audio is kept in `cache/tts/`, keyed by voice, model, language and text. A joke, riddle or fixed answer said again, or a read-aloud replay, costs no ElevenLabs characters. The newest 500 files are kept.

## Changing the prompt and the blocklist

- **`prompts/common.md`** is the master prompt shared by every persona (who Bublina is, safety, tools, the face). **`prompts/personas/bublina/talk.md`** is how Bublina herself talks; the other personas have their own (see [Personas](#personas)). `{ASSISTANT_NAME}` is replaced from `.env`. Restart the server after editing.
- **`prompts/summary_prompt.md`** tells Claude how to write the memory notes about older turns (what to keep, at most about 8 lines). Restart the server after editing.
- **`prompts/blocklist.txt`** has one word or phrase per line, in Czech or English. Matching ignores upper/lower case and diacritics and only matches whole words. End a word with `*` to match any ending, which handles Czech word forms (`zabi*` matches *zabít, zabiju, zabije*). Keep wildcards specific: `bomb*` would also block *bombóny*.
  - If the **child's** text matches, Claude is skipped and Bublina gently changes the subject.
  - If **Claude's** reply matches, it is replaced with a safe fallback line.
- **`prompts/lines.json`** holds the fixed lines (oops, goodbye, redirect, fallback, "I didn't hear you") in Czech and English. Their audio is cached in `cache/`, so the oops message can still play when ElevenLabs is down. Delete `cache/` after changing a line or the voice.

## Logs and privacy

Each turn is appended to `logs/YYYY-MM-DD.jsonl` with: timestamp, `input_mode`, `reply_mode`, language, `persona` (and `level`), child text, reply, `filtered` (`false`, `input`, `output`, `refusal`, `limit` or `error`), whether it counted toward the limit, timings in ms, any `tools` Claude used (name, input, result), any `corrections` (the English teacher's cards), Claude's token `usage`, and `tts_chars` (characters sent to ElevenLabs; missing when the audio came from the cache). A read-aloud request is logged too, with `input_mode` `read_aloud`; it never counts toward the limit. When older exchanges are folded into memory notes, the new notes are logged too, with `input_mode` `memory`, the notes as the reply, and their token `usage`; they never count toward the limit. The full API calls of every turn (the exact requests to Claude and ElevenLabs, with the system prompt, the tool descriptions, the whole conversation and the responses, keys hidden and audio left out, the same data *Under the hood* shows) go to a separate file, `logs/api/YYYY-MM-DD.jsonl`, one JSON line per turn, kept for `API_TRACE_DAYS` days besides today. Conversation history and notes live only in server memory and are lost on restart. `logs/`, `cache/` and `.env` are git-ignored.

The console prints how long each step took:

```
[latency] stt=412ms  claude=690ms  tts=355ms
```

## Using it from a tablet or phone (HTTPS)

Browsers only allow the microphone on `https://` pages or on `localhost`. To use Bublina from another device on your Wi-Fi, create a trusted certificate with [mkcert](https://github.com/FiloSottile/mkcert):

```bash
mkcert -install
```

```bash
mkdir -p certs && mkcert -cert-file certs/cert.pem -key-file certs/key.pem localhost 127.0.0.1 192.168.1.50
```

Replace `192.168.1.50` with your laptop's IP address. Then start the server:

```bash
python run.py
```

`run.py` serves HTTPS on port 8443 whenever `certs/` contains `cert.pem` and `key.pem`. Without them it falls back to `http://localhost:8000`. Open `https://192.168.1.50:8443` on the tablet. For the tablet to trust the certificate, install mkcert's root CA on it (`mkcert -CAROOT` shows where it is), or accept the browser warning once.

## Tests

```bash
pytest
```

The tests fake every external API, so they run offline and cost nothing.

## Project layout

```
app/pipeline.py   transcribe(), think(), speak(): plain functions, no FastAPI (reusable on a Pi)
app/tools.py      the tools (calculator, weather, encyclopedia, drawing, music, sounds, games) and the date line
app/drawing.py    the drawing board: cleans Claude's SVG, keeps the picture on the screen and changes it
app/music.py      the music tool's note format and songbook (songs.json)
app/sounds.py     the sound tool's catalogue (sounds.json) and recordings
app/games/        games in a window: base.py (what every game has), word_game.py, memory_game.py, pong.py
app/personas.py   personas: loads prompts/personas/, the persona and level of a turn
app/sky.py        time of day and weather for the page's background (/api/sky)
app/assistant.py  one turn: limit → safety → Claude → safety → speech, history, memory notes, logging
app/safety.py     blocklist matching and the daily turn limiter
app/turnlog.py    JSON-lines log files
app/server.py     FastAPI routes, session cookie, /parent page
app/apitrace.py   records each turn's API requests and responses (keys hidden)
app/under_the_hood.py  the /parent/api page that shows them, with explanations
app/config.py     settings from .env
static/index.html the page's markup, including the face
static/css/       base.css (layout, chat, controls), face.css (the face and its emotions), sky.css (the sky)
static/js/        main.js (talk, audio, recording), chat.js, game.js (the game window; games/: each game), easel.js (the painter's easel), face.js, sky.js, music.js, sounds.js, i18n.js (texts): plain ES modules, no build step
static/piano/     piano samples; static/sounds/: sound effect recordings (optional)
scripts/          make_sounds.py: recordings for the sound tool with ElevenLabs; draw_samples.py: before/after sheet of drawings; setup-portable.bat: portable Python for Windows
prompts/          common.md (shared prompt), personas/ (one folder per persona), memory-notes prompt, blocklist, fixed lines, words
```

## Moving to a server

- **Hosting:** it needs a host that runs Python, such as a small VPS, Render, Fly.io or Railway. **GitHub Pages won't work** because it only serves static files and can't keep API keys secret.
- **One process:** history, sessions and the daily counter live in memory, so run a single worker (`uvicorn app.server:app --host 0.0.0.0 --port 8000`, no `--workers N`). For several workers you'd move these into Redis or SQLite.
- **HTTPS is required** for the microphone. Put Caddy or nginx in front (Caddy gets certificates automatically), or use the HTTPS your host provides.
- **Secrets:** set the `.env` values as the host's environment variables or secrets. Never commit `.env`.
- **Persistent disk:** `logs/` (the log and the daily limit) and `cache/` need a disk that survives redeploys.
- **Time zone:** keep `TIMEZONE=Europe/Prague` so the daily limit resets at local midnight, not UTC.
- **Access:** anyone with the URL can use your API credit. Before making it public, add a login or put it behind a VPN such as Tailscale. The daily limit caps the cost in the meantime.
- **Raspberry Pi:** `app/pipeline.py` and `app/assistant.py` have no web dependencies. A Pi script can record from a USB mic, call `Assistant.handle_voice(...)` and play the returned mp3.
