# What changed

The **What changed** view shows recent OffGrid changes from the local
`CHANGELOG.md` file. It does not use the network, a model, or cloud service.
It is a plain view of the changelog that ships with this copy of OffGrid.

## Commands

```console
offgrid whats-new
offgrid whats-new --version 0.1.0
offgrid whats-new --limit 2
offgrid whats-new --version v0.1.0 --json
```

Without `--version`, the view includes `Unreleased` when it is present, then
the newest release sections, up to `--limit` sections. The default limit is 3
and the maximum is 10. A version can be written with or without a leading `v`;
`Unreleased` is matched without regard to case.

The command exits `0` when it can show the changelog and `1` when the file or
the requested version is missing or malformed. The Command Center has the same
view. It uses the plain `text` or `entries` fields so the changelog is shown as
text, not as active HTML.

## What it reads

The module is `offgrid/whats_new.py`. It looks for `CHANGELOG.md` in this
order:

1. the explicit app folder, bundle folder, or changelog file passed by the
   caller;
2. the source checkout, when OffGrid runs from one;
3. the folder that contains the importable `offgrid` package (a portable
   bundle root);
4. the installed `share/offgrid` asset folder (a wheel install);
5. the package folder and the folder beside the command script or `.pyz`.

A release or portable package must include `CHANGELOG.md` as an asset for this
view to work from that package. If the file is absent, the result is a clear
error, not a guessed summary.

## Python API

```python
from offgrid.whats_new import recent_changes

report = recent_changes()
if report["ok"]:
    print(report["text"])
else:
    print(report["error"])
```

`recent_changes(root=None, *, version=None, limit=3)` returns a JSON-ready
dictionary and never raises for a missing, linked, oversized, or malformed
changelog.

| Field | Meaning |
| --- | --- |
| `ok` | `true` only when a section was read |
| `schema` | `offgrid.whats-new/1` |
| `version` | matched version, or the first shown version when none was requested |
| `requested_version` | canonical requested version, or `""` |
| `title` | short page title, such as `What changed in OffGrid` |
| `app_version` | the running OffGrid version |
| `source` | local path to the changelog |
| `versions` | shown versions, in file order |
| `available_version_count`, `included_versions`, `omitted_versions` | section counts |
| `sections` | one object per version: `version`, `title`, `heading`, `date`, `groups`, `entries`, `entry_count`, `available_entry_count`, `truncated`, `markdown` |
| `entries` | flat list of `version`, `group`, `text`, and `markdown` entries |
| `counts` | number of shown entries for each heading, such as `Added` |
| `markdown` | bounded Markdown for the shown sections |
| `text` | bounded plain text for the shown sections |
| `truncated`, `truncated_reasons` | whether a limit was hit and why |
| `limits` | the active limits |
| `error` | short failure text, or `""` |

Within a section, `groups` is a list of `{"name": "Added", "entries": [...]}`
objects. Headings named `Added`, `Changed`, or `Fixed` keep that standard
spelling. Other headings, such as `Security`, keep their own name. Entries
without a heading are in `General`. Bullet lists, wrapped lines, and
paragraphs are read; version and heading lines inside code fences are ignored.

## Limits and safety

| Limit | Value |
| --- | --- |
| Changelog file size | 2,000,000 bytes |
| Version sections per view | 3 by default, 10 maximum |
| Entries per version | 200 |
| Total entries | 400 |
| Plain entry length | 2,400 characters |
| Entry Markdown length | 3,000 characters |
| Markdown output | 140,000 characters |
| Plain text output | 100,000 characters |

The parser removes terminal escape sequences, control characters, HTML
comments, and active HTML tags such as `script` and `iframe`. It removes
Markdown links and emphasis from plain text, keeps content in code ticks as
plain code, and bounds every shown entry and output. A changelog that is a
symbolic link, junction, or other link is refused rather than followed.

The `markdown` field is only cleaned of control and active HTML content. If a
caller renders it as Markdown, the renderer must still escape HTML and block
unsafe links. The Command Center should show `text` with `textContent`, or show
`entries`, to keep the view plain.

## Honest limits

- This view shows the local changelog text. It does not prove that a build
  contains every entry, that an `Unreleased` item is in a release, or that a
  download is current.
- It does not list changes outside `CHANGELOG.md`, such as model files or
  downloaded runtimes.
- It does not use an online release feed, check signatures, or update
  OffGrid.
- Long entries can be shortened. The full text is always in the local
  `CHANGELOG.md` file named by `source`.
- An empty or missing changelog is an error. OffGrid does not invent release
  notes.
