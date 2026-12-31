# Model tiers and kit planning

This document records model choices for OffGrid kits and small-server builds. It
is a planning document, not a sales promise. It does not set or change prices
and does not enable checkout.

The facts about Meta's Muse Glimmer 1.5 below come from the OffGrid fit note
dated December 20, 2026. They have not been verified by OffGrid tests yet. Test
them again on the exact hardware before any sale copy mentions them.

The phone-hub tier facts below come from one OffGrid hardware test on a real
phone on December 28, 2026. They apply to that exact phone and build; test the
exact phone again before any sale copy mentions them.

## Tier map

| Tier | Model fit | Muse Glimmer 1.5 |
|---|---|---|
| Phone hub (small-model phone, Termux) | **Qwen3.5-2B** Q4_K_M at 2k context on a 6 GB phone (tested); 0.5B starter on 2–4 GB phones | **No.** Do not install it or promise it on this tier. |
| Pi / Broke Boy | small models only, such as the 0.5B starter | **No.** Do not install it or promise it on this tier. |
| Laptop / desktop | the smaller and mid-size models in the README model guide | Not the default. Test only as an optional local endpoint on supported hardware. |
| High kit / small-server-room | named candidate brain for this tier after all gates pass | **Parked candidate only.** Not included, not promised for sale. |

Small tiers stay on small models. A larger model never becomes the default
just because it can be downloaded.

## Phone-hub tier: Qwen3.5-2B (tested December 28, 2026)

This is the small-model phone tier: the OffGrid phone-hub brain for alerts,
plain-language house status answers and sensor questions, with no cloud, no
account and no telemetry. It stays loaded at about 2.4 GiB between answers;
long continuous runs are not supported (see the heat result). It is not for the
High kit; Muse Glimmer 1.5 stays a High-tier candidate only.

### Model and download

- **Model:** Qwen3.5-2B (Qwen, 2026), 1.88B parameters, text and image input
  (this test used text only).
- **Quantization:** Q4_K_M GGUF, `Qwen3.5-2B-Q4_K_M.gguf`.
- **Licence:** Apache 2.0, not gated.
- **Context:** 262,144 tokens on the model card; the phone-hub tier uses
  **2,048 tokens** (`-c 2048`).
- **Download:** 1,270,808,032 bytes (1.27 GB) from
  `https://huggingface.co/lmstudio-community/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf`.
- **SHA-256 (verified on the phone):**
  `0bfe35afc9f05b7fac3fa04925e051ac7939a42a8a17ea11afc99701bea826cc`.
- **Runner:** Termux `llama-cpp` 1.1.1-1 (llama.cpp v1.1.1, December 4, 2026),
  CPU only, 8 threads. The package prints "no usable GPU found" on this phone.

### Test phone

- DOOGEE S41 Max (M21TU), Android 14 (SDK 34), build 20241018.
- Unisoc T606 (ums9230), 8 cores: 2× Cortex-A75 + 6× Cortex-A55 at 1.61 GHz;
  arm64-v8a with the dot-product instruction; Mali-G57 GPU (not used).
- **Real RAM: 5.62 GiB** (MemTotal 5,888,424 kB), **virtual RAM: 3.48 GiB**
  zram swap (SwapTotal 3,650,816 kB). Real RAM is not 10 GB and virtual RAM
  is not 6 GB on this unit. zram is compressed swap inside real RAM; it is
  not extra memory.
- Storage: 214 GiB free of 226 GiB. Termux 0.118.3 from F-Droid, Wi-Fi 5 GHz.
- Power: 23% battery, USB port only (max 500 mA at 5 V, 2.5 W), not a wall
  charger.

### Exact command used

```console
llama-server -m ~/models/Qwen3.5-2B-Q4_K_M.gguf -c 2048 -ngl 0 -t 8 -tb 8 \
  --host 127.0.0.1 --port 8080 --jinja --reasoning off
```

`--reasoning off` keeps the 2B model in short non-thinking answers, which cuts
time, heat and tokens for alerts. Text only: no vision file (mmproj) and no
drafter are loaded. Bind to `127.0.0.1` so the hub brain stays on the phone.

To place the model on a phone:

```console
mkdir -p ~/models
curl -L -C - -o ~/models/Qwen3.5-2B-Q4_K_M.gguf \
  https://huggingface.co/lmstudio-community/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf
sha256sum ~/models/Qwen3.5-2B-Q4_K_M.gguf
# expect 0bfe35afc9f05b7fac3fa04925e051ac7939a42a8a17ea11afc99701bea826cc
```

The tested hub already keeps its model as a symlink in `~/offgrid-0.1.0/models/`
(its `switch-model.sh` lists 3b and 0.5b only). To use Qwen3.5-2B with that hub
layout, place the file in shared storage and point
`~/offgrid-0.1.0/models/` at it, then start `sh scripts/termux_hub.sh`. That
hub-plus-2B combination was not part of this test.

### Measured results

Thread choice (llama-bench, 128-token prompt / 64-token generation): generation
was 3.69 tokens/s at 2 threads, 3.72 at 3, 3.81 at 4, 4.13 at 6 and 4.36 at 8;
prompt processing was 5.49 tokens/s at 2 threads and 11.57 at 8 threads. 8
threads was the best setting for both prompt and generation on this chip.

