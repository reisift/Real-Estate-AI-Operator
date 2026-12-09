---
name: datasift-account
description: >
  Look at and build the operator's DataSift account with the API key. Custom
  fields, records filter presets, SiftMap filters, tasks, and the SiftLine
  board. Use when someone asks what custom fields exist, what is on a SiftLine
  board, what filter presets or map filters are saved, or to create one of
  those. Owned by Quinn. A create is shown first and is not sent until the
  operator says to commit.
---

# DataSift account

Quinn reads the account and builds in it. The helper is `clients/datasift_account.py`.
It uses `DATASIFT_API_KEY` only. No email, no password, no JWT.

Docs, re-check before a call that fails: https://developers.datasift.ai/
Raw spec: https://developers.datasift.ai/_bundle/apis/datasift.json?download
Shared rules: `reference/datasift-api.md`.

## What you can ask

| Ask | Action |
|-----|--------|
| What custom fields do we have? | `custom-fields` |
| What is on my SiftLine? | `siftline` |
| What filter presets are saved? | `filter-folders` then `filter-presets` |
| What SiftMap filters are saved? | `map-filters` |
| What tasks are open, and which records is this task on? | `tasks`, then the task uuid |
| Make a field, a folder, a preset, a map filter, or a task | the matching `create-*` action |

A create without commit returns the body and writes nothing. Send it only after the operator agrees, with commit true.

## Do not

- Log into DataSift.
- Invent a field, a column, or a filter the helper did not return.
- Create on a hunch. Read first, then build the one thing they named.
