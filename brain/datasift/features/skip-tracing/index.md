---
type: feature
see_when:
  - skip trace
  - skip tracing
  - skiptrace
  - skip traced
  - phone numbers for
---
# Skip tracing

Map: [[datasift/features/index]]

Skip tracing finds phone numbers and emails for an owner. On the Records page, select records and choose Send to > Skip Trace.

- **Expert and AI** plans include unlimited skip tracing. Professional and Business can pay for each match or add unlimited.
- Find records that need it with Skip Traced = No and Numbers = No.
- If no match is found, the credits come back. A match you already had still counts.
- Trace **clean** records first. A full name and mailing address find more numbers.
- If an owner has several properties, you aren't charged again for each one in the same run.

## Apply the 4 W’s to every provider

A record can come from SiftMap Obituary and travel through three tracing services. Keep the Obituary list. A trace adds history without replacing the original source.

| Verified provider | Property completion tag | Phone source tag |
|---|---|---|
| DataSift | REISift Skipped or the account's DataSift Skipped equivalent | DataSift |
| SmartSkip | SmartSkip Skipped | SmartSkip |
| DirectSkip | DirectSkip Skipped | DirectSkip |

For a new provider, map both labels before use. Keep phone labels separate from the score or dial priority. TrestleIQ validates numbers. Scoring alone never establishes who found a number.

**TrestleIQ Scored** is the property tag. Require at least one eligible number and a complete result for every required number. If a new number arrives later, check its tier even if the property already carries the tag.

Use exactly one current phone tag from the activity score. The defaults are **Dial First** (81–100), **Dial Second** (61–80), **Dial Third** (41–60), **Dial Fourth** (21–40) and **Drop** (0–20). A missing score stays pending. Drop is a priority label and never instructs deletion. On a verified rescore, replace only the prior tier. Keep source tags, relationships, DNC and dispositions. For example, a number returned by DataSift and SmartSkip with a score of 88 carries DataSift, SmartSkip and Dial First.

If two providers return the same phone, keep one phone with both source tags. Keep earlier tags and dispositions. Never label unrelated numbers, associates or unverified matches. Confirm all required subjects before marking a property complete. A verified search with zero hits is a completed search. A provider error, missing results or an ambiguous match stays open.

Check the activity and matched results, then verify the saved tags. Keep the run time and evidence in private account history. The playbook selects the next destination. For example, a verified trace may move the property to a second source or a scoring queue. No phone means there is nothing to score or call. Respect suppression throughout.

## Which phone tags were associated with results?

Compare exact source combinations as well as individual providers and dial tiers. A phone tagged DataSift, SmartSkip and Dial First that becomes Correct counts once overall and once in the DataSift + SmartSkip group. It appears in both provider views and in Dial First. Those views overlap. A later DirectSkip match or rescore cannot change the earlier result. Use verified event history or report unknown. A provider match alone never proves contact.

## When numbers run out
Try the numbers three to six times first. Then try a second source, then mail, then research relatives and heirs. Tag where each number came from so you learn which source is working.

Finding a number isn't permission to call it. Scrub against Do Not Call lists and follow the calling and texting laws where you and the owner live.

## For the AI team
`skip-trace` is `POST /api/internal/property/skip-trace/`. It spends credits, not property usage. Preview the spend and wait for a yes. Trace clean records first. Finding a number is not permission to call it.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/skip-tracing/skip-tracing-records-in-datasift|Skip Tracing Records in DataSift]]
- [[datasift/features/skip-tracing/changing-the-skip-tracing-status-manually-within-your-datasift-account|Changing The Skip Tracing Status Manually within your DataSift Account]]
- [[datasift/features/skip-tracing/filtering-saving-presets-for-skip-tracing|Filtering & Saving Presets for Skip Tracing]]
<!-- end help articles -->
