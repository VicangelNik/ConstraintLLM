---
name: problem-statement-section
description: Copy a problem's statement verbatim from statements.json into a "## Statement" section of its cost_data/<Problem>/README.md in this repo, as done for SendMore, format it like the IDE's markdown reformat, and verify it matches word for word. Use this whenever the user wants a problem's statement shown, documented, copied, synced or refreshed in a problem README (data/induscp or data_minizinc/induscp), e.g. "add the statement section for StripPacking like SendMore", "put the statement in the README of X", "the statement changed, update the README", or "check the README statement is still in sync".
---

# Problem statement section

Each IndusCP problem's statement (the text the LLM is given) lives in `<root>/statements.json` under `"problem"`.
For readability it is also copied, word for word, into the problem's README, `<root>/cost_data/<Problem>/README.md`,
as a `## Statement` section:

- placed before the first `## ` heading (after the title and intro);
- one line naming the source:
  ``The exact `<Problem>` problem statement given to the LLM, from `<root>/statements.json` (../../statements.json from this file):``
- then the exact statement text as plain markdown (not in a code block, so it renders);
- finally the section is formatted the way the user formats markdown in the IDE: lines wrapped at 120 characters
  (never inside a word or an `inline code` span), a blank line before a list and around a code block, and the
  continuation lines of a list item indented to the item's text. Headings, tables and code blocks are not touched.
  Only whitespace changes; the words stay exactly those of `statements.json`.

Only the README is written; no separate `statement.md` file.

`<root>` is `data/induscp` (PyCSP3, the default) or `data_minizinc/induscp` (MiniZinc). They have different
statements, so use the root the user means; if they say "minizinc", use `data_minizinc/induscp`.

## Why verbatim matters

These copies are used to compare the PyCSP3 and MiniZinc statements and to document exactly what the LLM saw. A
reworded, reformatted or "cleaned up" copy defeats that, and the source line would then be false. So the copy must be
the exact text: no fixing typos, no converting LaTeX or `\n`, no trimming, no added commentary inside it. Line
wrapping and indentation are the only changes allowed, because they don't change a single word. If the user
wants the statement itself changed, that is a separate edit to `statements.json`; afterwards rerun this skill.

## How to do it

Use the bundled script; it copies the text, formats the section and checks the result, which is more reliable than
retyping:

```bash
python .claude/skills/problem-statement-section/scripts/add_statement.py <Problem> [<Problem> ...]
python .claude/skills/problem-statement-section/scripts/add_statement.py --root data_minizinc/induscp <Problem>
python .claude/skills/problem-statement-section/scripts/add_statement.py --check <Problem>   # verify only, writes nothing
```

Run it from the repo root. Problem names are case-sensitive, as in `statements.json` (the script suggests the right
casing if it differs). It is safe to rerun: an existing `## Statement` section is replaced, not duplicated, so after
a statement changes, rerunning refreshes it. Use `--check` when the user only asks whether a README is in sync.

Each problem prints `[ok]` when the section has exactly the words of `statements.json`, in order, or `[fail]` /
`[skip]` with the reason. The check ignores whitespace on purpose, so a section the user re-wrapped by hand in the IDE
still passes; any changed, added or missing word fails.

Formatting applies only to the `## Statement` section the script writes; the rest of the README is left as it is.

## After running

1. Show the user the new `## Statement` section (the lines of the README around it) so they can see where it landed.
2. Say plainly that the section does not update itself: if `statements.json` changes, rerun the skill (or `--check`
   to see whether it drifted).
3. Mention anything odd you notice in the statement only as a note to the user, without changing the copy; for
   example, an Input Format that no longer matches the instance files, or a worked example that reveals an expected
   answer in `N.out`.
4. Do not commit unless the user asks.
