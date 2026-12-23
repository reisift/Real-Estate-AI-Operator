# Statuses

Developer guide: https://developers.datasift.ai/guides/properties

The published list is **global status buckets**, not the property status dropdown.

## Published

| Call | Path |
|---|---|
| List global buckets | `GET /api/internal/global-status/` |
| One bucket | `GET /api/internal/global-status/{uuid}/` |
| Map statuses into a bucket | `PUT/PATCH /api/internal/global-status/{uuid}/` body `statuses`, `hotness` |
| Set a record's status | `POST /api/internal/property/{uuid}/status/` |

Global bucket titles on this account: `new_lead`, `unqualified_lead`, `qualified_lead`, `not_interested`, `lost_deal`, `ghosting_lead`, `dead_lead`. Each row has `statuses`, the property-status titles that count in that bucket.

There is no published POST for a new property status.

## Property statuses (captured live)

These three lists returned the same 27 rows on 2026-12-22:

- `GET /api/internal/custom-status/`
- `GET /api/internal/properties/status/`
- `GET /api/internal/status/`

Row: `uuid`, `title`, `color`, `is_active`, `created_by`, `order`.

| Call | Path | Body |
|---|---|---|
| Create | `POST /api/internal/custom-status/` | `{"title","color","is_active"}` |
| Get | `GET /api/internal/custom-status/{uuid}/` | |
| Rename, recolor, on/off | `PATCH /api/internal/custom-status/{uuid}/` | `title`, `color`, `is_active` |
| Delete | `DELETE /api/internal/custom-status/{uuid}/` | |

Turning a status off, or deleting it, removes it from every property that has it. Move those records first. Chat treats turn-off and delete as confirm writes.

Client `statuses` still reads global buckets. `property-statuses` reads the dropdown. Writes: `create-status`, `update-status`, `delete-status`.
