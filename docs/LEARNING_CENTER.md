# OffGrid Learning Center

The Learning Center is the offline learning game in OffGrid. It teaches practical
off-grid skills with a focused curriculum, short interactive missions, field
tasks and verified sources. It stays free, MIT licensed, local-first and fully
usable offline. It needs no account, no API key, no telemetry and no cloud
service. A local AI model can add extra lessons when one is running, but the
offline lesson bank is complete without any model.

## Audit of the starter bank (21 December 2026)

Before this work the bank had 22 domains (21 subjects plus `custom`) and 35
starter topics.

| Domain | Topics before | Topics now | Levels now |
| --- | ---: | ---: | --- |
| Coding | 4 | 5 | 0-3 |
| Agriculture | 4 | 5 | 0-3 |
| Survival | 2 | 4 | 0-3 |
| Scavenging | 2 | 4 | 0-3 |
| Mechanical | 3 | 4 | 0-3 |
| Electrical | 2 | 4 | 0-3 |
| Energy | 2 | 4 | 0-3 |
| Food | 2 | 4 | 0-3 |
| Security | 2 | 4 | 0-3 |
| Water | 1 | 4 | 0-3 |
| First aid | 1 | 4 | 0-3 |
| Shelter | 1 | 4 | 0-3 |
| Fire | 1 | 4 | 0-3 |
| Navigation | 1 | 4 | 0-3 |
| Radio | 1 | 4 | 0-3 |
| Toolcraft | 1 | 4 | 0-3 |
| Animal care | 1 | 4 | 0-3 |
| Textiles | 1 | 4 | 0-3 |
| Weather | 1 | 4 | 0-3 |
| Repair | 1 | 4 | 0-3 |
| Planning | 1 | 4 | 0-3 |

Topic totals: 35 before, 86 now (51 added). Every subject domain now has at
least one topic at each of Level 0, Level 1, Level 2 and Level 3.

### What was thin before

* **Depth per topic.** Each curated topic had only 4-5 author-written steps and
  about 1,500-2,300 characters of lesson data. The lesson builder added a
  reflection and a teach-back step, but there was no ladder level, no "what is
  next" link and no per-level project.
* **No beginner-to-advanced path.** Prerequisites existed on some topics (for
  example `coding-debugging` after `coding-first-steps`), but 17 of the 21
  subjects had no path beyond one or two topics. A user who finished
  `water-purification` had nowhere to go in the Water domain.
* **Unverifiable or vague claims.** Topic records carried no provenance fields.
  Source cards existed in `learning_sources.py`, but topics and lessons did not
  say which card backed which content, and some lesson statements were vague
  where an official source gives a clear rule:
  * `water-purification`: "Bringing water to a rolling boil for the time local
    public-health guidance recommends" - no time and no named source.
  * `weather-reading`: "wait until enough time passes after the last thunder" -
    no rule and no source, while NWS gives a clear 30-minute rule.
  * `fire-safety`: no smoke-alarm test, replacement or escape rule, while USFA
    publishes simple ones.
* **Weak engagement fields.** Lessons had a hook, active recall steps and a
  field task, but no explicit payoff ("you can now ...") and no spaced-review
  prompts stored with the content. Custom topics fell back to generic scaffold
  prompts such as "First move for {topic}: what is safest?".

## Curriculum ladder

Every topic carries `ladder_level` (0-3), `stage`, `prerequisites` and a
`curriculum` record. The shared definitions live in
`offgrid/learning_curriculum.py` (`LADDER_STAGES`, `CURRICULUM`,
`SAFETY_CRITICAL_DOMAINS`, `ladder_for_topics`).

| Level | Name | Who it is for | What each level records |
| --- | --- | --- | --- |
| 0 | First win | Zero experience. First 5 minutes. | A safe first decision or quick win. The quick-start mission (`quick_start_lesson`) gives a 5-minute start for every topic. |
| 1 | Beginner | A user who can do the Level 0 step. | Core habit with guided practice. |
| 2 | Intermediate | A user who has practiced Level 1. | Combine skills, handle harder cases and spot mistakes. |
| 3 | Advanced / Well-versed | A user who can work without step-by-step hints. | Plan, teach back and run a real drill or project with a safety margin. |

Each `curriculum` record has these fields:

* `prerequisites` - topic ids that come first (the same list as the topic's
  `prerequisites`). Chains resolve and have no cycles; a test checks this.
* `objectives` - the three learning objectives from the topic's curated lesson,
  plus `level_goal` in one line.
* `practice` - the hands-on task. The full steps are in `field_task_for_topic`.
  Tasks use cheap or common materials (paper, jars, cloth, notebook, basic hand
  tools).
