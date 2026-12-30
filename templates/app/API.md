# App API

The page is `https://<your-app>.fly.dev` after you name the Fly app. Localhost is only while the app is running on this computer. A `supabase.co` URL is not this API.

The agent key is created on the page, or set in `.env` as `<APP>_API_KEY`. Send it as `Authorization: Bearer <key>`. `Api-Key <key>` is also accepted.

Document every route an agent or a later DataSift agent will call. Include the JSON body, the success shape, and the error codes. Include webhook payloads if this app notifies anyone.

## Health

Only an explicit JSON object with boolean `ok: true` confirms success for `GET /api/health`. The sample CLI prints only the status or a safe error. It exits with a nonzero code on failure. The sample client expects this success field on each route. Adapt and test the response contract for any existing provider.

## Jobs and callbacks

Document what the app accepts, who can authorize it, how it identifies the account, how to check a job by ID, and how it deduplicates submissions and authenticated callbacks. For a send, distinguish preview, pending human action, acceptance, delivery, suppression, failure and unknown outcome. Reconcile an unknown outcome before retrying. A caller-supplied flag cannot prove approval.

## Agent routes

Replace this section with the real jobs. One heading per route. Keep a stable job id on anything that runs longer than a chat turn.