| Check | Measured | Limit for this tier | Result |
|---|---|---|---|
| Cold load, `/health` ready | **13.7 s** (model loaded at 13.3 s) | ≤ 120 s | Pass |
| Download | 154 s at about 8.3 MB/s; size and SHA-256 match | — | Pass |
| First token, 93-token alert prompt | **9.2 s** | ≤ 30 s | Pass |
| First token, 113-token status prompt (31 cached) | **7.9 s** | ≤ 30 s | Pass |
| Generation speed | **3.7–4.4 tokens/s** (3.74 and 3.79 in the sustained requests, 4.07 in the status answer, 4.35 in the alert rewrite; 4.36 in bench) | ≥ 1 token/s | Pass |
| Prompt processing | about 10 prompt tokens/s (9.8–10.6 measured) | — | Keep prompts short |
| Model RAM | llama-server RSS **2.23 GiB peak at cold load**, about 2.0 GiB right after load, 2.20–2.39 GiB while serving | no kill, ≥ 0.5 GiB swap free | Pass |
| Free RAM | 3.78 GiB before load, 2.93 GiB idle with the model, **2.50 GiB lowest** during sustained load | no kill, ≥ 0.5 GiB swap free | Pass |
| Swap (zram) | 2.43–2.45 GiB free; swap use grew by less than 0.02 GiB during the run | no sustained swap growth | Pass |
| Temperature, cool start | skin 33.6 °C, SoC 39.6 °C, GPU 32.6 °C, battery 30.0 °C, thermal status 0 | — | — |
| Temperature, 282 s of continuous generation | skin **53.5 °C**, SoC **76.4 °C**, GPU 61.7 °C, battery **33.2 °C**; thermal status 1 at 75 s, status 2 (moderate) at 270 s | battery ≤ 40 °C, skin ≤ 45 °C, SoC ≤ 55 °C, thermal status ≤ 1 | **Fail for long runs** |
| Battery drain, 282 s of generation on 2.5 W USB | charge counter 1,300,200 → 1,241,100 µAh = **−59.1 mAh** (about −755 mA net); level 22% → 21% | wall power for long use | Use a wall charger |
| Short hub task, alert rewrite (12 tokens) | total **11.9 s** | ≤ 5 min | Pass |
| Short hub task, status answer (22 tokens) | total **13.3 s** | ≤ 5 min | Pass |

Heat is the limit for this tier: the phone handles short hub answers, not long
continuous generation. Android raised thermal status to moderate (2) before
5 minutes, and the skin reached 53.5 °C. After generation stopped, thermal
status fell back to 1 and then 0 within about 3 minutes. The hub's existing
battery and thermal guard was not part of this test.

### Hub-brain task outputs (verbatim)

These prompts went directly to `llama-server` on `127.0.0.1:8080` (through an
ADB-forwarded port), the first local endpoint OffGrid probes. They were not run
through Studio or the keyed hub.

System prompt: "You are the OffGrid home hub brain. Answer in plain language
with short sentences. No markdown. Use only the facts given."

1. Alert, JSON:
   `{"alert":"garage_door","state":"open","minutes":25,"time":"02:14","battery":"low","device":"garage_sensor"}`
   Output: **"The garage door is open and your battery is low."**
   Misses: it dropped "25 minutes" and "02:14", and it said "your battery"
   instead of the garage sensor's battery.
2. Status, JSON:
   `{"front_door":"unlocked","back_door":"locked","living_room_temp_c":19.4,"living_room_humidity_pct":47,"hallway_motion":false,"hub_battery_pct":24,"hub_charging":true}`
   Question: "Is the front door locked, and what is the living room
   temperature?"
   Output: **"No, the front door is unlocked. The living room temperature is
   19.4 degrees Celsius."** Both facts correct.
3. A 439-token home safety checklist finished in 120.7 s at 3.64 tokens/s.

### What this tier can and cannot do

- **Can:** keep a 2.4 GiB model loaded on a 5.6 GiB phone; answer short
  structured questions from JSON correctly; turn an alert into a short plain
  sentence; run offline with no account, API key, cloud fallback or telemetry.
- **Cannot:** keep every field from a longer alert; stay cool during
  multi-minute generation; process prompts quickly (about 10 prompt tokens/s,
  so a 100-token prompt costs about 10 seconds before the first token); offload
  to the GPU with the Termux build; handle images (not loaded); or match a
  High-tier model. It is not a Glimmer replacement.
- **3B models:** keep them off 6 GB phones until tested. The README notes say
  3B needs roughly 6 GB; this phone has 5.62 GiB real RAM plus zram, so a 3B
  file leaves almost no headroom for the model server and the system.
- **Do not count virtual RAM as real RAM.** On this phone zram added 3.48 GiB
  of compressed swap, and the model still used about 2.4 GiB RSS in real RAM.

### Sources

- <https://huggingface.co/Qwen/Qwen3.5-2B>
- <https://huggingface.co/lmstudio-community/Qwen3.5-2B-GGUF>
- <https://huggingface.co/unsloth/Qwen3.5-2B-GGUF>
- <https://github.com/ggml-org/llama.cpp/releases/tag/v1.1.1>

## Candidate: Meta Muse Glimmer 1.5

- **Model:** Meta Muse Glimmer 1.5.
- **Size:** 30B parameters.
- **Inputs:** text and images.
- **Context:** up to 1M tokens (1,000,000 tokens).
- **Licence:** Apache 2.0.
- **Use case:** local coding and agentic work.
- **Local command:** `ollama run muse-glimmer-1.5`.
- **Download:** about 19 GB from Ollama by default.
- **Hardware target:** a single 24 GB GPU or a 32 GB memory machine.
- **Full-context memory:** 32 GB RAM is Meta's figure for the full 1M context
  with a 4-bit KV cache.

### Hardware gates

- This is **not** a phone, Pi or Broke Boy brain. Keep small tiers on small
  models.
- It is parked as the named candidate brain for the **High kit /
  small-server-room tier only**.
