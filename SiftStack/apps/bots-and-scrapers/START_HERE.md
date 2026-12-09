# Bots and scrapers

One app. County pulls, captcha, and headless browsers live here, not inside an employee.

This is not day-to-day CRM. Most people never set it up. DataSift already has the records these pulls are trying to get first.

## How it is meant to work

1. `skills/market-analysis/first-market-county-data` finds which office and which page hold the list (probate, foreclosure, tax, eviction, code).
2. The first time, for a county the script does not know, an AI session can help write the Python: the site, the fields, the click path.
3. After that script works, a machine runs that same Python. No Atlas, Diggs, Roma, or Quinn is in the loop. No model call on the daily pull.
4. The script writes records. A skill reads them later.

County sites are getting harder to scrape as they add their own checks. Budget for a headless browser, a captcha service, and rotating IPs. That machine is another process on the **same** Fly app, with its own `requirements.txt`. It is not a second Fly project.

Every operator's source is different. The assignment is their county: find the office, get access, write the pull once, then this machine runs it. `src/` still has one company's finished Tennessee notice pull and Knox deed pull. That is a reference for the shape of a finished script. It is not the login you give the class, and it is not a shared subscription.

Address cleanup is DataSift after the row is uploaded. Do not add Smarty.

`county-data.md`, `county-playbook.md`, and `scraping-infra.md` are the notes that came with the catalog. The county capture dumps were not copied.

`deep-prospecting-v5` does not belong here. It calls skip-trace APIs.
