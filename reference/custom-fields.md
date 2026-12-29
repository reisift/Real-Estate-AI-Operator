# Custom fields

Developer guide: https://developers.datasift.ai/guides/custom-fields

Definitions are account-wide. Values live on the record.

## Definitions

| Call | Path |
|---|---|
| List / create groups | `GET/POST /api/internal/custom-fields/group/` |
| Get / update a group | `GET/PATCH /api/internal/custom-fields/group/{id}/` |
| List / create fields | `GET/POST /api/internal/custom-fields/` |
| Get / update a field | `GET/PATCH /api/internal/custom-fields/{id}/` |
| List / add options | `GET/POST /api/internal/custom-fields/{field_id}/option/` |
| One option | `GET/PATCH/DELETE /api/internal/custom-fields/{field_id}/option/{id}/` |

Create group: `{"entity_type":"property","label","is_active":true}`. Optional `description`, `position`.

Create field requires `label`, `field_type`, `entity_type` (`property`). Optional: `group_id`, `required`, `position`, `placeholder`, `is_active`, `options` (`[{"label"}]` for select types).

Field types, proven live 2026-12-22: `text` (multi-line), `text_input` (single line), `url`, `boolean`, `number`, `phone`, `money`, `date`, `select`, `multiselect`.

Group list uses numeric `id` plus `uuid`. Field create wants `group_id` as that numeric id.

The published guide says field and group delete is app-only. The Open API key deleted a probe field and group on 2026-12-22. Chat skills do not delete definitions. Turn a field or group off with `PATCH` `is_active: false` if a hide is needed.

## Record values

| Call | Path |
|---|---|
| Read values | `GET /api/internal/property/{uuid}/custom-field/` |
| Write values | `PATCH /api/internal/property/{uuid}/custom-field/update-values/` |

## Client actions

Reads: `custom-fields`, `custom-field-groups`, `record-fields`.

Writes: `create-custom-field-group`, `update-custom-field-group`, `create-custom-field`, `update-custom-field`, `add-field-option`.
