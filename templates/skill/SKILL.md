---
name: example-tag-report
description: "Read-only. The account's biggest property tags by record count. Use when the operator asks which tags hold the most records."
---
# Example tag report

A working template. Copy this folder to `Skills/<category>/<your-skill>/`, rename the skill, the tool and the script, and follow `guides/HOW_TO_CREATE_A_SKILL.md` and its checklist. `test_example.py.txt` becomes `scripts/test_<your-skill>.py`. The A/B step writes the `model:` block above; don't add it by hand.

## When to use it

The operator asks which tags are biggest, or how many records a tag holds.

## Inputs

| Input | Required | Meaning |
|---|---|---|
| `search` | no | Only tags whose title contains this |
| `limit` | no | How many tags to show, 1 to 25 (default 10) |

Secrets: `DATASIFT_API_KEY` in `.env`. Nothing else.

## What it does

Reads the tag list from DataSift once. It never writes, never opens property detail, and never spends usage.

## Reply

One line per tag: the title and its record count, biggest first, exactly as the result gives them. Then `total_tags`. If `ok` is false, say it didn't run and give `error`. Never add a tag or a number that isn't in the result.
