---
type: feature
see_when:
  - open api
  - api key
  - webhook
  - webhooks
  - developer
  - mcp
---
# Open API and webhooks

Map: [[datasift/features/index]]

The Open API lets software read and change your DataSift account. It's how the four employees on this team see your records. **Webhooks** go the other way: DataSift tells another tool when something happens.

- Make a key in Settings > Integrations > Open API. Name it for what will use it.
- A key is a password. Keep it in `.env`, never in chat, and replace it if it gets out.
- Requests for property data use your property usage. See [[datasift/features/credits-and-usage/index]].
- Developer docs: https://developers.datasift.ai

## Start small
Ask for a number you can check, such as how many records are in the account. If it matches the app, the connection works. Then let the agents read. Let them write after you trust what they read.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/open-api/open-api-integration|Open API Integration]]
- [[datasift/features/open-api/webhooks|Webhooks]]
<!-- end help articles -->
