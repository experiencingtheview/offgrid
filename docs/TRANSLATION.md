# Offline translation and Spanish localization

OffGrid can translate short English and Spanish text on the local device, keep
short field messages within a 200-byte text budget, show an emergency
phrasebook, and show Spanish in the main local pages. It uses no cloud service,
no account, no API key and no telemetry. It does not send audio, text or usage
data to OffGrid or to any other service.

**Status summary:** the human-written Spanish text and offline wiring are in
this round. Model translation, Spanish voice output and voice-to-voice
translation are **roadmap** items until a real proof passes on the target phone.
The API reports these items in the `roadmap` list and marks each language
`roadmap: true` when it is not verified on this device.

## What is in this round

### Spanish language selector

Studio (sign-in, loading, Translate and Voice panels), Phone Home, AR Field
and Command Center have an **English / Español** selector. Studio, Field and
Phone pages save the choice in the browser on that device; Command Center
keeps no browser storage and uses `?lang=es` or `?lang=en`, or the browser
language when no choice is in the URL. Each page also accepts `?lang=es` or
`?lang=en`. These pages use only local static text and no network request.
See [Localization coverage and gaps](#localization-coverage-and-gaps) for the
exact coverage and the English text that remains.

### Phone Field page in Spanish

Open the Phone Field page and use the **Language** selector (`English` or
`Español`). The page then shows Spanish for:

- all Field page labels, buttons, status lines, pairing messages, offline copy
  labels and notices, and install text;
- all four emergency cards: first aid, water, fire and power;
- the five base field checklists: before work, water, fire, first aid and power
  (the five later safety checklists stay in English);
- the emergency phrasebook categories and labels.

The Spanish text is human-written in `offgrid/i18n.py`. It is not a model
claim and does not need a language proof. English stays the default and the
fallback. The Field page URL accepts `?lang=es` (for example
`/phone/field/?lang=es`), and the choice is saved on that phone. Spanish
read-aloud uses the browser voice with `es-ES`, or the local phone voice
helper when it is started.

The Field page still serves text when read-aloud is not available. Always call
the local emergency number for your area first. The cards are general
guidance, not medical or professional advice. See
[PHONE_FIELD_CHECKLIST.md](PHONE_FIELD_CHECKLIST.md) for the manual phone
checks.

### Emergency phrasebook

`offgrid/phrasebook.py` has 33 human-written English and Spanish phrases in six
categories: emergency help, medical, water and food, shelter, navigation and
safety. Each phrase has an English line, a Spanish line and a rough
pronunciation guide for English speakers. Some medical or safety phrases add a
gender note.

```console
offgrid translate phrasebook
offgrid translate phrasebook --lang es --json
offgrid translate phrasebook hospital
```

The phrasebook works on the Phone Field page, in the Studio **Translate**
panel, and from the command line. It needs no model, no network and no account.
The pronunciation guide is a rough aid, not a substitute for a local speaker.

Run the built-in accuracy checks with:

```console
offgrid translate phrasebook --verify
offgrid translate phrasebook --verify --json
```

`offgrid.phrasebook.accuracy_report()` checks every one of the 33 phrases for
non-empty English, Spanish and pronunciation text, valid category, Spanish
accents and punctuation, no untranslated English echo, and a clean round-trip
through the phrasebook lookup. It reports 7 checks per phrase (231 checks).
This is a structural and reviewed-text check, not a test with a native speaker.

### Text and mesh text translation

The Studio **Translate** panel and `offgrid translate` translate with a local
model only. English to Spanish and Spanish to English are available.

```console
offgrid translate text --text "Where is the nearest hospital?" --to es
offgrid translate mesh --text "I need water." --to es
offgrid translate text --text "Necesito ayuda." --from es --to en
```

Translation uses the configured local model server, or the endpoint given with
`--endpoint`. The endpoint must be loopback or a private LAN address; OffGrid
refuses a public internet endpoint. The model receives a strict instruction to
return only the translation. Leading labels such as `Translation:` and code
fences are removed, and a reply that repeats a long input unchanged is
rejected.

**Mesh text** is a short-message mode, not a radio stack. OffGrid has no radio
transport for this feature. Mesh mode limits the input and translated output
to **200 UTF-8 bytes** so the text can fit a short radio text channel. Longer
input is refused before the model is called; a longer translation is refused
with a message to use shorter words.

### Studio Translate panel and phone hub

Studio has a **Translate** button next to **Voice**. The panel provides:

- source and target language selectors with a swap button;
- a mode selector for **Text** and **Mesh text (short)** with a live byte
  counter;
- a model name field (empty uses the default local model);
- a translate form with a result box and a **Speak translation** button;
- **Voice: record** for voice-to-voice translation through the phone hub,
  which relays to its loopback voice helper on `127.0.0.1:8100`
  (`/transcribe`, local translation, then `/tts`);
- a verification banner that shows whether the target language is verified on
  this device;
- the emergency phrasebook with **Use English** and **Speak Spanish** actions.

The panel labels, buttons, status text, phrasebook headings and error text
switch to Spanish with the language selector. The local-model reply, model
names and the verification details stay as returned by the local server. See
the gaps below.

The phone hub exposes these authenticated Studio endpoints:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/v1/offgrid/translate?lang=en` | Language verification status, phrasebook and mode list |
| `POST` | `/v1/offgrid/translate` | Translate `text` with `source`, `target`, `mode` (`text` or `mesh`) and optional `model` |
| `POST` | `/v1/offgrid/translate/proof` | Run the Spanish spot-check proof with a real model file in the workspace `models/` folder and optional `device_label` |
| `POST` | `/v1/offgrid/translate/transcribe` | Relay base64 WAV audio to the loopback voice helper `/transcribe` |
| `POST` | `/v1/offgrid/translate/speech` | Relay text and `lang` to the loopback voice helper `/tts` and return WAV audio |

All five endpoints need the normal Studio sign-in when an access key is set.
The server calls the same local model server that chat uses. It does not call a
cloud provider. The relay endpoints keep voice working from another device on
the LAN: the browser calls the hub, and the hub calls the helper on its own
loopback address. They refuse non-loopback destinations and oversized audio.

### Voice-to-voice translation

Voice translation is a chain of local steps:

1. The browser records a short message and posts it to the Studio hub on
   `/v1/offgrid/translate/transcribe`.
2. The hub relays the audio to its loopback phone voice helper
   (`127.0.0.1:8100/transcribe`) and gets the text back.
3. Studio translates the text with the local model.
4. The hub relays the translation to the local `/tts` helper through
   `/v1/offgrid/translate/speech`, or the browser speech voice is the fallback.

The speech-to-text model is supplied by the user on the phone. The helper
`/transcribe` call has no source-language switch, so the quality of a Spanish
recording depends on the installed speech model. The voice path has not been
verified on a phone in this round.

Voice accuracy and Spanish voice quality have **not** been verified on phone
hardware in this round. The speech-to-text model is supplied by the user on the
phone, and the browser voice may use its own network voice service. The
panel says this in plain text. Use the typed text path when voice is not
verified.

### Optional Spanish reply voice

The local reply voice catalog now includes an optional Spanish (Spain) Piper
voice:

- model id: `piper-es-es-davefx-medium-int8`
- archive: `vits-piper-es_ES-davefx-medium-int8.tar.bz2`
- archive size: 21,171,632 bytes (about 21 MB)
- SHA-256: `8bb8ac1cefb727caec9bd9c6c3185c673c8b42c53bd29bb25d5a7715dac37125`
- model file: `es_ES-davefx-medium.onnx`
- extra files: `tokens.txt`, `espeak-ng-data/` (no separate lexicon file)

Install it on the phone with:

```console
sh scripts/termux_voice_setup.sh --install --tts-model-es
sh scripts/termux_voice_setup.sh --check-tts-es
```

Spanish voice files go to `OFFGRID_TTS_MODEL_DIR_ES` (default
`~/.offgrid/voice/tts-es`), separate from the English voice. The loopback
helper accepts `{"text": "...", "lang": "es"}` on `POST /tts`. The downloaded
archive is checked against the SHA-256 pin before files are installed.

**Status:** the Spanish voice model files and wiring are tested with a fake
archive and mock audio on a desktop. The real Spanish voice has **not** been
heard or timed on a phone. Do not claim it as verified on a phone until it is
installed and checked there.

## Language verification rules

Every non-English language OffGrid offers must pass a saved proof on the
device before the UI marks it **verified**. English is the base language and is
not a model claim. Spanish is the only non-English language in this round.

Exact rules (`offgrid/translate.py`):

- **Model file:** the proof needs a real local model file from `--model-file`
  or the workspace `models/` folder. It records the file name, its real size
  and its SHA-256. A size typed by the caller is not accepted for a passing
  proof.
- **Model size:** the real model file size must be greater than 0 GB and no
  more than **2.5 GB**.
- **Speed:** the average time for the short spot-check phrases must be no more
  than **8.0 seconds**.
- **Accuracy:** all **8** spot-checks in the suite must pass (4 English to
  Spanish and 4 Spanish to English). Each check requires the key words for
  meaning in the output, with accents and punctuation ignored.
- **Device:** the proof is bound to this workspace's device id file
  (`.offgrid/command-center/translation-proofs/device.id`) and to the current
  platform. A proof copied from another workspace or platform does not verify
  this device. `device_label` is only a note; two Android phones with the same
  platform label have different device ids. Creating a new workspace gives it
  a new device id, so run the proof again there.
- **Suite version:** a proof with a different suite version is not accepted.

Run the proof on the target device after the model is installed:

```console
offgrid translate proof --model-file /path/to/model.gguf --device-label pixel-8
offgrid translate status
offgrid translate status --json
```

The proof card is saved at
`.offgrid/command-center/translation-proofs/es.json` with owner-only file
permissions where the platform supports them. A failed proof is also saved,
with `ok: false`, and the language stays **unverified**. The proof records
model name, model file name, model SHA-256, model size, device id, platform,
per-check outputs, missing keyword groups, per-check seconds, average and total
time. The proof card is a local JSON file owned by the user; it is a record,
not a tamper-proof certificate. It also does not prove that the model server
loaded the exact same file bytes that were hashed, so check the model name and
server log during a real proof.

A passing proof is a spot-check, not a guarantee for every sentence. The
Studio panel, the CLI and the docs must still say "draft" for translations
when no passing proof exists for the current device.

### Latency budget and statistics

A passing proof on a phone-tier model must finish each spot-check within the
**8.0 seconds** budget (average). The proof also records total time and
`elapsed_seconds` with `p50`, `p95`, `max`, `first`, `budget_seconds` and
`within_budget`. The CLI proof output and the proof message shown in the
panel include the p95 and max times, so a slow outlier is visible. The default
limits are a 2.5 GB model size and an 8.0 second average. A language with no
passing proof on this device is shown as **NOT verified on this device**; the
status payload adds `roadmap: true`, `roadmap_note`, `verified_scope: "none"`
and `verified_hardware: []`. A verified language has `roadmap: false`,
`verified_scope: "this_device"` and `verified_hardware: ["<platform>"]` with
the platform string from the proof. The page root `lang` attribute changes to
`es` when Spanish is active.

### Current status in this repository

- **English to Spanish and Spanish to English model translation:** code and
  proof gate exist. **No model proof has been run on phone hardware in this
  round.** Spanish therefore shows as **NOT verified on this device** until a
  real proof passes there. This is a **roadmap** item, not a promised feature.
- **Human-written Spanish UI, cards, checklists and phrasebook:** reviewed text
  in the repository. This is not a model claim and is not gated by a proof.
- **Spanish Piper reply voice:** pinned files and wiring only. Not verified or
  heard on a phone. **Roadmap** for phone use.
- **Voice-to-voice translation:** local wiring and helper support exist. Not
  verified on a phone. **Roadmap** for phone use.
- **Remaining Spanish UI text:** long Command Center help text, deep field-tool
  panels, live server messages and model replies can stay in English. **Roadmap**.

The `GET /v1/offgrid/translate?lang=es` payload lists the open roadmap keys:
`es-model-phone-proof`, `es-phone-voice`, `voice-to-voice-phone` and
`ui-spanish-remaining`. It also reports `latency_budget_seconds` as
`{"es": 8.0}`.

## Localization coverage and gaps

All of this text is human-written and works offline. A browser catalog applies
exact interface strings only; user text, model replies and documents are never
translated.

Covered in Spanish in this round:

- the complete Phone Field page interface;
- all 4 Field emergency cards and the 5 base Field checklists (the 4 later safety checklists stay in English);
- the emergency phrasebook (English and Spanish for every phrase);
- the Spanish read-aloud path in the Field page;
- sign-in, loading, Phone Home and AR Field static text and common status
  messages (`offgrid/web/offgrid-i18n.js`, `offgrid/web/phone/i18n.js`);
- Studio core shell, Translate panel and Voice panel static text
  (`offgrid/web/offgrid-i18n.js`);
- Command Center core navigation, top bar, dashboard, main panel labels and
  first-run setup labels (`offgrid/web/control/control-i18n.js`);
- the Learning Center Language lab panel labels. The lab uses the 33-phrase
  phrasebook for offline Spanish drills; lesson prompts and phrase pairs stay
  as learning text.

Not covered yet (still English):

- the 5 later Phone Field safety checklists (cistern disinfection, battery fire
  and swelling, road and trail stop lines, night power steps, drone repeater
  flight and Part 107 quick list);
- Command Center long help text, deep Field/Hub/Security/Library/Coding/System
  tool labels, dynamic goal tiles and live server messages;
- AR Field diagnostics dialogs and some dynamic component readouts;
- Studio chat replies, some settings text and live server messages;
- Learning Center lesson content, Library documents and AI/model output;
- setup, CLI help text, logs and diagnostic JSON.

Device, control and component data are never passed through the browser
translator. Only interface-only status areas use an observer; user text,
model replies, device names and documents are not changed.

`offgrid/i18n.py` reports this as `claim: "partial"`. OffGrid does not claim
full Spanish coverage of the whole app yet. The Phone Field page interface is
the complete offline Spanish surface in this round; its 5 base checklists are
in Spanish, while the 4 later safety checklists stay in English.

## Privacy and offline rules

- No translation module imports a cloud SDK or calls a public endpoint.
- Text translation only talks to the configured local model server or a
  loopback/private-LAN endpoint you give. `offgrid translate` refuses a public
  internet endpoint.
- The phone helper is loopback only (`127.0.0.1:8100`).
- The translate endpoints use the same sign-in and same-origin checks as the
  rest of Studio.
- Proof cards store the model name, size, platform label, spot-check text and
  outputs. The platform label is derived locally and is not sent anywhere.
- Error text in proof cards redacts values that look like tokens, passwords or
  secrets.
- No account, no telemetry and no upload are added.

## Manual checks on the real phone

Run these only on the device you want to verify:

1. Install the phone hub and local voice helper as in
   [TERMUX_HUB.md](TERMUX_HUB.md).
2. Install a local multilingual model. Record its real file size.
3. Run `offgrid translate proof --model-file <model.gguf> --device-label <name>`
   on the phone. Confirm size, average speed and all 8 spot-checks pass.
4. Open Studio **Translate** and confirm the Spanish banner says verified on
   this device. Translate 5 short phrases and check them with a Spanish
   speaker.
5. Test a mesh-mode message at 200 bytes and just over 200 bytes. Confirm the
   exact byte limit and the refusal message.
6. On the Phone Field page, switch to **Español** and check all 4 cards, the
   5 base checklists (the 4 later safety checklists stay in English), the
   phrasebook, read-aloud and the pairing/install messages.
7. Install the optional Spanish voice with
   `sh scripts/termux_voice_setup.sh --install --tts-model-es`, then check
   `/tts` and the **Speak translation** button. Record real speed and quality.
8. Test voice-to-voice translation with a Spanish speaker. Confirm each step
   shows when the local helper is off and falls back honestly.

Automated tests use fakes for the model and the voice helper. They can show
the gates and wiring work; they cannot prove real model speed, real voice
quality or real phone behavior. Linux automated tests cover the POSIX shell
paths, and Windows skips them. Offline tests block sockets (`socket.socket`)
for phrasebook, localization, proof-gate, status and mesh validation paths,
and scan the web assets for remote URLs. A fake loopback voice helper checks
the hub relay chain without a real model or audio device.

## Related files

- `offgrid/translate.py`: language cards, spot-checks, proof cards, byte limit
- `offgrid/phrasebook.py`: 33 human-written English/Spanish phrases and `accuracy_report()`
- `offgrid/i18n.py`: Field UI EN/ES, Spanish cards and checklists, coverage
- `offgrid/studio.py`: Translate panel endpoints and local model calls
- `offgrid/web/offgrid-i18n.js` and `.css`: shared Studio/loading/login catalog
- `offgrid/web/offgrid-translate.js` and `.css`: Studio Translate panel
- `offgrid/web/phone/i18n.js`: Phone Home and AR Field catalog
- `offgrid/web/control/control-i18n.js`: Command Center core catalog
- `offgrid/web/phone/field.html` and `field.js`: Field language selector
- `offgrid/local_tts.py`: Spanish Piper voice catalog entry
- `scripts/termux_voice_setup.sh` and `scripts/termux_voice.py`: Spanish voice setup and `/tts`
- `tests/test_translate.py`: phrasebook, localization, proof gate, endpoints, voice catalog
