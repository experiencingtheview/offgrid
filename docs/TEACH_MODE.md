# Teach mode

`offgrid teach` gives an instructor a lesson plan, printable handouts, and
local class progress. It **reads** the Learning Center content through its
public read-only functions. It never edits lessons or topics, and it does not
use the network, an account, or a model.

```console
offgrid teach topics
offgrid teach topics --domain survival
offgrid teach plan --topic survival-priorities --topic water-purification --class-name "Sunday class"
offgrid teach handout survival-priorities --format html --output ~/Desktop/survival.html
offgrid teach class-create "Sunday class"
offgrid teach progress "Sunday class" Alex survival-priorities --status practicing --note "did task"
offgrid teach class-show "Sunday class"
```

## Handouts

`teach handout TOPIC` prints Markdown. `--format html` prints a printable HTML
page with print styles. `--output PATH` writes a **new** file and refuses to
overwrite an existing one. Handouts include:

- what the student will learn, key ideas, and safety notes;
- a practice task, a worked example, and practice questions;
- answer notes for the instructor;
- the words-to-know glossary and the source cards with attribution.

Every handout includes the stop-and-get-help line: stop if anything feels
unsafe, and ask a qualified person before electrical, fuel, water-treatment, or
high-risk work. The content source is recorded as the OffGrid Learning Center
(read-only).

## Lesson plans

`teach plan --topic ID` accepts one or more topic IDs (repeat `--topic`, or give
them as positional words). It prints each topic's goal, objectives, safety
notes, practice task, and estimated minutes, plus the total time. Unknown
topics are rejected.

## Local progress

Progress is stored only in `.offgrid/teach/classes/<class-name>.json` with
private permissions. Class names, student names, and notes are checked for
plain input. Status is one of `not_started`, `practicing`, or `confident`.
`class-show` prints counts and each student's topics. `--json` is available on
all actions. Nothing is uploaded or synced unless you copy the file yourself.