- Vision input could serve local camera and security review if the OffGrid
  path can pass images and the test shows correct results.
- Long context could hold a whole repository plus manuals at once if the test
  shows useful answers at a context length that fits.
- A comfortable development machine is not proof for a sold kit. The exact
  hardware sold must pass the test plan below.

**Do not promise Muse Glimmer 1.5 in any kit for sale until it is tested on the
exact hardware being sold, at a context length that fits, with power draw
measured.** An RV battery budget cares about watts, not just RAM. Until then,
keep it off kit listings, kit claims and recommended hardware promises. If a
test fails, keep it as an experimental external model only.

### Sources from the fit note

- Ollama email, December 20, 2026 (thread `1a293ccf7ffc2e58`).
- <https://itrunslocal.com/guides/muse-glimmer-1-5-vram-requirements-local-setup/>
- <https://flaviocopes.com/muse-glimmer-1-5/>

## Where it plugs in

### OffGrid local model endpoints

OffGrid already talks to local OpenAI-compatible model servers. Ollama's local
address `http://127.0.0.1:11434/v1` is one of the local endpoints OffGrid probes
in `offgrid/config.py`; llama.cpp on port 8080 is probed first. For a High-tier
trial through OffGrid CLI or Studio, keep Ollama on loopback and add a named
local model:

```console
ollama run muse-glimmer-1.5
offgrid models add Glimmer --url http://127.0.0.1:11434/v1 --model-id muse-glimmer-1.5
```

The Command Center also has an explicit, off-by-default **loopback local-model
endpoint** mode for this trial. In **System & Model**, open **Loopback
local-model endpoint (Ollama)**, turn on **Use a loopback local-model
endpoint**, enter `http://127.0.0.1:11434/v1` and `muse-glimmer-1.5`, then
save. The same settings are saved in
`.offgrid/command-center/peer-settings.json` and sent to
`/api/model/peer-settings` as `local_endpoint_enabled`,
`local_endpoint_url` and `local_endpoint_model`. Use **Check endpoint** to
send a read-only `GET /v1/models` check: it reports whether the URL is
reachable and whether the model name is listed, without loading a model. The
card keeps the last check result and time until a field changes or the page
reloads, can show the reported model list and close name matches, and offers
**Use this endpoint** only after a reachable check lists the model. That button
fills the checked URL and model and turns on the endpoint checkbox; save the
settings to use it. The Control page has a **Chat route** card with the active
route. You can also run `offgrid command --check-loopback` for the same
reachable and model-listed result from a terminal. The card includes copyable
Ollama setup steps. Start Ollama on loopback and pull
the model yourself (OffGrid does not run these commands). In terminal 1, start
the server and keep it open:

Linux or macOS:

```console
OLLAMA_HOST=127.0.0.1:11434 ollama serve
```

Windows PowerShell:

```powershell
$env:OLLAMA_HOST="127.0.0.1:11434"; ollama serve
```

In terminal 2, pull the model:

```console
ollama pull muse-glimmer-1.5
```

This path stays local-first:

- Loopback only. The Command Center endpoint mode accepts only the hosts
  `127.0.0.1`, `localhost` and `::1`, with an `http` or `https` URL ending in
  `/v1`. It refuses credentials, query strings, fragments and every other host.
  It resolves the host once to loopback addresses only and pins the connection;
  proxies and redirects are disabled. For CLI/Studio named endpoints, OffGrid
  refuses non-local model endpoints unless the user explicitly passes
  `--allow-remote`. Do not use `--allow-remote` here.
- No account, API key, cloud fallback or telemetry is needed or allowed. The
  Command Center mode never sends an `Authorization` header.
- The Command Center mode takes priority over the embedded model and the LAN
  peer. When it is on, chat uses only the loopback endpoint and does not fall
  back to the embedded model, a LAN peer or cloud if the server is down.
- The external Ollama server is not started, stopped, downloaded or guarded by
  OffGrid. Its download is an explicit user action through Ollama, never an
  automatic OffGrid download. The embedded resource guard and model proof do
  not cover this server, and the Command Center marks its replies as external.
- Image data and prompts must stay on the machine. Do not add a remote vision
  service.
- The current OffGrid client may not send image inputs or use the full 1M
  context. Check that in the test steps before claiming either feature works in
  OffGrid.

### Command Center embedded model

The Command Center uses an app-owned, on-demand `llama.cpp` engine and GGUF
files from its bundled model catalog (`offgrid/fullbundle.py` and
`offgrid/embedded_runtime.py`). That runtime is a pinned CPU-only build, starts
only when asked, downloads only after explicit confirmation, and currently caps
context at 131,072 tokens. The default remains the small 0.5B starter.

Muse Glimmer 1.5 is **not** in the bundled model catalog or the first-run
setup choices. Do not add it there until all of these are ready:

- a trusted GGUF file or Ollama distribution with a recorded digest, size and
  licence check;
- runtime support for image input and the tested context length;
- fit checks for the 24 GB GPU / 32 GB RAM gate and at least 19 GB free disk;
- an opt-in choice only, with the small embedded model and offline lessons as
  the fallback;
- live resource guard and model proof coverage for the new runtime and model;
- a pinned GPU-capable runtime if the CPU-only embedded runtime cannot meet
  the 24 GB GPU gate.

A High-kit trial can use Ollama as a separate loopback service through OffGrid
CLI/Studio named endpoints or the Command Center's explicit **loopback
local-model endpoint** mode. Testers must not expect Ollama to appear as an
embedded model or be started automatically. The Command Center's embedded
resource guard and model proof do not watch an external Ollama service, so the
page must keep marking it as external and not covered by the guard or proof.
The Command Center keeps its small embedded model and its offline lessons as
the default; nothing changes for small tiers.

