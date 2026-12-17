# Accessibility review

This is a written review of the interfaces in this build. It is not a
certification and it did not use a screen reader, a low-vision user or a
hardware keyboard-only test. It records what the code does, what looks likely
to work, and what still needs testing and repair.

## What is in place now

- **Plain terminal text.** Commands and the home screen print short, plain
  lines. Error messages use words as well as `xx` or `!!` marks, so meaning
  does not depend on colour alone.
- **No colour when asked.** `--no-color` and the `NO_COLOR` environment
  variable turn off coloured output. Pipes already switch colour off. The
  quickstart now names both options in its help section and `docs/QUICKSTART.md`
  shows them next to the other help commands.
- **Numbered home menu.** `offgrid home menu` uses numbers and names for
  common tasks. It asks plain questions such as "What kind of place is this?"
  and accepts a number or a name.
- **Guided first-run tour.** `offgrid home welcome` explains OffGrid in short
  lines, lists the place profiles by number and name, and accepts a number, a
  name or Enter for the default. Typing `0` (also `q`, `quit` or `exit`) stops
  at every step before anything is saved. It saves only the local place plan
  after a confirmation screen, prints what changed and how to undo it, and
  says plainly that it turns on no camera, drone, microphone or controller.
  If a plan already exists, the tour shows it and Enter keeps the current
  choices. The tour uses plain line prompts, not arrow-key menus.
- **Honest labels.** The dashboard separates ready items from planned items
  and says when a feature cannot be switched on.
- **Printable quickstart.** `offgrid home guide --html` writes one
  self-contained HTML page with semantic headings, ordered lists, high
  contrast, large text, print CSS, no JavaScript and no external assets.
  `docs/QUICKSTART.md` is the plain Markdown version.
- **Automated quickstart checks.** `offgrid/quickstart.py` has a local
  `accessibility_report()` check used by the test suite. It checks the HTML
  doctype, language, title, one `h1`, the `h2` sections, landmark elements,
  list semantics, self-contained rules (no scripts, frames, forms, links,
  imports, fonts or remote URLs), print CSS, a base text size of at least
  18px, and WCAG contrast for the colour pairs defined by the page's CSS
  variables (at least 4.5:1 for normal text). Tests also prove that reports
  fail on tampered copies with a script, an external link or low contrast.
  These checks stay on the HTML text and never fetch anything.
- **Speech output.** `--speak` reads the final reply through an offline voice
  already installed on the machine. It is output only.
- **Voice call software with simulated audio.** `offgrid voice call
  --enable-voice --backend simulated` supports a configurable wake word, a
  hands-free call flow, local `help`, and a private exchange log. It is opt-in
  and testable without a microphone; it has not been tested with real speech,
  accents, background noise or assistive audio hardware.
- **Website page.** `index.html` uses `lang="en"`, headings, labels on
  sections and `aria-hidden` on decorative marks. This is a marketing page,
  not the app interface.

## Known gaps

- **No screen-reader testing.** No interface has been tested with NVDA,
  JAWS, VoiceOver or Orca. Terminal output is not a native accessible app.
  The printable HTML is the best current candidate for a screen reader and
  for large-print printing, but it has not been tested with one.
- **No native graphical first-run wizard or arrow-key menus.** The guided
  tour is a terminal flow with line prompts. People who are new to computers
  still meet a terminal window. There is no mouse navigation, no arrow-key
  selection, no native window controls and no graphical wizard yet.
- **No real microphone validation for the voice call.** `--speak` reads
  replies aloud. `offgrid voice call` adds opt-in wake-word voice call software
  with a deterministic simulated audio backend (scripted text, no microphone)
  and a private local log, but real microphone capture and local speech-to-text
  need hardware validation and were not tested. Spoken command input with a
  real microphone is not validated in this build.
- **Phone or laptop pairing is not field-tested.** There is no native phone
  or laptop companion app. The pairing page is a self-contained browser page
  over local HTTP with plain headings, form labels and `aria-live` status
  lines, but it has not been tested on real phones, with a screen reader or
  with assistive technology, and it has no push notifications while closed.
  Any alerts or dictation from a daily phone are not yet proven accessible.
- **Colour in a terminal.** `--no-color` and `NO_COLOR` are opt-in. By
  default, colour is used on a terminal, and some themes may make some agent
  colours low contrast. Piped output has no colour. The automated contrast
  check covers the printable HTML, not terminal themes.
- **Command-line needed for full setup.** Library downloads, security
  reviews, hub joins, pairing server options and advanced evidence actions
  still need typed commands. The menu covers the common daily actions only,
  including pairing codes, the pairing server start and camera check/watch.
- **Fixed-width terminal layout.** Long paths and addresses can wrap at
  awkward places in narrow windows. There is no layout setting for large
  terminal fonts beyond changing the terminal itself.
- **English only.** The text is plain English. There are no translations.
- **No documented keyboard shortcuts for the terminal.** Input is standard
  line input; there is no shortcut list or configurable keymap. The guided
  tour accepts numbers, names, Enter and `0`, but that is not a keymap.
- **Automated accessibility checks are narrow.** The test suite checks the
  quickstart HTML structure, self-contained rules and CSS colour contrast.
  There is no automated screen-reader, focus-order, ARIA or terminal-theme
  audit for the menus, the tour or the website. Automated checks do not
  replace testing with real people and assistive technology.
- **Physical use is not hands-free.** Camera motion capture needs a terminal
  command, `ffmpeg` and a local camera; pairing needs a browser on another
  device; the voice call needs scripted simulated audio or a terminal. Real
  microphone voice input, drone, greenhouse and vehicle controls that would
  help hands-busy users are planned or need hardware validation and are not
  active.

## Recommendations, in order

1. Test `offgrid home welcome`, `offgrid home guide --html`, the main menus
   and the pairing page with a screen reader (NVDA or Orca on Linux, VoiceOver
   on macOS) and on a real phone, and record the results.
2. Add arrow-key navigation and a native graphical first-run wizard that
   reuse the tour's wording, keep a plain exit at every step, and keep the
   "what changed / how to undo" lines.
3. Test `--no-color` and default colours in common terminal themes, and fix
   any agent colours that are hard to read.
4. Add a short "what just happened / how to undo" line to the double-click
   launchers too, so a new user is not lost if a window closes. The guided
   tour and setup already print these lines.
5. Test the tour, menus and the simulated voice call flow with people who are
   new to computers and with a keyboard-only user; fix prompts that are
   confusing or too long. Real microphone voice calls also need testing with
   diverse speech, accents, background noise and assistive audio hardware.
6. Keep the honest rule: do not call an interface accessible because it has
   large fonts or `aria-label` alone. Mark it ready only after real users and
   assistive technology have tried it.
