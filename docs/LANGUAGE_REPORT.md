# Language lab report

This report lists the honest per-language state of the offline Language lab.
The source of truth in code is `offgrid.language_packs.coverage_report()` and
`offgrid.language_course.LanguageCourse.overview()`.

## Summary

* Languages: 18 optional packs (Spanish, English, Mandarin Chinese, Hindi,
  French, Arabic, Bengali, Portuguese, Russian, German, Japanese, Italian,
  Korean, Turkish, Vietnamese, Indonesian, Urdu, Polish). No language is
  bundled into a fresh workspace.
* Tier reached: Tier 1 for every language. Tiers 2, 3 and 4 are accepted by
  the pack schema and reported honestly as not available because no verified
  content or runnable drills ship yet. A real Tier 1 beats a fake Tier 4.
* Voice playback, speech recognition and model translation: unverified on a
  real phone for every language, and never marked verified for any language.
* Setup step one is a language choice with plain names (no flags). The chosen
  language sets the setup/UI language, the default base language and which
  packs are offered. The choice is saved in
  `<workspace>/.offgrid/language-choice.json`.
* Removing a pack never deletes progress. Progress stays in
  `.offgrid/command-center/learning.json` under `language.courses[<code>]`;
  reinstalling the pack restores mastery, XP, review dates and the active
  lesson.

## Per-language table

| Code | Language | Tier 1 phrases | Tiers reached | Tier 2 words / sentences | Tier 3 grammar / conversation | Tier 4 dialogues / listening / free-form | Emergency / Travel / Daily / Casual scenarios | Unverified items | UI coverage vs English fallback |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| es | Spanish | 33 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 5 / 6 / 0 / 0 | voice playback, speech recognition, model translation | 740 translated strings (648 Command Center + 92 setup, counted from the dictionary files); English fallback for long help, dynamic server messages and untranslated strings; percent not measured against every string |
| en | English | 33 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 5 / 6 / 0 / 0 | voice playback, speech recognition, model translation | source interface (100% English); source-side phrasebook content, not a starter dictionary set |
| zh | Mandarin Chinese | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| hi | Hindi | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| fr | French | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| ar | Arabic (RTL) | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback; RTL rendering wired |
| bn | Bengali | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| pt | Portuguese | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| ru | Russian | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| de | German | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| ja | Japanese | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| it | Italian | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| ko | Korean | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| tr | Turkish | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| vi | Vietnamese | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| id | Indonesian | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |
| ur | Urdu (RTL) | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback; RTL rendering wired |
| pl | Polish | 12 | 1 | 0 / 0 | 0 / 0 | 0 / 0 / 0 | 3 / 3 / 0 / 0 | voice playback, speech recognition, model translation | 0 translated strings; English fallback |

Life First uses the saved local profile keywords when available and a
sensible off-grid/travel default otherwise. Profile keywords reorder matched
life blocks after medical help, bring matching phrases to the front of their
block, and report gaps where Tier 1 has no verified phrase (solar power, rig
repair, local rules). Only generic matched keywords are returned; private
profile text is not copied.

What is missing for Tier 2 in every language: 1,500-2,500 verified everyday
words plus sentence-building practice (0 words and 0 sentence exercises are
shipped). Tier 3 is missing verified grammar notes and guided conversation
practice. Tier 4 is missing verified dialogues, listening items with honest
audio status and free-form production prompts.

## Scenario library

Registers are ordered Emergency -> Travel practical -> Daily life ->
Casual/social. Emergency scenarios sit right after Life First. Every
  scenario turn uses an existing phrasebook id; the learner plays their own
  side and chooses the target-language reply to the base-language NPC line.
  Scenario scripts exist in English and Spanish only. With another base
  language (for example French -> Spanish), the NPC line uses the English
  script, is labelled `lang="en"` with `npc_fallback: true`, and the lab says
  that a base-language script is not available yet.

* Spanish and English: Emergency 5, Travel practical 6, Daily life 0 (locked,
  unlocks with Tier 2), Casual/social 0 (locked, unlocks with Tier 3).