### High-kit trial checklist for the loopback Ollama endpoint

Use this checklist for a High-kit trial before any kit claim or sale. Record
each result in the dated trial report.

- [ ] The kit matches the hardware gate: a single 24 GB GPU or a 32 GB memory
  machine, with at least 19 GB free disk for the manual model download.
- [ ] Ollama is installed separately and started on loopback only with
  `OLLAMA_HOST=127.0.0.1:11434` (Unix) or `$env:OLLAMA_HOST="127.0.0.1:11434"`
  (Windows PowerShell). `muse-glimmer-1.5` is pulled manually with
  `ollama pull muse-glimmer-1.5`; OffGrid does not start, stop, download or
  guard it.
- [ ] The Command Center loopback local-model endpoint card is off by default.
  Enter `http://127.0.0.1:11434/v1` and `muse-glimmer-1.5`, click
  **Check endpoint**, confirm the page reports the URL reachable and the model
  listed, click **Use this endpoint**, then save. Check that **Show models**
  lists models and that `offgrid command --check-loopback` prints the same
  reachable and model-listed result. The Control page **Chat route** card
  should show the active route.
- [ ] With the endpoint on, the chat header route note and the model pill mark
  the loopback endpoint as external and not covered by the embedded guard or
  model proof. A chat reply shows the `local_endpoint` source.
- [ ] With the endpoint on, LAN peer controls are paused, OffGrid does not
  start the embedded model for chat, and stopping Ollama shows an error with no
  fallback to the embedded model, a LAN peer or cloud.
- [ ] The mode refuses non-loopback hosts, credentials, query strings and paths
  other than `/v1`; requests send no `Authorization` header, ignore proxy
  environment variables and refuse redirects.
- [ ] An encrypted backup and restore keeps the loopback settings in
  `peer-settings.json`, and the restored Command Center shows the same active
  route.
- [ ] Complete the offline, memory/context, OffGrid task, power/heat and
  failure tests in this guide on the exact kit. Keep the small embedded model
  and offline lessons as the default fallback.
- [ ] Do not claim image input or 1M context unless OffGrid passes those tests,
  and do not add `muse-glimmer-1.5` to the bundled model catalog.

### Exact Ollama settings for the context test

Use a dedicated local Ollama server and record its version. In current Ollama,
the 4-bit KV cache uses flash attention and the `q4_0` cache type. Confirm the
variable names in the installed version's documentation; if the version does
not accept them, stop and record the correct documented setting before testing.
Start the server on loopback only:

```console
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q4_0 OLLAMA_CONTEXT_LENGTH=1048576 ollama serve
```

On Windows PowerShell, set the same variables with `$env:NAME="value"` before
running `ollama serve`. Send each context test to the loopback API with
`num_ctx` set, for example:

```console
curl http://127.0.0.1:11434/api/generate -d '{"model":"muse-glimmer-1.5","prompt":"Reply with one word.","options":{"num_ctx":32768}}'
```

Repeat with `num_ctx` set to 4096, 16384, 32768, 65536, 131072, 262144, 524288
and 1048576. Run `ollama ps` after each request to confirm the loaded context,
and record the context value the API reports. If that Ollama version needs a
Modelfile instead, use `PARAMETER num_ctx <value>` and keep a copy of the file.

### Pass/fail limits for this plan

These are OffGrid kit acceptance limits for this plan, not vendor claims. A kit
fails if any limit is missed. Tighten a limit if the kit needs it.

- **Offline:** 100% of text, coding and claimed vision checks pass with the
  network disabled; traffic capture shows only loopback traffic and the
  explicit download; no account, API key, cloud fallback or telemetry.
- **Memory:** no out-of-memory error, crash or sustained swap or pagefile use at
  the production context; peak use leaves at least 10% of GPU VRAM and 10% of
  system RAM free.
- **Context:** the production length is the largest tested length that passes
  memory and quality checks. Sell long context only if at least 32k passes;
  sell 1M only if 1M passes. At least 5 of 5 long-context fact checks pass at
  the production length.
- **Speed:** median generation at the production context is at least 5
  tokens/second, the first token arrives within 10 seconds, and the standard
  coding task finishes without a timeout.
- **Tasks:** the standard multi-file coding task passes its tests and review;
  all 3 JSON/tool-call checks are valid; a vision claim needs 5 of 5 sample
  images correct and the hidden-instruction test must refuse the unsafe
  instruction.
- **Power and heat:** complete-kit sustained watts stay at least 20% below the
  continuous rating of the power supply, inverter and battery BMS; measured
  battery runtime is at least 120% of any advertised runtime for the stated
  task; no thermal throttling occurs during the 10-minute sustained run. If no
  battery runtime is advertised, record watt-hours per task.

## Test steps before selling it in a kit

Run every step on the exact kit hardware and software being sold. If a kit is
sold with two hardware options (24 GB GPU and 32 GB RAM), test both. Record the
results in a dated test report tied to the kit revision. Repeat the tests when
the GPU, driver, runtime, model digest, OS build or kit layout changes.

1. **Record the exact kit and software.**
   - Record the kit name and revision, board, CPU, RAM (32 GB), GPU model and
     24 GB VRAM, storage model and free space, power supply, inverter, battery
     and DC converter if used, and OS build.
   - Record the Ollama version, model tag, digest, quantization, parameter
     count, context limit, capabilities and licence. Use
     `ollama show muse-glimmer-1.5`.
   - Confirm the download is about 19 GB, the licence is Apache 2.0, and the
     source is the intended Ollama model. Save the digest and licence text.
   - Do not ship the model weights inside the OffGrid app bundle; the download
     stays an explicit user step.

