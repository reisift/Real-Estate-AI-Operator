# Business setup · customer template

Keep this worksheet private. Replace placeholders with a customer's choices. It is a plan for the operator, with no permissions or automatic execution.

- Business outcome, company, owner, time zone and reporting window
- Enabled playbooks in order, named agent roles and verified clients
- For each step, record the source preset ID and criteria, exclusions, limit, budget, required approval, expected receipt, fallback and exit condition
- For each handoff, identify the account, record IDs, prior job ID, result and allowed next action
- For every external write, designate one writer and check the receipt before retrying

Example strategy for later integration

1. First to Market collects approved filings. Verify account intake before counting any records.
2. Quinn checks the named presets. Diggs handles only authorized gaps. A missing phone does not authorize a paid lookup.
3. Reed reads the approved ready-to-text preset. Follow the SMS playbook and existing skill structure. Return delivery and reply events for an authorized update.
4. The next preset reflects actual outcomes. Email or phone requires its own eligibility check and approval. No reply, timeout or uncertain result authorizes a fallback send.

Each playbook can run on its own. Skip disabled steps. If a prerequisite is unavailable, report exactly what is missing and stop the dependent step. Never copy credentials, account lists or customer data into this template.