* `check` - the check-for-understanding prompt.
* `project` - a real-world project or drill for the level.
* `payoff` - an explicit "You can now ..." statement.
* `review_prompts` - two spaced-review questions. The spaced-review scheduler
  still decides when a topic is due; these prompts give the learner a concrete
  recall task when it is.
* `next_step` - what to do next and why.

The player always shows progress, XP and streaks. Every lesson step carries
`xp`, the field task feeds mastery and the lesson `reward` includes XP and a
badge. Content fields (`hook`, `payoff`, `review_prompts`, `next_step`)
connect directly to those systems without changing the game rules.

## Verifiable information standard

Every starter topic must be traceable to at least one source card in
`offgrid/learning_sources.py`.

* **Source cards** record `title`, `publisher`, `edition`, `url`, `section`,
  `license`, `attribution`, `checked_at`, `review_at` and `local_note`. Cards
  point to official manuals, public agencies, standards bodies or university
  extension services. OffGrid stores metadata only and never fetches pages at
  runtime.
* **Topic provenance.** Every starter topic has a `provenance` record:
  `standard: "traceable-source"`, `source_ids` (the attached cards),
  `checked_at` and `review_at`. Each listed card must map back to the topic.
* **Lesson provenance.** `fallback_lesson` and `quick_start_lesson` include
  `source_ids` and a `provenance` record, and every lesson step carries the
  source card ids for that topic. Steps for added topics name their source in
  the explanation where a number or rule is stated.
* **Custom topics** have no verified source card. They are marked
  `provenance.standard = "general-guidance"` with the local practice-scaffold
  source, and the lesson says no verified manual is mapped yet.
* **No invented facts.** Do not add statistics, thresholds, frequencies, doses
  or citations that are not in a cited source. If a claim cannot be verified,
  write it as general guidance or leave it out.
* **Verified facts used in added content** (each tied to an attached card):
  * CDC: bring clear water to a full rolling boil for 1 minute; 3 minutes above
    6,500 feet; boiling does not remove harmful chemicals; most portable
    filters do not remove viruses or bacteria unless labeled to.
  * NWS: when thunder roars, go indoors; use a substantial building or a
    hard-topped metal vehicle; wait at least 30 minutes after the last thunder;
    no place outside is safe in a thunderstorm.
  * USFA/NFPA: smoke alarms in every bedroom, outside each sleeping area and on
    every level; test monthly; replace alarms 10 years from the manufacture
    date; replace replaceable batteries at least once a year; get out and stay
    out, then call the fire department.
  * CPSC/USFA: never run a generator, charcoal grill or fuel-burning heater in
    an enclosed space; carbon monoxide is invisible and odorless.
  * Ready.gov: store at least one gallon of water per person per day for
    several days; review the kit and replace expired items at least yearly.
  * USDA FSIS/FDA/CDC: Clean, Separate, Cook, Chill; refrigerator at 40 F (4 C)
    or below; freezer at 0 F (-18 C) or below; refrigerate perishables within
    2 hours (1 hour above 90 F); reheat leftovers to 165 F or hot and steaming.
  * CDC: wash hands with soap and water for at least 20 seconds.

The source registry has a `checked_at` date of 2026-12-21 and a review date of
2027-06-21. Review and update cards when guidance changes.

## Safety-critical domains

`first_aid`, `electrical`, `fire`, `survival`, `mechanical`, `water` and
`food` get the strictest standard.

* Every topic in these domains is marked `safety_critical: true` and gets the
  explicit line: "Stop and get help from a qualified professional or local
  emergency service if anything is outside this lesson's safe beginner scope."
* Lessons teach safe decisions, recognition and boundaries, not procedures
  beyond safe beginner scope. First aid teaches scene safety, calling for help,
  direct pressure with a barrier and following dispatcher instructions. It
  does not give CPR ratios, drug doses or tourniquet steps. Electrical and
  energy content stays at low-voltage, unplugged practice and sends mains and
  fixed wiring to a qualified electrician. Fire content teaches prevention,
  alarms, escape and extinguisher limits, not building fires indoors.
* Every field task includes the general safety line: "This is educational
  practice, not certified trade, medical, legal or drone-operation advice.
  Follow local rules and use qualified help for real work."

## Engagement standard

Every topic lesson includes:

* a **hook** (one question or idea),
* **objectives** (three, plain language),
* **one concept per step** with active recall (choice, true/false, order,
  scenario and interactive match/sort/build games),
* a **hands-on field task** using cheap, common materials,
* a **teach-back** step with a simple rubric,
* a **payoff** ("You can now ..."),
* **two spaced-review prompts** and a **next step**.

Technical terms appear in a topic glossary (`learning_sources.glossary_for`).
New terms added with this work include whetstone, bevel, series circuit,
parallel circuit, continuity, pace count, contour line, smoke alarm and
others. Text is short, direct and written for a beginner.