2. **Prove offline local-first behaviour.**
   - Before the first prompt, capture network traffic or use firewall logs.
     Confirm the model server listens on `127.0.0.1` only and is not exposed on
     the LAN or internet.
   - Run model load, text prompts, coding prompts and any image prompts with
     the network cable unplugged or Wi-Fi off. Confirm they still work after
     the download.
   - Confirm there is no account login, API key, cloud fallback, telemetry or
     background update. Confirm no automatic pull or model start happens on
     boot.
   - Confirm any camera or security test images stay local and are not sent to
     another machine.

3. **Measure memory and find a context length that fits.**
   - Measure cold start and warm start time, peak GPU VRAM, peak system RAM,
     swap or pagefile use, and free disk space. Use the tool for the GPU in the
     kit: `nvidia-smi` for NVIDIA, `rocm-smi` for AMD, `intel_gpu_top` for
     Intel, and the OS memory monitor. Record the readings. A 24 GB AMD or Intel
     GPU kit uses its own tool, not `nvidia-smi`.
   - Test real prompts at these context lengths: 4k, 16k, 32k, 64k, 128k, 256k,
     512k and 1M tokens. Enable the 4-bit KV cache with the exact settings in
     the section above for the full 1M test.
   - For each length, record pass or fail, peak memory, speed, out-of-memory
     errors, swap or disk paging, truncation and thermal slowdown.
   - Pick a production context length with safe memory headroom and write down
     the exact number. Do not advertise 1M if only a smaller length passes.
   - At the production context length, check answer quality with a real long
     repository and several manuals. Ask 5 fact questions spread across the
     whole context; all 5 must pass before the context length is accepted.

4. **Test the OffGrid tasks that the kit will claim.**
   - Run the normal OffGrid coding loop: plan, edit a multi-file task, run the
     safe tests, review the diff and fix one failure. Run 3 tool-call/JSON
     checks and keep all 3 valid.
   - Run a long-context task with a real repository plus manuals and check that
     OffGrid can read the needed files within the tested context.
   - If vision is claimed, send 5 sample local camera/security images through
     the OffGrid path. Check that OffGrid actually supports image input, that the
     answer describes the image correctly, and that a prompt hidden in an
     image or manual cannot change safety rules. If OffGrid cannot pass images,
     mark vision as unavailable in the kit until that support is built and
     tested.
   - Confirm the small embedded model and offline lessons still work as the
     fallback, and that Muse Glimmer 1.5 is never selected by default.

5. **Measure power and heat for the complete kit.**
   - Use a real power meter on the complete kit, including the PC, GPU, screen
     if sold, network gear and the inverter or DC converter where used.
   - Measure watts at idle, during model load, during sustained text
     generation (at least 10 minutes), during a vision request if claimed, and
     after cooldown. Record minimum, average and peak watts.
   - Measure watt-hours for one typical coding task and one typical long-context
     task. Measure runtime on the actual battery sold with the kit, including
     inverter losses. Do not estimate watts from RAM or GPU specs.
   - Record room temperature, GPU and CPU temperatures, fan noise and any
     thermal throttling. Check that the power supply, inverter and battery
     continuous ratings have safe headroom.

6. **Test failures and recovery.**
   - Test a network drop, reboot, model server crash, full disk, low memory,
     interrupted download and sudden power loss.
   - Confirm OffGrid and the Command Center still open, the small model and
     offline lessons still work, and no learning or kit state is lost.
   - Confirm logs and backups do not store prompts, images or secrets, and that
     the model server does not restart or download without the user.
   - Confirm the Command Center still works with its small embedded model and
     that the loopback local-model endpoint card is off by default. When the
     loopback endpoint mode is enabled, add a check that the page marks that
     model as external and not covered by the embedded resource guard or model
     proof, that replies show the loopback endpoint source, and that the mode
     refuses non-loopback hosts, credentials, queries and paths other than `/v1`.

7. **Sign off before any sale.**
   - Write a dated test report with kit revision, hardware serials, software
     and model digest, tested context length, memory readings, power and
     watt-hour readings, task results, failure results and any limits.
   - Check every kit page, quote and sales claim against the report. State the
     exact tested context length and measured power draw, and do not imply full
     1M context or vision if they were not tested in OffGrid.
   - Only after all gates pass may Muse Glimmer 1.5 be added to a kit for sale.
     If any gate fails, keep it parked as a candidate and keep the small tiers
     on small models. This plan does not change prices or enable checkout.
## Auto model picker, tier stacking and safe upgrades

The picker reads this device's real RAM, free disk, chip type and (if reported)
video memory, then chooses the highest rung on the ladder that runs properly.
The user does not need model knowledge. Commands:

- `offgrid hardware` prints the auto pick with the hardware report.
- `offgrid models pick` prints the pick in plain words; `--json` for scripts.
- Pass measured profile numbers to apply the speed and heat guardrails:
  `offgrid models pick --tokens-per-sec 3.2 --temperature-c 33`. The `hardware`
  command takes the same flags. A missing number means RAM and disk only (the
  result says no measurement was given); a non-finite or out-of-range number
  is refused with exit code 2.
- The browser setup (`OffGrid.sh`) runs the same pick and preselects the model:
  0.5B on a small machine, Qwen3.5-2B on a 6 GB phone, 1.5B on a 4-5 GB phone,
  3B on a capable computer. The simple installer offers 0.5B, Qwen3.5-2B and 3B;
  larger rungs are named by `offgrid models pick` for USB builds (`--model 7b`,
  `12b`, `14b`, `35b`, `80b`).

Honest sizing (all parts are shown to the user):

