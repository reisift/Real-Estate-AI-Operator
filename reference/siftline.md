# SiftLine

Developer guide: https://developers.datasift.ai/guides/tasks-and-siftline

Published routes cover boards and cards. Board detail on this account does **not** include columns. Column list, create, rename, reorder, and delete answered on the Open API key on 2026-12-22. Those column routes are not in the published catalog. `api-call` stays on published routes. Named client methods call the captured column routes.

## Published

| Call | Path |
|---|---|
| List / create boards | `GET/POST /api/internal/siftline/board/` |
| Get / update a board | `GET/PUT/PATCH /api/internal/siftline/board/{uuid}/` |
| Cards in a column | `GET/POST /api/internal/siftline/board/column/{column_uuid}/card/` |
| One card | `GET/PUT/PATCH/DELETE .../card/{uuid}/` |
| Card timeline | `GET .../card/{uuid}/timeline/` |
| Bulk cards | `POST /api/internal/siftline/board/column/card-bulk/` |

Board delete is app-only. Moving a card is a card `PATCH` with the new `column`.

Board list row: `uuid`, `title`, `order`, `admin_permissions`, `read_permissions`, `write_permissions`, `created_by`.

## Columns (captured live)

| Call | Path | Body |
|---|---|---|
| List phases | `GET /api/internal/siftline/board/{board_uuid}/column/` | |
| Get one phase | `GET /api/internal/siftline/board/{board_uuid}/column/{uuid}/` | |
| Create phase | `POST /api/internal/siftline/board/{board_uuid}/column/` | `{"title","order"}` |
| Rename / reorder | `PATCH /api/internal/siftline/board/{board_uuid}/column/{uuid}/` | `{"title"}` and/or `{"order"}` |
| Delete phase | `DELETE /api/internal/siftline/board/{board_uuid}/column/{uuid}/` | empty column |

Column row: `uuid`, `title`, `order`.

`GET /api/internal/siftline/board/column/{uuid}/` is not a column detail route. Cards live there.

## Client actions

Reads: `siftline`, `column-cards`, `card-history`.

Writes (preview on shared access; Quinn `siftline` skill can commit): `create-board`, `update-board`, `create-column`, `update-column`, `delete-column`, `add-card`, `move-card`, `remove-card`.

Delete needs the confirm code.
