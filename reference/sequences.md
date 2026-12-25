# Sequences

Sequences are not in the published OpenAPI spec. The Open API key listed, created, updated, and deleted them on 2026-12-22. `api-call` cannot see these routes. Named client methods can.

Default Build recipes: `datasift-agents/account-builds/default-build/DEFAULT_BUILD.md` and `apply_default_updates.py`. Live payloads below are what this account actually stores.

## Routes

| Call | Path |
|---|---|
| List / create folders | `GET/POST /api/internal/sequence-folder/` |
| One folder | `GET/DELETE /api/internal/sequence-folder/{uuid}/` |
| List / create sequences | `GET/POST /api/internal/sequence/` |
| One sequence | `GET/PATCH/DELETE /api/internal/sequence/{uuid}/` |

Create folder: `{"title"}`.

Create sequence:

```json
{"title":"[NEW] Hot Lead","trigger":"card.moved","conditions":[...],"actions":[...],"folder":"<folder uuid>","is_active":false}
```

List/detail keys: `created`, `uuid`, `title`, `is_active`, `trigger`, `conditions`, `actions`, `runs`, `created_by`, `account_uuid`, `folder` (`uuid`, `title`).

`PATCH` can send `is_active`, `title`, `actions`, `conditions`, `folder`.

Our client always creates a sequence with `is_active: false`. Turning one on is a `PATCH` with `is_active: true` and nothing else, previewed with what the sequence does right now and approved on its own. If someone edits the sequence between the preview and the yes, nothing is sent and the new preview is shown.

## Triggers on this account

| Trigger | Builder name | Seen |
|---|---|---|
| `card.moved` | SiftLine Card Moved | 22 |
| `task.completed` | Task Completed | 11 |
| `property.status.updated` | Property Status Change | 1 |
| `property.tags.added` | Property Tags Added | 1 |

Builder names also listed in SiftStack, not used on this account: `property.assigned`, `property.tags.removed`, `property.lists.added`, `property.lists.removed`, `task.created`, `card.created`.

## Conditions on this account

**Card moved** (`from_to`):

```json
{"condition":"from_to","payload":{"meta":{"boards":["<board uuid>","<board uuid>"]},"field":"column","label":"card.moved","resource":false,"updated_to":"<column uuid>"}}
```

**Task completed** (`equals_to`):

```json
{"condition":"equals_to","payload":{"field":"title","label":"task.is","value":"Send Contract","resource":true}}
```

**Status changed** (`from_to`):

```json
{"condition":"from_to","payload":{"field":"status","label":"property.status.updated","updated_to":"new_lead"}}
```

**Tag added** (`has_all`):

```json
{"condition":"has_all","payload":{"field":"tags_uuid","label":"property.tags.added","values":["<tag uuid>"],"resource":false}}
```

## Actions on this account

**Create task from preset**

```json
{"action":"create-task-by-preset","payload":{"label":"tasks.create","task_preset":"<preset uuid>","timezone":"America/New_York","assign_to_property":true,"assign_to_property_assignee":false}}
```

Live rows also store `end_of_day`. Create works without it.

**Clear property tasks**

```json
{"action":"property-tasks-delete-all","payload":{"label":"property.tasks.delete_all"}}
```

Default Build's apply script used `card.task.property.tasks.delete_all`. Live sequences store `property.tasks.delete_all`.

**Set card property status**

```json
{"action":"set-field-value","payload":{"field":"prop.status","label":"card.property.status.update","value":"Hot Lead"}}
```

**Unassign card property**

```json
{"action":"set-field-value","payload":{"field":"prop.assigned_to","label":"card.property.assign","value":null}}
```

**Assign on status change** (Call New Lead)

```json
{"action":"set-field-value","payload":{"field":"assigned_to","label":"property.assign","value":"<user uuid>"}}
```

**Create card**

```json
{"action":"create-siftline-card","payload":{"label":"property.card.create","values":{"board":"<board uuid>","column":"<column uuid>"}}}
```

**Move card**

```json
{"action":"move-siftline-card","payload":{"label":"card.move","values":{"to":{"board":"<uuid>","column":"<uuid>"},"from":{"board":"<uuid>"}}}}
```

**Remove card**

```json
{"action":"delete-siftline-cards","payload":{"label":"card.delete","values":{}}}
```

The skill resolves board, column, task-preset, tag, and list titles to uuids before preview.

## Client actions

Reads: `sequence-folders`, `sequences`, `sequence`, `sequence-catalog`.

Writes: `create-sequence-folder`, `create-sequence`, `update-sequence`, `delete-sequence`.
