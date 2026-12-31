# Add one county without changing the rest of SiftFTM

Start in this app folder. Run `python -m unittest test_new_county -v`. The test creates a temporary county and checks its Probate mapping and preview against a fake account. It needs no credentials, browser or Tennessee files.

1. Under `states/<state>/<county>/`, use consistent lowercase names. In `<county>_county.md`, record source URLs, permitted access, list names, date window, pagination, file format, stable filing ID and a way to verify totals.
2. Read [the shared lists](src/county_lists.md). For county-specific differences only, add `<county>_fields.md`. The heading must match the row's Lists value. See [the test](test_new_county.py) for a local board column and tag. Keep an empty file if shared definitions suffice.
3. Create one `<county>_<list>.py` per list. Follow the Okaloosa probate collector for the source side only. Resolve paths relative to the script. Keep browser state and credentials local. Use the download helpers in [keep.py](states/keep.py) only on that collector's scratch files. Avoid the older Knox join.
4. Map each unique filing into the [DataSift columns](src/columns.py). Preserve source and date. Validate property street, city, state, ZIP, county and list. Hold ambiguous records for review. A blocked site, incomplete page or missing column must be reported separately from zero matches.
5. After validating rows, call the shared save routine once. Put this in the county script, with commit off by default.

```python
from pathlib import Path
import sys

county = Path(__file__).resolve().parent
sys.path.insert(0, str(county.parents[2] / "src"))
from account_save import save_rows

def preview(rows):
    return save_rows(rows, county, commit=False)
```

6. Test with synthetic rows and a fake account first. A real preview still performs reads. Its counts reflect planned changes only. Before enabling any real commit, verify the exact target account and property for every match. The current lookup in `src/account_save.py` uses a street substring, which can match a different city or unit. Keep live writes off until ambiguous matches are handled. Require explicit approval for the final selection. The shared save path posts the run on commit. Verify the result and avoid a second post.

The existing server, Fly configuration and county scripts stay in place. This recipe does not establish that any county site is currently online.
