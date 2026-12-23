# Model tiers and kit planning

This document records model choices for OffGrid kits and small-server builds. It
is a planning document, not a sales promise. It does not set or change prices
and does not enable checkout.

The facts about Meta's Muse Glimmer 1.5 below come from the OffGrid fit note
dated December 20, 2026. They have not been verified by OffGrid tests yet. Test
them again on the exact hardware before any sale copy mentions them.

## Tier map

| Tier | Model fit | Muse Glimmer 1.5 |
|---|---|---|
| Phone / Pi / Broke Boy | small models only, such as the 0.5B and 3B starters | **No.** Do not install it or promise it on this tier. |
| Laptop / desktop | the smaller and mid-size models in the README model guide | Not the default. Test only as an optional local endpoint on supported hardware. |
| High kit / small-server-room | named candidate brain for this tier after all gates pass | **Parked candidate only.** Not included, not promised for sale. |

Small tiers stay on small models. A larger model never becomes the default
just because it can be downloaded.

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
