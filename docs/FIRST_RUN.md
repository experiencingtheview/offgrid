# First run: fresh install to first chat

OffGrid aims for a fresh install to a first successful chat in about ten
minutes. A slow internet connection can take longer. The starter model
(Qwen2.5-Coder 0.5B) is about 0.4 GB.

## The simple path

1. Start OffGrid with the launcher for your computer:
   - macOS: double-click `OffGrid.command`
   - Windows: double-click `OffGrid.bat`
   - Linux: run `./OffGrid.sh`
2. The setup page opens. Click to download the starter model. It fits the
   chosen starter path and needs about 0.4 GB of disk.
3. Wait for the download. The chat page (Studio) opens when the local model is
   ready.
4. Send one message. That is your first success.

No account, API key, or internet connection is needed after the model
download. OffGrid does not start any download until you click.

## Plain-language check

```console
offgrid first-run
```

This command does three things and changes nothing:

1. **Check this computer.** It reads CPU, RAM, graphics, and free storage, and
   names your kit tier: Broke Boy (phone or Pi), Starter, Mid, or
   High / small server room.
2. **Pick a model that fits.** It chooses the starter model that fits. If
   another model fits, it says so. It never recommends a model that does not
   fit the measured memory and free disk.
3. **Check your status.** It says **You are protected.** or **You are not
   protected yet.**, with the next step.

Every technical word has a plain definition in the output. `offgrid setup`
also prints the same status lines.

Add `--json` for a machine-readable report. Add `--power-budget-wh` and
`--load-w` only if you want the simple power arithmetic described in
[FIT_CHECK.md](FIT_CHECK.md).

## What "protected" means

**You are protected** means two things are true:

- A local model server answered on this computer.
- No remote model endpoint is configured.

OffGrid also has no account, no sign-in, no API key requirement, and no
telemetry. That is why local use keeps your chats on this machine.

"Protected" does **not** mean the computer is safe from malware, theft, or
another person using it. OffGrid is a local tool, not an antivirus or a lock.

If no local model answers, the status is **You are not protected yet.** The
next step is to start the local model with the launcher or an existing local
server (Ollama, llama.cpp, LM Studio), then run `offgrid first-run` again.
