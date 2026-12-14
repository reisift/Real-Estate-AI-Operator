# Okaloosa County, Florida

What this county's sites actually do. Append a fact when a pull teaches one. Do not paste a petition, a name from a case, or a download. Rules that are true for every county stay in [`../../../../../../guides/COUNTY_EDGE_CASES.md`](../../../../../../guides/COUNTY_EDGE_CASES.md).

## Sites

- Court search is ClerkQuest: https://clerkapps.okaloosaclerk.com/ClerkQuest/
- The old Benchmark search (`benchmarkweb2`) returned 503. It is not the pull.
- The property appraiser named in the old training manual is https://qpublic.schneidercorp.com/ . That site was not re-checked in this build. Official records (deeds) are a different site and are not this pull.

## Case numbers

- The form the site asks for is year, case type, six digits, location letter. A probate looks like `2026-CP-001709-F`.
- `CP` is probate. `CA` is civil. A civil number from the same year is not this pull.
- Search the number as printed. Click the result in that same session. A case-detail URL built by hand fails.
- A file number from another clerk, such as `26-006338-ES`, is not an Okaloosa probate number. In December 2026 the probate sequence was around `2026-CP-001700`. Do not rewrite a foreign file number into the `2026-CP-` shape and treat a miss as this county.
- The case-type select is `#ct`. It is often `display: none`. The date fields `#DateFrom` and `#DateTo` are the visible form. The case-number field is `#caseNumber`.
- Deal types on that select: 279 formal administration, 360 summary administration over $1,000, 356 summary administration under $1,000. A summary under $1,000 can still name a house.
- Leave out caveat, curatorship, disposition without administration, trusts, and foreign wills.

## Documents

- Logged out, case documents do not open. Logged in, a row with a document link opens.
- The link is an anchor to `/ClerkQuest/DocView/Doc` with a query string. Fetch it with the browser's own request so the cookies travel. The same path with no query is a 404. Do not store that query.
- The lock is a docket row that cannot be clicked, with an email checkbox. A class that also sits on the color key and on public files is not the lock.
- The results table can draw the same row twice. Keep the one that can be clicked.
- Open a petition for administration, including summary administration. Leave the other petitions closed. A homestead petition names the residence. It is not the asset list by itself.
- One docket line can name two papers in the same image. Open it when one of them is the administration petition.
- A death certificate on the docket is the flag only. Do not download it.
- Login is email, password, and a Cloudflare Turnstile widget. Headless Chrome does not clear that widget. 2Captcha solves it on the same IP the browser is using. The widget's public sitekey on the login page is `0x4AAAAAACyweVrJReuUhwJf`.
- A locked administration petition is requested from that row's checkbox, then the VOR Submit button. Two email fields exist. The one already filled is disabled. A finished submit has not been confirmed yet.

## Proxy

- The public search and a logged-in docket both opened from this computer with no proxy. The app still sends a pull through the proxy by default.
- The Apify group named RESIDENTIAL had no addresses on this plan. The pull used BUYPROXIES94952. A session id cannot contain a hyphen.
