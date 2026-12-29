# Email

Email a pile of records you already have.

The strategy is one records-page filter preset. The records in it are the ones you email. A person approves each send. Gmail is the one-off send. A campaign is SiftEmail (`apps/SiftEmail`, Instantly). That app is not cleaned up yet.

| Piece | What it does |
|---|---|
| Skill `sift-market-research` | Atlas. Which market is worth emailing |
| The preset | Holds the records |
| Skip trace | Run it when you need a number and do not have one. Email still needs an address on the record |
| Gmail | One approved email. The activity log is where it should land once that write exists |

Same skills as bulk SMS. Different preset, different send.