## Survival flagship study guide

Survival is a flagship domain: 19 topics across four ladder levels, each with
one complete study guide a zero-experience learner can start today and study
through to well versed. The catalog has 117 topics in total (35 original + 82
added).

| Level | Topics |
| --- | --- |
| Level 0 - First win | `survival-priorities`, `survival-first-five-minutes` |
| Level 1 - Beginner | `survival-signaling`, `survival-shelter-emergency`, `survival-water-finding`, `survival-fire-basics`, `survival-clothing-layering`, `survival-tools-knife-safety` |
| Level 2 - Intermediate | `survival-exposure-protection`, `survival-navigation-route`, `survival-weather-awareness`, `survival-food-foraging-limits`, `survival-hygiene-sanitation`, `survival-first-aid-response`, `survival-vehicle-breakdown` |
| Level 3 - Advanced | `survival-group-drill`, `survival-kits-and-checklists`, `survival-vehicle-rv-safety`, `survival-study-capstone` |

Every Survival topic carries a `study_guide` (also on `fallback_lesson` and
`quick_start_lesson`). Each guide has: objectives, a plain-language overview,
defined key terms, active-recall questions with answers, a scenario check
("what do you do first when ..."), common mistakes, a one-page summary
checklist, a hands-on drill with cheap tools, spaced-review prompts, a
"you can now ..." payoff, the next step, safety lines and provenance
(`source_ids`, checked and review dates). `learning_content.survival_study_guide(topic_id)`
returns a copy, and `learning_content.survival_level_self_tests()` returns the
four level self-tests (each with questions and answers, a task and a payoff).
Everything is local text, so it can be shown offline or printed.

### Verified Survival facts used

* Rule of threes: the U.S. Air Force Arctic Survival School teaches 3 hours
  shelter, 3 days water, 3 weeks food; Oregon State Emergency Management adds
  3 seconds without blood and 3 minutes without air. The guides say plainly
  that published versions differ, treat the numbers as rough guideposts and
  put air and severe bleeding first.
* Campfire: Smokey Bear / US Forest Service - at least 15 feet from tents and
  gear, 10-foot cleared area, no flammable liquid, never unattended, and
  drown, stir, drown, feel with the back of your hand until cold.
* Water: CDC - full rolling boil for 1 minute, or 3 minutes above 6,500 feet;
  boiling does not remove fuel or chemicals.
* Hygiene: Leave No Trace / USDA Forest Service - cathole 6 to 8 inches deep,
  200 feet from water, camp and trails; wash hands at least 20 seconds.
* First aid: direct pressure with a barrier, scene safety, call emergency
  services and follow the dispatcher. No CPR ratios, drug doses or tourniquet
  steps.
* Weather: NWS - a substantial building or hard-topped vehicle is safe in
  thunder; wait 30 minutes after the last thunder; never walk or drive through
  flood water.
* Vehicle: NWS / Ready.gov - stay with the vehicle in snow when no safe
  building is visible; run the engine about 10 minutes per hour with a window
  cracked and the exhaust pipe clear.
* CO and propane: CPSC - CO alarm means get outside to fresh air, call
  emergency services and do not re-enter until responders say it is safe.
  PERC - propane smell means no flames, sparks, switches or phones, get out and
  call the supplier or 911 from a safe distance; shut the tank only if safe.
* Food: USDA FSIS and university extension - never eat wild plants or
  mushrooms without certain local expert identification; apps are not reliable.
* Kits: Ready.gov - at least one gallon of water per person per day for
  several days; review kits at least once a year; discard swollen, dented or
  corroded cans.

New source cards added for this work: `osu-rule-of-threes`,
`usaf-rule-of-threes`, `smokey-campfire`, `lnt-waste`, `perc-propane`,
`fema-winter`, `fs-lost`, `msu-foraging` and `ready-car`. They sit beside
existing cards such as `ready-plan`, `nws-safety`, `cpsc-co`,
`cdc-healthy-water`, `ready-kit`, `fsis-food-safety`,
`medlineplus-first-aid`, `nhs-first-aid`, `redcross-prepare` and the
navigation and weather cards. The source lookup keeps up to five cards per
topic.

Non-U.S. source cards were added so topics that relied only on U.S. federal
or U.S. charity pages also cite an authoritative source from another country:
`uk-fire-safety-home`, `hse-work-equipment`, `think-cycle-safety`,
`ncsc-top-tips`, `fsa-food-safety-home`, `rhs-composting`, `rhs-crop-rotation`,
`metoffice-weather-warnings`, `uk-prepare-emergencies`, `uk-caring-for-pets`,
`ofcom-amateur-radio` and `esf-extension-leads`. They sit beside the existing
`nhs-first-aid` and `who-water` cards. Local rules and emergency numbers still
take priority.

