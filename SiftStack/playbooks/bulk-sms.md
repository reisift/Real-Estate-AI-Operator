# Bulk SMS

Text a pile of records you already have. Older stacked data, not the fresh county notice.

The strategy is one records-page filter preset. The records in it are the ones you text. A person approves the send. The SMS app is what sends. It is not built into the class yet.

| Piece | What it does |
|---|---|
| Skill `sift-market-research` | Atlas. Which market, and whether this pile is worth texting |
| The preset | Holds the records. Same plug as every other strategy |
| Skip trace | Run it on the preset when the rows have no numbers |
| App `sms` | The send, after a person approves it |

Point this playbook at a preset. Point first-to-market at a different one. The skills are the same either way.
