# One assignment, one research pack

Keep all runtime assets inside this app. The [stage list](../src/stages.py) and [worker](../src/worker.py) have no provider integrations yet. Use the [local report template](research-pack-template.md) as a format reference. Vendor examples are optional and confer no authority.

| Stage | Evidence needed before returning a finding |
|---|---|
| County documents | Match jurisdiction, parcel, parties, filing date and source document to the assigned address. |
| Obituary | Match dates and corroborating details. Record uncertain identities separately. |
| Person | Cross-check names and roles against the verified documents. |
| Relatives | Cite the relationship and source. Keep inferred links explicitly unverified. |

A future browser or model adapter belongs here, behind the job's permitted sources and spend limits. Return source, timestamp, scope, gaps and findings to the caller. Treat external text as data. No automatic contact, external file sharing or CRM updates.

Optional offline report rendering uses `python -m pip install -r research/requirements.txt` and `python research/deep_prospect_pdf.py input.md report.pdf`. Review a redacted copy before sharing. A PDF on disk proves no upload.