Safety scope stays conservative: recognition, prevention and stabilization
only, with explicit stop-and-get-help lines, no advanced medical procedures, no
wild-food identification and no risky beginner tasks. Practice drills are
run in daylight, supervised, in a known area and stop at once for real danger.

## Scavenging, recycling and safe reuse

Scavenging now carries a full recycling and reuse ladder: 19 Scavenging topics
plus 5 Repair topics. Sixteen topics are new: 15 in Scavenging (including the
recycling topics) and one in Repair.

| Level | Scavenging and recycling topics |
| --- | --- |
| Level 0 | `scavenging-safe-salvage`, `scavenging-identify-materials`, `recycling-reduce-reuse-recycle` |
| Level 1 | `scavenging-material-sorting`, `scavenging-clean-decontaminate`, `scavenging-test-before-reuse`, `scavenging-sort-and-store`, `scavenging-hazard-walkaway` |
| Level 2 | `scavenging-tool-and-fastener-rescue`, `scavenging-hazard-batteries`, `scavenging-hazard-capacitors-refrigerants`, `scavenging-hazard-building-materials`, `scavenging-hazard-chemicals-tanks-mold`, `scavenging-hazard-e-waste`, `scavenging-reuse-pathways`, `recycling-disposal-right-answer` |
| Level 3 | `scavenging-upcycling-project`, `scavenging-upcycle-plan`, `scavenging-recycling-capstone` |

The ladder covers identifying materials, sorting, cleaning and
decontamination, testing before reuse, storage, reuse, repair and upcycle
paths, and when recycling or disposal is the right answer. Repair adds
`repair-cords-and-casings` (Level 1).

### Four-part safety-explanation standard

Every lesson in scavenging, recycling, repair, mechanical, electrical, shelter
and survival now carries a `safety_explanation` with four parts:

* `hazard` - what can hurt you and why, in plain words.
* `recognize` - the signs that tell you the hazard is present.
* `safe_path` - how to do the task safely at this level, if a safe way exists.
* `stop_line` - the clear limit where a beginner must stop and get a
  professional or proper disposal.

The same object is on the topic, on `fallback_lesson` and on
`quick_start_lesson`, and inside each study guide (55 topics in the six
domains). `learning_content.recycling_hazard_guides()` returns nine hazard
cards: lithium batteries, capacitors, refrigerants, lead paint, asbestos, fuel
and chemical containers, pressurized tanks, mold and e-waste. No lesson just
says "don't do this": each hazard names the danger and either a safe path or
the reason no safe beginner path exists.

### Scavenging study guides and self-tests

All 24 Scavenging and Repair topics carry a `study_guide` in the same format as
Survival: objectives, overview, key terms, active-recall questions, a
"reuse, recycle, or walk away, and why?" scenario, common mistakes, a
one-page checklist, a drill with safe practice materials, spaced-review
prompts, a payoff, safety lines and provenance.
`learning_content.scavenging_study_guide(topic_id)` returns a copy and
`learning_content.scavenging_level_self_tests()` returns four level
self-tests covering every Scavenging topic.

Verified facts and where guidance differs:

* Waste hierarchy (EPA): reduce and reuse first, then recycle and compost,
then disposal. When in doubt, throw it out; wishful recycling can spoil a
whole load.
* Recycling rules (EPA): check local accepted lists; keep items clean, dry and
loose; keep food, liquids, plastic bags, cords, hose and string lights out.
Local programs set their own lists and may differ.
* Batteries (EPA): never in trash or recycling; tape terminals or bag each
battery; swollen, cracked, leaking or hot batteries go apart from good ones in
non-flammable material (plastic container with sand, cat litter or
vermiculite), then to household hazardous waste. Do not press, charge or open
them.
* Capacitors (OSHA 1910.333 / 1910.147): stored energy must be discharged and
treated as energized; beginners never open microwaves, power supplies or AC
units and never discharge a capacitor themselves.
* Refrigerants (EPA Section 608): knowingly venting refrigerant during service,
repair or disposal is prohibited; keep the circuit sealed and use retailer
take-back, municipal pickup or a qualified technician.
* Lead paint (EPA): pre-1978 homes may have it; assume lead, test with a
certified inspector, wipe dust with damp cloths, never dry sand or scrape, and
use a certified lead-safe renovator for paint work.
* Asbestos (EPA): you cannot tell by looking; leave suspect pipe wrap,
insulation, ceiling texture, tiles and shingles intact; never dust, sweep,
vacuum, cut or break them; use an accredited professional.
* Mold (EPA / CDC): small areas under about 10 square feet can usually be
cleaned yourself with detergent and water, full drying, gloves, eye protection,
an N95 respirator and fresh air; porous moldy items are discarded; large or
hidden mold needs a professional; never mix bleach with ammonia.
* Chemicals and cylinders (EPA / PERC / 49 CFR 173.301): read label words,
never mix products, never reuse containers for food or water, never refill or
use a damaged, rusty or fire-damaged cylinder, and never puncture or trash
one; use household hazardous waste or the supplier.
* E-waste (EPA): reuse or repair first; delete personal data; remove batteries
where the maker says they do; CRT funnel glass contains lead and stays whole
for a certified recycler (R2 or e-Stewards).
* Cords and plugs (CPSC / USFA): replace damaged cords, do not tape them, do
not run cords under rugs or doorways and never force a three-prong plug into a
two-slot outlet.

