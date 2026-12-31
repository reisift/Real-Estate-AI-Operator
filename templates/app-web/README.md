# Shared DataSift browser layout

All five apps ship the same React shell, navigation, brand assets, colors and layout styles. SiftEmail and SiftSMS also share the campaign screen. Their local channel.ts files select the channel. SiftDeep and SiftFTM supply queue and run views. SiftPhone supplies its own dialer controls and in-app navigation.

## Make a design change

1. Edit Shell.tsx, core.css or assets here. For both campaign screens edit campaigns/. Keep account settings, credentials and operations in each service.
2. Run `python scripts/sync_app_web.py` from the repo root to see drift. Review app-local edits before rewriting. Run `python scripts/sync_app_web.py --write` to update the copies, then run the check again. Include the copies in the same PR.
3. Run `npm ci` and `npm run build` in each affected app. Validate desktop and phone widths, connection failures, permissions and keyboard navigation. Run `python scripts/test_app_boundaries.py` from the repo root with the FastAPI app dependencies installed.
4. When adding an app, register its local web root in the sync script. Reuse the shell and keep app-specific views separate. Serve the compiled assets from the app backend. Keep each build self-contained so Fly never needs to copy the whole Operator repository.

The shared design carries no API keys, services or runtime state. Browser access is distinct from authorization to send. Campaign screens show simulations until real providers and approvals are separately reviewed.

## Record filters

The filters folder supplies the shared React picker and read-only FastAPI routes for SiftEmail, SiftSMS and SiftDeep. It follows SiftPhone's folder, preset and property selection pattern. Only an explicit dashboard action reads a preset. A preview has no authority to launch a job. The server key stays inside the app. Use a separate installation per account.

Use Previous presets and Next presets to switch pages without loading the entire catalog. A selected record page is separate from its preset page. The dashboard refresh timer never refreshes DataSift. The FastAPI readers pace outbound calls and pause on rate limits. This is local to one running process. When multiple apps share an account, leave room for other callers. There is no shared quota manager across installations.
