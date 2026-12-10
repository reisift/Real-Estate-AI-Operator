# DataSift (shared course brain)

The map is [[index]]. Follow its links. Do not treat an empty interview page as the answer when a page here already has the fact.

## Two shelves
- **Always loaded:** the pages in this folder. Product framing, voice, Tyler and Ty, operator values, the Bootcamp, the in-person event, lead management, [[datasift/acquisitions|acquisitions]], glossary, older courses.
- **Opened when needed:** [[datasift/features/index]] has a folder for each DataSift feature, with the help articles that go with it. [[datasift/case-studies/index]] has customer stories. Agents find these with brain_search and open them with brain_read.

The second shelf is about 180 pages. Sending it with every message would be slow and expensive, so only the two maps are always loaded.

Core agent behavior (not this folder): [[soul]] and [[anti-ai-style]]. Identity until the interview is filled: [[datasift/people]].

## Adding to it
Everything here can be read by customers, so write it for them. Public facts only. No employee details, unreleased features, internal numbers, or customer information that isn't already public. Link the source. Results people report belong to them, so say they aren't typical or promised.

To refresh the help articles: `python scripts/update_help_center.py`. It rewrites the articles and leaves the feature pages alone. Do not edit an article by hand.

To refresh the customer stories: `python scripts/update_case_studies.py`. Read what changed before you commit it. Anything we leave out or reword is listed at the top of that script, so change it there and not in the page.

Do not invent metrics or endpoints that are not written here.
