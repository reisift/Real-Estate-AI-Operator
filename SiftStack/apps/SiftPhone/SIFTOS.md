# How SiftPhone fits into SiftOS (AI Operator)

SiftPhone gives a human caller a workspace for DataSift records, a dialer and a focused call list. SiftOS can help plan who to call and prepare talking points. The person at the phone decides when to dial and records what actually happened.

**Today** · This is a standalone browser phone with its own DataSift and Twilio connections. Operator has no published phone client or agent calling contract. A Discord request cannot place a call through this integration.

## Example · Work a disposition call list

1. The operator selects the [phone playbook](../../../playbooks/phone.md). Quinn verifies the named DataSift Records preset. Reed can prepare talking points using the approved skill and the known facts.
2. In SiftPhone, the caller opens **Filter Records**, pages through saved presets and applies one. Selecting a preset loads matching records. It does not dial them.
3. The caller verifies the record, callable number and restrictions. Focus mode presents the selected records one at a time. The human starts the call.
4. Review the outcome before any authorized note, status or task update. Operator should rely on the correct account, record and verified outcome. An attempted call is different from a conversation. Never infer consent to text or launch a campaign.

## Developer handoff

Follow [setup](SETUP.md). The current interface between the tools is the shared DataSift record and preset plus the human handoff. The browser's session routes serve the signed-in phone user. Keep the user's session, Twilio credentials and browser state inside SiftPhone.

Before adding agent access, document a scoped API in `API.md`, implement and test an app-local client, and place the reviewed copy in Operator's `clients/siftphone.py`. Start with read-only outcomes tied to the record, call ID, timestamp and actual result. The playbook owns the next decision.

**First check** · After installing dependencies, run `node --import tsx --test tests/presets.test.ts`. In demo mode, page forward and back in **Filter Records**. Verify the old choice clears and no call begins.