* The 16 starter packs: Emergency 3, Travel practical 3, Daily life 0
  (locked), Casual/social 0 (locked).
* Planned daily and casual blueprints stay locked and are reported in
  `scenarios_planned`.

## Language pairs (base -> target)

The lab builds on pairs (base -> target). A base is English plus every
installed pack. Phrase data is reused in both directions where it is honest.
A base that equals the target is reported as `self-pair` with 0 usable
phrases and never as a real course. When another base pack is installed the
lab picks that base instead (for example, viewing the English pack with all
18 packs installed uses Spanish as the base, so English -> English is not
shown as a real pair).

* Real: 274 of 306 pairs when all 18 packs are installed.
  * English base -> every other target: real for every phrase in the target
    pack (33 for Spanish/English, 12 for starter packs).
  * Spanish base -> every other target: real (33 for English, 12 for starter
    packs).
  * Starter base -> another starter target: real for all 12 shared starter
    phrases in the target pack.
* Partial: 32 pairs. Starter base -> Spanish and starter base -> English are
  real for 12 of 33 phrases; the remaining 21 need verified base-language
  phrases (reported in `pair.missing_ids`).
* Architecture-only: 0 pairs among installed packs today. A pair with no
  base-language phrase data (for example a base code that is not installed or
  has no phrase rows) reports `architecture-only` with `usable=0`; the course
  then has no usable rows for that pair instead of inventing phrases.

## Scout wiring map

Scout is wired on the Language lab screen and the Learn mission path panel.
Every Language lab section is one screen, so Scout stays visible on overview,
Life First, the emergency scenario library, pack picker, lesson steps,
feedback and completion. Other Control Center views (Home, Chat, Field, Hub,
Security, Library, Coding, System) do not have Scout in a guide role yet;
those screens are reported as missing him.

| Scout state | Asset | Learning event / screen |
| --- | --- | --- |
| idle | `scout-master-fixed-eyes.webp` | Language lab overview with no active lesson; uses Life First profile pose (`scout-water.webp`, `scout-solar.webp`, `scout-wrench.webp`) when the owner profile matched keywords |
| greet | `scout-waving.webp` | Learn mission path panel on first visit; Language lab greet bubble when a new pack is ready |
| teaching | `scout-teacher.webp` | Lesson step shown (reading, listening, writing, speaking, Life First) and Learn lesson start; scenario turns use the scenario costume instead |
| correct | `scout-thumbs-up.webp` | Correct answer feedback (language lab and Learn checkpoint); scenario turns keep the scenario costume |
| wrong | `scout-expr-confused.webp` | Wrong answer feedback (language lab and Learn checkpoint); never guilt or streak pressure |
| proud | `scout-expr-proud.webp` | Mastered phrase / Learn panel after completed lessons |
| curious | `scout-expr-surprised.webp` | Show phrase / reveal in speaking drill |
| complete | `scout-expr-celebrating.webp` | Lesson complete and final feedback |
| sleepy | `scout-expr-sleepy.webp` | Daily goal done today; Scout rests after the session |
| scenario costume | `scout-costume-mechanic.webp` (Emergency), `scout-costume-raincoat.webp` (Travel), `scout-costume-teacher.webp` (Daily), `scout-costume-cowboy.webp` (Casual) | Role-play scenario lesson step, feedback and completion while the scenario costume applies |

Scout instructs in the learner's base language (the text bubble uses the
Spanish dictionary when Spanish is the base, with English fallback for other
untranslated interfaces), mirrors the target-language phrase in the text
bubble (`#language-scout-echo`, with `dir` and `lang` set for the target,
including RTL), and uses warm, supportive text only. No guilt, loss or streak
pressure is used.

## Honesty flags

Per language, `honesty.voice_playback`, `honesty.speech_recognition` and
`honesty.model_translation` are `unverified` with `verified_on_phone: false`
and `verified_for_language: false`. These stay marked unverified until tested
on a real phone for that language. Listening uses the written pronunciation
guide for every language (local voice helper is Spanish-only and still not
verified on phone hardware); speaking is a self-check.