New source cards added for this work: `epa-recycling-right`,
`epa-waste-hierarchy`, `epa-recycling-faq`, `epa-li-ion-batteries`,
`epa-damaged-batteries`, `epa-electronics-recycling`, `epa-crts`,
`osha-stored-energy`, `osha-lockout-tagout`, `epa-section608-venting`,
`epa-appliance-disposal`, `epa-lead-safe-diy`, `epa-asbestos-home`,
`epa-household-hazardous-waste`, `perc-propane-cylinders`, `ecfr-173-301`,
`epa-mold-cleanup`, `cdc-mold-cleanup`, `cdc-bleach-safety` and
`cpsc-extension-cords`.

## Core study guides and self-tests

All 117 topics in the catalog now carry a `study_guide`: the 43 Survival
and Scavenging/Repair topics plus the other 74 topics across coding, water,
shelter, fire, first aid, mechanical, electrical, energy, agriculture, food,
navigation, radio, toolcraft, animal care, textiles, weather, security and
planning. Each guide has the same shape as Survival: objectives, overview,
key terms, active-recall questions, a scenario check, common mistakes, a
one-page checklist, a hands-on drill, spaced-review prompts, a payoff, safety
lines with a stop line and provenance that points to the verified source
cards. `learning_content.core_study_guide(topic_id)` returns a copy for one
of the 74 core topics, or `None` for another domain, and
`learning_content.core_level_self_tests()` returns four level self-tests
(levels 0 to 3) whose topic lists cover all 74 core topics, with questions,
answers, a task and a payoff. `survival_study_guide` and
`scavenging_study_guide` return `None` for topics outside their own domains.
The guides are local text and print offline.

## Language lab: offline phrase drills for 18 languages

The Learning Center includes a **Language lab** that turns the human-written
emergency phrasebook into short, offline lessons. All 18 languages are
optional packs: Spanish (`es`, full 33-phrase phrasebook course), English
(`en`, full 33-phrase learnable pack), and starter sets for 16 more languages
in this order: Mandarin Chinese (`zh`), Hindi (`hi`), French (`fr`), Arabic
(`ar`), Bengali (`bn`), Portuguese (`pt`), Russian (`ru`), German (`de`),
Japanese (`ja`), Italian (`it`), Korean (`ko`), Turkish (`tr`), Vietnamese
(`vi`), Indonesian (`id`), Urdu (`ur`) and Polish (`pl`). It reuses the
Learning Center store (`.offgrid/command-center/learning.json`), XP, streak,
review scheduler and daily goal, so language progress appears with the rest
of Learning Center progress. It does not add a second progress store, model,
account, cloud service, telemetry or browser storage.

* **Optional language packs:** no language is bundled into a fresh workspace.
  Every language ships as a separate optional JSON data file in
  `language-packs/` (format `offgrid.language-pack/1`). A language pack is
  data + registration, not new code: a new pack file registers a language
  with no code changes. The first-run setup page starts with STEP ONE
  language choice (see below) and has a Language packs picker; the Language
  lab has a Language packs list, so owners pick only the languages they want
  and add or remove packs later without reinstalling anything. Each pack
  shows its size in plain language (for example "about 2 KB") before install.
  Installing copies only the pack file into
  `<workspace>/.offgrid/language-packs/<code>.json`; removing deletes only
  that file and never changes `.offgrid/command-center/learning.json`, where
  progress stays keyed per language under `courses`. Installing the pack
  again restores mastery, XP, review dates and the active lesson. The pack
  files ship next to the app as optional data under `language-packs/` (and
  `share/offgrid/language-packs/` in a wheel); the workspace
  `.offgrid/language-packs/` folder starts empty and the lab shows an empty
  state until a pack is installed.
