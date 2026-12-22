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

## Where the content lives

* `offgrid/learning_content.py` - core catalog, curated lesson bank, field
  tasks, lesson builder, safety guidance and offline fallback lessons.
* `offgrid/learning_curriculum.py` - ladder stages, prerequisites, curriculum
  records for every topic, merge helpers and provenance attachment.
* `offgrid/learning_data_a.py` to `offgrid/learning_data_d.py` - the 51 added
  topics, lessons, field tasks and glossary terms, grouped by domain batch.
* `offgrid/learning_sources.py` - verified source cards, glossary and helpers
  to attach source cards and glossary terms to added content.
* `tests/test_learning_content.py` - schema, ladder, provenance, safety and
  engagement tests.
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