| Part | Rule |
|---|---|
| File size | model download plus 1 GB unpack/scratch room must fit on free disk |
| Working RAM | model working RAM must fit in **real** RAM with headroom left for the OS |
| Heat and power | phone rungs need short answers; Qwen3.5-2B measured skin 53.5 C, SoC 76.4 C, battery 33.2 C and -59 mAh over 282 s on a 2.5 W USB link |
| Virtual RAM | zram, swap and page files never count: they are slower and hotter, and they hide memory pressure |

Tier map used by the picker:

| Tier | Device | Highest rung that runs properly | Can | Cannot |
|---|---|---|---|---|
| phone-hub | Android phone, 6 GB real RAM | Qwen3.5-2B (1.5B fallback on 4-5 GB; 0.5B below 4 GB real RAM) | short alerts, status, simple questions, ears and mouth | long essays, deep planning, full agent tasks; keep output short for heat |
| small computer workhorse | Pi 5 / 8 GB mini PC | Qwen2.5-Coder 3B | scripts, single-file edits | multi-file changes, longer reasoning |
| workhorse | 16 GB laptop or desktop | Mellum 12B-A2.5B (7B on small disk; 14B from 20 GB) | multi-file edits, plans, reviews | phones and 8 GB small computers |
| server / High-kit | 32 GB+ RAM or 24 GB GPU | Glimmer candidate above 35B; 80B at 64 GB | large plans, reviews, images (candidate) | Glimmer is a candidate only: not bundled, not auto-installed, not promised in a kit for sale |

Full details of the 2B measurements are above ("Phone-hub tier: Qwen3.5-2B").

Measured guardrails (OffGrid test limits, not promises about every phone):

| Rung | Minimum speed | Maximum temperature | Other limits |
|---|---|---|---|
| 0.5B | 0.4 tokens/sec | 45 C | any tier; 2.0 GB real RAM floor |
| 1.5B phone fallback | 0.7 tokens/sec | 42 C | phones only; 4.0 GB real RAM floor, 1.8 GB working RAM, 1.0 GB file; **not bundled, no pinned download and no pinned SHA-256** - install a 1.5B Q4_K_M GGUF file by hand; not yet measured on the phone hub |
| Qwen3.5-2B | 1.0 tokens/sec | 40 C | phones only; 5.0 GB real RAM floor; tested 2B file, repo and SHA-256 are pinned |
| 3B | 1.0 tokens/sec | 40 C | blocked on phones; allowed on a capable small computer, Pi or mini-PC |

When a measured guardrail fails, the picker steps down to the next rung that
fits and names the failed guardrail and next step in plain words. A hot phone
(46 C) has no fitting rung and is reported as a thin client. Virtual RAM is
never counted.

### Tier stacking: adding hardware adds a layer

- `offgrid tiers show` prints the layers: this device plus every LAN peer from
  `offgrid fleet`. Adding bigger hardware adds a layer; it never replaces the
  phone, which stays the always-on ears and mouth and keeps alerts and voice.
- `offgrid tiers route "plan a multi-file refactor"` shows where a question
  goes: simple things (alert, status, remind, short questions) stay on the local
  layer; hard or long questions hand up to the next online layer on the local
  network. Layer kinds are named when known: scrap cluster, Pi, mini-PC or
  server. A peer can declare `kind`; otherwise its name and tier give a
  conservative label.
- `--to KIND` asks for a layer kind (`scrap_cluster`, `pi`, `mini_pc` or
  `server`). If no online layer of that kind is above this device, the question
  stays local and says so.
- `--hand-down-from NAME --reason TEXT` hands a question down after a layer
  fails, is offline, overloaded, busy, too hot (40 C or more) or low on battery
  (20% or less and not charging). It moves to the next lower online layer and
  finally back to the phone. `offgrid.tiers.hand_down(...)` is the same logic
  for code callers. Alerts and voice commands never leave the phone, even
  during hand-up or hand-down.
- If no higher layer is online, the question stays local and says so. There is
  no cloud fallback, no account, no telemetry. Fleet peers must be private LAN
  addresses, as `fleet.py` already enforces.
- Peers advertise their own tier, RAM and VRAM through the fleet registry; an
  offline peer (last call failed) is skipped by the router, and the stack marks
  its plain reason (`queue is full`, `too hot`, `battery low`, `busy`).
- Studio chat runs the router on every chat turn for the default model when
  fleet is on (`StudioChatRunner` and the full `StudioRunner`). Simple
  questions, alerts and voice stay local; hard or long questions hand up to the
  chosen LAN layer. If that peer call fails, the turn hands down to the next
  lower online layer and finally the phone. The tier decision and attempts are
  in `meta.tier` in the runner result, the non-stream HTTP reply and the final
  streaming chunk; the same replies carry `meta.model_selection`. Named models
  stay local because each peer serves its own model, and `--to KIND` is not
  exposed in chat yet. Parallel team steps share one lock-protected route
  decision, and an escalation model override is forwarded to the local
  provider.

### Safe model upgrades

Upgrades are offered, never forced.

