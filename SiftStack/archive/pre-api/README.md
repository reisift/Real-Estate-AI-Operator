# Historical app implementations

These files preserve the previous outreach scripts, SiftDeep Express server and direct CRM helper for reference. They rely on old paths. Some contain real provider calls, campaign schedulers and write operations. Keep them out of active app builds, jobs, prompts and imports. Review any logic you reuse against current authentication, ownership and approval requirements. The archived SiftSMS `sms_agent/config.py` and `sms_agent/crm.py` sign in with `DATASIFT_API_KEY` only. Staff checkout and impersonation settings are not present.

The former SiftStack/src automation and its historical tests that import sms_agent or campaign scripts cannot use the new app folders as Python modules. Do not redirect them to this archive. Retire any such scheduled jobs before cutover. Use [the active interfaces](../../apps/START_HERE.md) for new work.