* **Setup step one and base language:** setup STEP ONE is a language choice
  with plain language names (no flags). The chosen language is saved in
  `<workspace>/.offgrid/language-choice.json`, becomes the setup/UI language
  and the lab's default base language, and its pack is installed
  automatically when it is not English. The Command Center reads this saved
  choice at load (unless a `?lang=` override is present) and follows it when
  translated interface text exists. The pack picker then offers the
  other packs. Changing the base language inside the lab loads base-language
  prompts and phrase pairs. Only English and Spanish have translated
  interface text today: English is the source, Spanish covers 648 Command
  Center strings (including the language lab) plus 92 setup wizard strings
  (740 strings). The count is read from the two dictionary files at runtime.
  The other 16 languages use English interface fallback, and the API reports
  that coverage honestly per language.
* **Depth tiers:** each pack has four depth tiers so later material needs no
  format change: Tier 1 survival (emergency, medical, travel, safety); Tier 2
  everyday vocabulary (1,500-2,500 words) and sentence building; Tier 3
  grammar and conversation practice; Tier 4 fluency practice (dialogues,
  listening where audio honestly exists, free-form production). Tier 1 is
  shipped for all 18 packs (33 phrases for Spanish and English, 12 starter
  phrases for the other 16). Tiers 2, 3 and 4 have an explicit empty schema
  and an honest note; no unverified content is added. The Language lab runs
  Tier 1 drills and reports tiers reached, counts per tier and what is missing
  for the next tier per language. A real Tier 1 beats a fake Tier 4: the
  format and validation accept Tier 2, Tier 3 and Tier 4 material now, but
  the lab reports those tiers as not available until their verified content
  and drills ship.
* **Source:** Spanish keeps all 33 phrases and every pronunciation guide from
  `offgrid/phrasebook.py` (reviewed 2026-12-30); the phrasebook stays the
  single owner of the English/Spanish pairs. English reuses the same 33
  English phrases as a learnable pack. Each other language has a 12-phrase
  starter set in `language-packs/<code>.json`: 3 phrases in each of the four
  mastery groups (Emergency help, Medical, Travel essentials, Safety), checked
  against dictionaries and reference guides. The 21 missing phrasebook
  phrases per language are reported as a coverage gap (12 of 33), and
  native-speaker review is still pending. No copyrighted course content is
  fetched; all text is local data.
* **Life First sequencing:** every pack opens with **Life First**: the words
  for the learner's actual life (medical and emergency help, power and water,
  travel and safety, food, people and region) before generic curriculum. It
  uses the saved local system/learning profile keywords when available and a
  sensible off-grid and travel default otherwise. Profile keywords reorder
  matched life blocks after medical help and bring matching phrases first;
  topics with no verified Tier 1 phrase (solar power, rig repair, local rules)
  are reported as gaps. Only generic matched keywords are returned; private
  profile text is not copied. Emergency scenarios sit right after Life First.
* **Scenario library:** each pack has role-play scenarios where the learner
  plays their own side and chooses the phrase they would say. Registers are
  ordered Emergency (medical, breakdown, fire, weather, authorities), Travel
  practical (directions, fuel and repairs, lodging, markets, money, local
  safety), Daily life (introductions, small talk, invitations, thanks and
  apologies) and Casual/social (friends, humor, customs, etiquette including
  what NOT to say, storytelling). Spanish and English have 5 emergency and 6
  travel scenarios; the 16 starter packs have 3 emergency and 3 travel
  scenarios. Daily life and casual registers stay locked with their unlock
  tiers and reasons because verified Tier 2/3 phrases are not shipped yet.
  Every scenario uses existing phrasebook ids and Scout scenario costumes.
  Scenario scripts exist in English and Spanish only: other base languages
  show the English non-player line with an honest English-fallback note and
  the correct `lang` attribute instead of a wrong language label.
* **English, language pairs and install language:** the lab is built on
  language pairs (base → target) reusing phrase data in both directions.
  Spanish → English and English → Spanish are real for all 33 phrases. Base
  English → any installed target is real for the phrases in that target pack.
  A starter-pack base → another starter-pack target is real for all 12 shared
  starter phrases. A starter-pack base → Spanish or English is partial
  (12 of 33 phrases; the rest need verified base-language phrases). Pairs
  with no base-language phrase data are reported as architecture-only. A base
  that equals the target is reported as `self-pair` with 0 usable phrases
  (never as a real course), and when another base pack is installed the lab
  picks that base instead. All 306 pairs for the 18 installed packs are
  reported by status (274 real, 32 partial, 0 architecture-only today; see
  [docs/LANGUAGE_REPORT.md](LANGUAGE_REPORT.md)).
* **Progress state:** `state["language"]` stores `selected`, `base` and one
  entry per language under `courses`, each with its own records, skills,
  history, active lesson and daily goal. Older single-course Spanish state
  migrates to `courses.es`; unknown junk language codes are dropped, while
  courses for known packs stay saved when a pack is not installed so
  reinstalling the pack restores progress. XP, streak, review and reset logic
  stay shared. The most recently started course is saved as `selected`; a
  page reload resumes that course and its active lesson. If the selected
  course's pack is removed, the lab shows the empty state (or another
  installed pack) without deleting saved progress.
