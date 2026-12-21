# Guided backup, restore drill, and pack check

`offgrid data-safety` turns the existing encrypted backup, restore drill, and
signed field-pack check into a beginner-safe flow. It changes no formats and
does not delete your data.

```console
offgrid data-safety backup ~/Backups/offgrid.ogcb --passphrase-file ~/pass.txt
offgrid data-safety drill ~/Backups/offgrid.ogcb --passphrase-file ~/pass.txt
offgrid data-safety pack field-pack.zip --require-signature --trust-key KEY_ID=PUBLIC_HEX
```

Use a private one-line passphrase file (`chmod 600`) or `--passphrase-env NAME`.
A passphrase typed as an argument is not accepted, so it does not leak into
shell history. `--json` gives the same result for scripts.

## What it does

- **backup** creates an encrypted Command Center backup, then immediately runs
  a restore drill into a temporary folder. It never writes over an existing
  backup unless you add `--overwrite`.
- **drill** tests a backup file. It leaves your real workspace unchanged and
  deletes the temporary folder unless you add `--keep`.
- **pack** verifies a field pack with the existing verifier.

Every action ends with one plain verdict:

- **Your data is safe.** — the restore drill passed, or the pack files match
  the manifest and the signature is valid from a trusted key.
- **Your data is NOT safe yet.** — the step failed or the pack is unsigned,
  signed by an untrusted key, or damaged. The output gives one next step.

Notes:

- An unsigned pack with intact files still reports **NOT safe yet** because
  its origin is not proven. Ask for a signed pack or add its trusted key.
- Field packs are signed, not encrypted. Anyone who has the pack can read it.
- Keep a second copy of backups on a separate device, and keep the passphrase
  somewhere safe. A lost passphrase cannot be recovered.
