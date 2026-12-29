---
name: dream-100
description: Rank the largest opportunities already in a DataSift account and attach the top rows to a Dream 100 list. Atlas can run it. Catalog only until it is ported and A/B tested.
---

# Dream 100

Ranks records the account already has and writes a workbook. Pull and build are read-only. Attach is the only write, and it stays dry until `--commit`.

```bash
python skills/market-analysis/dream-100/scripts/dream100.py --phase pull
python skills/market-analysis/dream-100/scripts/dream100.py --phase build
python skills/market-analysis/dream-100/scripts/dream100.py --phase attach
```

`dream100_dp.py` is the deep pass on the top of that list. It lives in this folder. It is not a second product.
