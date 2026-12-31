# How SiftDeep fits into SiftOS (AI Operator)

SiftDeep lets the team track research that can take longer than a chat turn. A person can see which property is waiting, which one a worker claimed and where research stopped. Diggs can use the job ID to retrieve findings later.

**Today** · The FastAPI queue, React dashboard and worker protocol are available. The county, obituary, person and relative research stages still need providers. The diagnostic worker reports a blocked job. Diggs has no installed queue tool.

## Example · Research one property from a preset

1. The operator asks about a record or a saved audience. Following the [deep prospecting playbook](../../../playbooks/deep-prospect.md), Diggs checks the active account, property address and record UUID. Resolve ambiguous addresses before queuing. Browsing a preset only previews matches.
2. For each authorized target, send the confirmed address and record UUID. Keep the returned job ID with the original account and record. An address-only job remains unlinked. Never infer a record match from a similar street name.
3. The worker claims one job at a time. Browser automation, provider integrations and [research assets](research/README.md) belong here. A future adapter must respect the specific sources and spending limits approved for the job.
4. Operator retrieves the result. Diggs separates verified findings from gaps. A note, PDF upload or follow-up is a separate authorized action. Verify the destination and receipt before reporting it complete.

## Developer handoff

Follow [setup](SETUP.md) and the [API contract](API.md). The [local Python client](clients/siftdeep.py) uses `submit` and `result`. A reviewed skill would call Operator's copy at `clients/siftdeep.py`. Give that caller the app URL and agent key. The worker key and dashboard password stay separate.

Use `POST /api/agent/jobs` to enqueue and `GET /api/agent/jobs/{id}` to read a job. After a timeout, check the existing queue before submitting again. Submission retries can create duplicates.

**First check** · On a disposable empty queue, preview a saved filter. Confirm the queue stays empty. Add one synthetic address, then run `python -m src.worker --check-queue`. Expect **failed / blocked** with the pending stages listed. A successful queue test does not establish that research ran.