* **Short daily lessons:** the daily lesson has up to 6 phrases (about 5
  minutes) and mixes all four drill styles: reading, listening, writing and
  speaking. A short path splits the four groups into 9 lessons of up to 4
  phrases.
* **Drills:** reading chooses the meaning; listening chooses the phrase you
  heard and can play it with the local voice helper (Spanish only); writing
  types the phrase and accepts missing accents and punctuation with an
  exact-spelling note; speaking asks you to say the phrase aloud and check
  yourself. Text normalization preserves each script (Chinese characters,
  Japanese kana, Hangul, Devanagari, Bengali, Cyrillic, Arabic and Urdu
  letters) and ignores optional Arabic and Urdu diacritics. Arabic and Urdu
  set `dir="rtl"` and `lang` on phrase rows, drill target text and
  target-language options (English prompts and meanings stay left-to-right),
  reveal text and the writing input, with right-aligned styling in
  `control.css`.
* **Offline honesty:** reading and writing work fully offline. Listening plays
  audio through the local voice helper when one is installed and otherwise
  falls back to the phrasebook pronunciation guide; the local voice helper is
  Spanish only, so other languages show an honest message and the
  pronunciation guide. Speaking is a self-check; speech recognition is not
  available. Spanish reading and writing drills were checked in Chrome on a
  real Android phone (DOOGEE S41 Max) against the phone-hosted Command
  Center, so their payload marks `verified_on_phone: true`. That phone test
  does not transfer to any other language: all drills in the 16 starter
  languages stay `verified_on_phone: false`. Voice playback, speech
  recognition and model translation are `unverified` with
  `verified_on_phone: false` and `verified_for_language: false` for every
  language in every payload; they stay unverified until tested on a real
  phone for that language. A Spanish voice and speech recognition are
  **not verified** on phone hardware, and the payload and UI say so.
* **Spaced repetition:** each phrase keeps mastery, attempts, skill counts,
  a review interval and a next-review time. Correct answers raise mastery and
  reuse the Learning Center review intervals (2 to 30 days); wrong answers
  lower mastery and schedule a 1-day review. A phrase shows New, Learning,
  Mastered or Due for review.
* **Mesh text limit:** every phrase fits in one OffGrid mesh text (200 UTF-8
  bytes), shown next to writing drills and each phrase row. Writing answers
  over 200 UTF-8 bytes are refused. Mesh text is message formatting only;
  OffGrid has no radio transport.
* **Interface language:** the panel labels, Course selector, Life First,
  scenario library, tier report, base selector and source and honesty notes
  have human-written Spanish entries in
  `offgrid/web/control/control-i18n.js`; setup step one and the pack picker
  have Spanish entries in `offgrid/web/setup-i18n.js`. Lesson prompts and
  phrase text stay in the base language and the target language as learning
  content. Other chosen languages fall back to English interface text until
  their interface text is translated.
* **Scout at every step:** Scout is a guide on every Language lab screen
  (overview, Life First, emergency scenarios, pack picker, lesson steps and
  completion) and on the Learn mission path panel. He greets, teaches,
  demonstrates, reacts and closes a session with the full expression/pose set
  (idle, greet, teaching, correct/wrong, proud, curious, sleepy, complete,
  celebrating) using the real files in
  `offgrid/web/assets/characters/scout/`. Scout instructs in the learner's
  base language, mirrors the target-language phrase in the text bubble, wears
  scenario costumes (mechanic, raincoat, teacher, cowboy) and is warm and
  supportive with no guilt or streak pressure. The fixed-eyes master is the
  default; there is no placeholder fallback. The same
  `offgrid/web/assets/characters/` tree also holds every Scout pose, costume,
  caricature and expression plus `pete/` for Pistol Pete. The Command Center
  serves these files read-only at `/assets/characters/...` from
  `offgrid/web/assets/`, and the wheel package data includes both asset
  folders. The full Scout wiring map and the list of screens without Scout
  (Chat, Library, Coding, Hub, Security, System, Home, Field) are in
  [docs/LANGUAGE_REPORT.md](LANGUAGE_REPORT.md).