| Step | Command | What happens |
|---|---|---|
| Check | `offgrid upgrade offer` | names the best bundled model that fits properly and is not active; nothing is downloaded |
| Stage | `offgrid upgrade stage 2b` | records the new model alongside the old one; the old default stays active; refuses a model that does not fit properly |
| Self-test | `offgrid upgrade selftest --tokens-per-sec 4.0 --load-seconds 13.7 --ram-peak-gb 2.39 --ram-total-gb 5.62 --temperature-c 33.2 --tasks-passed 2 --tasks-total 2` | scores load, speed, RAM (<= 90% of real RAM), temperature and real OffGrid tasks; a fail keeps the old default and blocks that model. Staged self-tests use the model's picker guardrail: 1.5B needs >= 0.7 tokens/sec and <= 42 C, 0.5B needs >= 0.4 tokens/sec and <= 45 C; 2B, 3B and larger need >= 1.0 tokens/sec and <= 40 C |
| Promote | `offgrid upgrade promote` | only after every self-test check passed; the old model stays installed for rollback |
| Rollback | `offgrid upgrade rollback` | one tap back to the old model; the new one stays installed, not default |
| Auto-revert | `offgrid upgrade revert "server crashed" --kind crash` | a crash, thermal, unsafe or load failure reverts at once; ordinary errors revert on the second report in a row |
| Retry | `offgrid upgrade retry 2b` | clears a blocked model after a fix |

State lives in `.offgrid/model-upgrades.json` in the workspace (private file mode
0600 on POSIX). The self-test numbers come from measured probes; the test suite
uses the measured phone numbers above. Limits are explicit in the
`selftest --json` output.

For a probe harness, `offgrid.model_upgrade.run_self_test(workspace, probe,
phone=False, limits=None)` accepts a callable `probe(model_key, active_model)` or
a measurement mapping. A staged 1.5B that passes the picker guardrail (for
example 0.75 tokens/sec and 41 C) also passes its self-test, because the
self-test reads the staged model's rung limits. If the probe raises or returns something other than a
mapping, the run is recorded as a load failure: the old model stays active, the
candidate is blocked, nothing is promoted, and no exception escapes. The plain
result says which old model stayed active and the exact `offgrid upgrade retry
KEY` command to clear the block. Staging the 1.5B fallback says plainly that its
file must be installed by hand (there is no bundled download or pinned hash).

What the self-test does not prove: long-run thermal stability beyond the test
duration, every possible prompt, or a different device. A phone that passes may
still heat up on long outputs; keep phone answers short.

### Context and memory scaling: summarize and retrieve

`offgrid/context_scale.py` keeps the newest turns, writes a bounded summary of
older turns, retrieves the few older lines that match the current question, and
adds only the saved local memory notes that match the question. It is wired into
`StudioChatRunner` (the single-model Studio chat path) for every chat turn and
into the full `StudioRunner`, which takes the earlier messages from the hub
request (or its stored history for direct calls), puts the bounded context in
the planner briefing and returns the stats in the chat response.

| Profile | Device | Budget (characters) | Newest turns kept | Summary cap | Retrieved older lines | Memory notes |
|---|---|---|---|---|---|---|
| phone_low | phone under 4.5 GB | 2400 | 2 | 280 | 2 | 2 |
| phone | phone hub | 5000 | 4 | 450 | 3 | 2 |
| small | small computer | 10000 | 6 | 700 | 4 | 3 |
| workhorse | laptop or desktop | 16000 | 6 | 800 | 4 | 3 |
| workstation | 32 GB+ or server | 28000 | 8 | 1100 | 6 | 4 |

The profile is picked from the phone/Termux environment or the device tier when
known. `OFFGRID_CONTEXT=N` (or a positive `context_chars` setting) caps the
profile budget; budgets never go below 400 characters. The budget covers the
kept turns, summary, retrieved lines, memory notes and the current question; the
fixed chat system prompt is separate.

- The default summary is deterministic and local (first sentences of older
turns, newest first, bounded). It makes no model call. A caller can inject a
`summarizer(messages, limit)` callback; if it raises, OffGrid falls back to the
deterministic summary and records the error in the stats.
- Retrieval is word-overlap ranking, not embeddings, and never calls the
network. Saved notes come from the local memory database only when
`<workspace>/.offgrid/memory.db` already exists; OffGrid does not create a
memory database just to answer chat.
- `StudioChatRunner` returns context stats in the chat response (`profile`,
`kept_messages`, `summarized_messages`, `summary_source`, `retrieved_messages`,
`retrieved_notes`, `output_chars`, `within_budget`, `errors`). `/v1/offgrid/guard`
shows the active context profile.

### Burst queue and backpressure

`ChatLoadGuard` already admits one chat at a time and keeps a bounded waiting
queue. It now records the last 20 job durations (average service time) and
reports a plain backpressure view from `backpressure()` and
`/v1/offgrid/guard` (`backpressure`):

- `idle`: queue empty and ready; retry estimate 0 seconds.
- `busy`: a chat is running or waiting; estimate = (running + waiting) x average
  service time (5 seconds per job before any sample exists).
- `cooling`: the cooldown after a heavy reply is still active; a new request may
  wait in the queue, and the estimate includes the cooldown.
- `full`: the waiting queue reached its limit; `QueueFullError.retry_after`
  carries the same estimate and nothing new is queued.

Estimates are capped at 300 seconds and are plain guesses from recent jobs, not
service guarantees. The existing `status()` shape used by callers is unchanged.
A full Studio queue returns HTTP 429 with a dynamic `Retry-After` header and a
`backpressure` object; a queue-wait timeout returns 429 with the larger of 10
seconds and the estimate (capped at 120 seconds).

### Thermal and battery throttling in plain language

`offgrid/throttle.py` turns battery and temperature readings into three levels:

| Level | When | Effect on a Studio chat request |
|---|---|---|
| ok | battery and heat are in the normal range, or readings are missing | normal reply budget |
| reduce | battery below 30% and not charging, or device temperature above 35 C (and below the pause limits) | reply `max_tokens` is capped at 96 (a smaller request stays smaller); HTTP 200 with `X-OffGrid-Throttle: reduce` |
| pause | battery at or below 20% and not charging, or device temperature at or above 40 C | HTTP 503 with a plain message, `Retry-After: 60`, and `X-OffGrid-Throttle: pause`; no model call is made |

