# Bulk SMS

Text a pile of records you already have. Older stacked data, not the fresh county notice.

The marketing agent runs this. The schedule is that agent's. The records sit in one filter preset. A person approves the send. The app is SiftSMS. A campaign goes through Smarter Contact. One text goes through Twilio, with smrtPhone optional.

| Piece | What it does |
|---|---|
| Skill `sift-market-research` | Atlas. Which market, and whether this pile is worth texting |
| The preset | Holds the records. The agent picks it. The app does not |
| Skip trace | Run it on the preset when the rows have no numbers |
| The texting app | Executes the send the playbook named, after a person approves it |

Point this playbook at a preset. Point first-to-market at a different one. The skills and the apps stay the same either way.