* **Files and routes:** `offgrid/language_packs.py` (pack format, validation,
  install/remove, language choice, plain sizes, tier metadata and coverage
  report), `offgrid/language_catalog.py` (installed-pack registration and
  base → target pairs), `offgrid/language_life.py` (Life First),
  `offgrid/language_scenarios.py` (role-play library), `language-packs/*.json`
  (one optional data file per language), `offgrid/language_course.py`,
  `offgrid/web/setup.{html,js,css}` and `offgrid/web/setup-i18n.js` (step one
  language choice and pack picker), `offgrid/web/control/control-language.js`
  (Language lab, packs, Life First, scenarios, tiers, base pairs and Scout
  guide states), `offgrid/web/control/control-learn.js` (Learn mission path
  Scout guide), `offgrid/web/control/control.css`,
  `offgrid/control_http.py` (`/assets/...` read-only static route),
  `offgrid/web/assets/characters/` (canonical Scout and Pistol Pete WebP
  art), `GET /api/language?lang=<code>&base=<code>`,
  `POST /api/language/start` (accepts `language`, `base`, `scenario` and modes
  `daily`, `review`, `group`, `life_first`, `scenario`),
  `POST /api/language/answer`, `GET/POST /api/language-packs` (POST body
  `{"selected": [codes]}` sets installed optional packs) and
  `GET/POST /api/language-choice` (POST body `{"language": code}` saves setup
  step one). Reset and delete use the existing Learning Center data controls,
  and export includes `language` (including saved courses for known packs that
  are not installed). Portable and full bundles carry the pack files as
  separate optional data, not installed.
* **Tests:** `tests/test_language_course.py` covers phrasebook coverage, the
  200-byte limit, daily lesson style mix, socket-blocked offline paths,
  accent-tolerant writing, script and RTL normalization, per-language
  progress isolation, state migration, honest per-language flags, streaks,
  local storage, pack validation and tier 2/3/4 schema, plain sizes, install
  and removal with progress kept in `learning.json` and reinstalled state
  restored, all-optional packs and setup language choice, Life First, the
  scenario library and role-play lessons, English pack and base → target
  pairs, UI translation coverage, Scout wiring, routes, UI wiring and docs;
  `tests/test_easy.py` covers setup status, the pack picker route and the
  language choice route; `tests/test_control_web_assets.py` covers the
  canonical character asset set, wheel package data and the Scout image
  wiring. The per-language report is in [docs/LANGUAGE_REPORT.md](LANGUAGE_REPORT.md).

## Where the content lives

* `offgrid/learning_content.py` - core catalog, curated lesson bank, field
  tasks, lesson builder, safety guidance and offline fallback lessons.
* `offgrid/learning_curriculum.py` - ladder stages, prerequisites, curriculum
  records for every topic, merge helpers and provenance attachment.
* `offgrid/learning_data_a.py` to `offgrid/learning_data_d.py` - the 51 added
  topics, lessons, field tasks and glossary terms, grouped by domain batch.
* `offgrid/learning_survival_data.py` - the 15 added Survival topics, their
  ladder positions, curriculum, lessons, field tasks, glossary terms and
  source-card links.
* `offgrid/learning_survival_study.py` - study guides for all 19 Survival
  topics, the four level self-tests and the attach helpers.
* `offgrid/learning_recycling_data.py` - the 16 added Scavenging, recycling and
  Repair topics, curriculum, lessons, field tasks, glossary terms, nine hazard
  cards and four-part safety explanations for 55 topics.
* `offgrid/learning_recycling_study.py` - study guides for all 24 Scavenging and
  Repair topics, the four Scavenging level self-tests and the attach helpers.
* `offgrid/learning_core_study.py` - study guides for the other 74 core topics,
  the four core level self-tests and the attach helpers.
* `offgrid/learning_core_guides_a.py` to `offgrid/learning_core_guides_d.py` -
  guide source data for the 74 core topics, grouped by domain.
* `offgrid/learning_sources.py` - verified source cards, glossary and helpers
  to attach source cards and glossary terms to added content.
* `tests/test_learning_content.py` - schema, ladder, provenance, safety,
  Survival and Scavenging study-guide, hazard and engagement tests.
* `tests/test_learning_game.py`, `tests/test_learning_projects.py`,
  `tests/test_learning_flow.py`, `tests/test_learn.py` - learning loop,
  projects, spaced review and memory tests.

## Adding or changing content

1. Pick the domain and ladder level. Add or update the topic id in
   `learning_curriculum.py` (`CURRICULUM` or `_NEW_LADDER` plus a batch file).
2. Write a 4-step lesson (at least two recall steps and one order step or
   scenario step), a field task with at least three steps and common tools, and
   glossary labels. Make every prompt unique across the whole catalog.
3. Attach at least one existing verified source card, or add a new card with a
   real URL, publisher, edition, licence, checked date and review date. Never
   invent a citation or a safety threshold.
4. Run the learning tests:

   ```sh
   python3 -m unittest tests.test_learning_content tests.test_learning_game tests.test_learning_projects tests.test_learning_flow tests.test_learn
   ```
