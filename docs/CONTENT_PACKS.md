# Field-pack content packs

`offgrid content-pack` builds signed, offline lesson and manual packs per topic
using the existing field-pack mechanism (`offgrid field-pack`). The manifest,
SHA-256 hashes, Ed25519 signature rules, verification, and installation are the
same as any field pack. No runtime, model, state, keys, or secrets are added.

```console
offgrid content-pack list
offgrid content-pack build survival dist/survival-content.zip --sign-key ~/pack-signing.key
offgrid content-pack build rv dist/rv-content.zip
offgrid content-pack verify dist/survival-content.zip --require-signature --trust-key KEY_ID=PUBLIC_HEX
```

## Topic packs

| Topic | Lessons |
|---|---|
| `survival` | Survival essentials (6 topics, including priorities, signaling, water, shelter, fire safety, first aid basics) |
| `rv` | RV and off-grid power (6 topics, including batteries, solar, electrical safety, water, food preservation, pantry planning) |
| `radio` | Radio and signaling (4 topics, including radio basics, signaling, map and compass, electrical safety) |

Lesson Markdown is generated read-only from the OffGrid Learning Center via
`offgrid teach handout`. If the workspace has matching files in
`offgrid-library/manuals/` (small regular files under 5 MB, no symlinks), they
are included too.

## Provenance

Every pack contains `library/content/<topic>/PROVENANCE.md`. It records:

- topic pack name, pack version, build time, and OffGrid version;
- content source: OffGrid Learning Center (read-only);
- the build mechanism (field-pack manifest + hashes + optional Ed25519);
- the lesson topic IDs and the manuals included;
- the generic safety note.

The build command also prints or returns the same provenance, including the
signing key id when signed.

## Signing

- **Unsigned** packs build by default and verify as intact but unsigned. They
  do not pass `--require-signature` and `offgrid data-safety pack` reports
  **NOT safe yet**.
- Pass `--sign-key PATH` to sign with an Ed25519 field-pack signing key. Create
  one with `offgrid field-pack keygen`.
- Verify with `--trust-key KEY_ID=PUBLIC_HEX` or the pinned release keys.

Content packs multiply the existing caveat: a signature proves origin and
integrity, not secrecy. Anyone who has the pack can read the lessons.