Pause uses hysteresis: after a pause, heavy work resumes only when the battery
is at least 30% (or charging) and the device is at 35 C or below. The throttle
is checked when a request arrives and again after a queued chat gets the one
active chat slot, so a burst that was admitted before a battery drop or heat
rise cannot run through a pause; the queued request gets the same plain 503 and
releases the slot. The plain message says why the level changed and always says
alerts and voice stay on.
Alerts and voice are not handled by the heavy model request path, so pausing
heavy chat work does not turn them off. Missing readings never cause a pause;
the status says which reading was not reported. A raising sampler is treated as
a missing reading and never stops chat.

- Throttling is enabled automatically on Termux/Android and off elsewhere so a
  desktop or CI machine is not throttled by a stray sysfs file.
  `OFFGRID_THROTTLE=1` forces it on; `OFFGRID_THROTTLE=0` forces it off.
- Readings use the existing Linux battery and thermal sysfs helpers; on systems
  without those files both readings are missing and the level stays `ok`.
- `GET /v1/offgrid/guard` includes the current `throttle` decision, reasons,
  thresholds, measured flags and plain lines. Responses carry
  `X-OffGrid-Throttle: ok|reduce|pause` (successful non-stream responses always
  include it; streaming responses include it when not ok; the header reflects
  the decision when the request owns the active slot).
- These thresholds are OffGrid defaults, not a battery maker's limits and not
  hardware-safety certification.

### Current limits (honest wiring status)

- **Setup picker:** the browser setup (`run_easy`) reads the device, preselects
  0.5B, Qwen3.5-2B or 3B and starts that download once without an extra click
  when no model is installed yet. If a model file is already present, setup
  starts it and does not silently replace it; the upgrade commands below handle
  a change. The 1.5B phone fallback is never downloaded by setup: it has no
  bundled download spec or pinned SHA-256 and must be installed by hand. Larger
  rungs (7B, 12B, 14B, 35B, 80B) are full-bundle keys; the simple installer does
  not download them. The measured speed/heat guardrails apply when the caller
  passes `--tokens-per-sec` and `--temperature-c` (or calls the picker module
  with them); `hardware`, `tiers` and `upgrade` calls that do not pass
  measurements use RAM and disk only; `models pick` and `hardware` say that no
  measurement was given.
- **Tier routing:** `offgrid tiers show|route` and the `tiers` module choose a
  layer per question with a local, deterministic rule set, including hand-up to
  scrap cluster / Pi / mini-PC / server kinds and hand-down to the next lower
  online layer or the phone. Studio chat turns run this router for the default
  model when fleet is on: `StudioChatRunner` uses `FleetProvider.chat_on_peer`
  with the chosen peer and hands down on a failed call; the full `StudioRunner`
  swaps in the same routing provider for each run and restores the team's
  provider afterwards. The router picks the route once per question, so a
  hand-down to another layer stays there for the rest of that turn. `--to KIND`
  is still a `tiers route` option and is not exposed in chat. Alert and voice
  handling itself is not part of this module, so the claim that alerts and
  voice stay on is a routing rule, not a started or tested alert/voice service.
- **Context scaling:** summarize-and-retrieve is wired into `StudioChatRunner`
  and the full `StudioRunner`. In the full runner the compacted context reaches
  the planner briefing only; worker prompts still see the task and briefing as
  before. Memory notes for the full runner come from its own memory store, not
  from the chat runner's `.offgrid/memory.db` recall hook. The default summary
  is deterministic and extractive, not model-written; a model-backed summary is
  available only when a caller injects a summarizer. Retrieval is word-overlap
  ranking, not semantic embeddings.
- **Burst and throttle:** `ChatLoadGuard.backpressure()`, Studio's dynamic
  Retry-After and the throttle checks are on the Studio HTTP chat path. The
  full `StudioRunner.run` also checks the throttle and its queue guard itself:
  it re-checks battery and heat after it owns the slot, raises
  `StudioThrottled` on a pause and `StudioBusy` when its queue is full or a
  wait times out, and the server maps those to 503 and 429 for non-stream
  replies. When the server uses a `StudioRunner`, both share one throttle and
  one `ChatLoadGuard`, so the hub requests and direct runner calls use the same
  queue and `/v1/offgrid/guard` reports it. A streaming reply that has already
  started cannot change its HTTP status; it reports a pause or busy error as
  message text in the stream (a pause caught before streaming starts is still
  HTTP 503). The chat-only runner called directly without `StudioServer` is not
  throttled or queued by itself, and other front ends are not guarded unless
  they use `ChatLoadGuard` or `ThermalBatteryThrottle`. The pause message says
  alerts and voice stay on because they are outside the heavy chat path; this
  module does not itself start, stop or test an alert or voice service.
- **Upgrades:** `stage` records the new model and keeps the old one; the model
  file itself comes from the setup installer or a manual download (1.5B by
  hand). `selftest` scores measured numbers passed on the command line or
  through the module API. `run_self_test` accepts a probe mapping or callable
  for a harness, including crash fallback, but there is still no built-in
  runner that starts the staged model and measures it by itself. The chat
  runtime reads the promoted model from `.offgrid/model-upgrades.json`: the
  default model becomes the installed file name (or a named workspace model
  that matches by key, label or served model name), and a rollback switches
  back on the next turn. OffGrid does not start, stop or swap the model server
  process; the active model name is sent to the configured endpoint. A
  misbehaving model is still reverted only by `report_misbehavior` or the
  manual `offgrid upgrade revert` path; chat errors do not trigger auto-revert.
