# Owner changes

DataSift keeps the property and the owner as two records. One owner can sit on many properties. The screen has three actions. The help article is [How to Update Owner Information](https://intercom.help/reisift/en/articles/17718800-how-to-update-owner-information), last updated 2026-10-28. A bulk CSV called Swap owners is a fourth path and does not do the same thing.

Swap and merge are not their own API routes. The screen looks the person up. A hit opens a modal that shows the current owner's numbers and the other owner's numbers, and you pick which numbers move.

The county pull does not call any of these yet. `src/account_save.py` looks the street up and, on a hit, adds the list, the tags, the note, and the fields. It leaves the owner alone. `clients/add_property.py` reads the deed names and reports which action applies. It does not change the owner.

## The three actions

| If | Action | What the screen does |
|---|---|---|
| Same person, wrong name or mailing | **Update Owner** | Edits that owner record. Phones, emails, and properties stay attached. A name change shows on every property that owner has. |
| The house belongs to someone else | **Swap Owner** | Moves the chosen properties to another owner. You pick which phones and emails move. The previous owner is not deleted. |
| Two records are the same person | **Merge Owners** | Combines both records. Phones, emails, and properties all land on the primary owner. Cannot be undone. |

Where you start changes the blast radius.

- **Update Owner** from the owner profile edits the shared record. A name change with no mailing change shows on every property, even if you opened one property. A mailing change started from a property page changes the mailing on that property only.
- **Swap Owner** from a property page moves that one property. Swap from the owner profile lists every property and you pick which ones move.
- **Merge Owners** always combines the two owner records, including every property on both.

Owner 2 and the other deed names are display only. The screen will not edit them, and mail still goes to Owner 1. They still count when an upload asks whether the owner on file is current. See below.

## What each one does to phones

- Update leaves phones and emails where they are.
- Swap moves only the phones and emails you select. The rest stay on the previous owner.
- Merge keeps the phones and emails from both records.

Message board posts, custom fields, and the activity log stay on the property.

## Update hits another owner's mailing

**Update Owner** changes that owner's name and mailing address. Phones stay where they are.

Before that write, look the new mailing up in the account. If it already belongs to a different owner, do not patch the owner. That collision is the modal:

- **Swap** points this property at the other owner. You can move some of the numbers across and leave the rest.
- **Merge** moves everything across: numbers, emails, and properties. It cannot be undone. Use it only when both records are the same person.

The help article names the same stop: "Owner with the same mailing address already exists," then Continue, then Swap or Merge. The screen also has "The selected mailing address is associated with a different owner name." That second name is nationwide data, not an owner already in the account.

`find_record` and property autocomplete match the property street. They do not answer "who already has this mailing." `GET /api/internal/owner/` lists owners with `limit` and `offset` and has no address query. The screen's lookup is not in the catalog. Until that call is known, a mailing change stops when we cannot prove the address is free.

## The CSV is a different Swap

Upload, Add data, **Swap owners of existing property** is the bulk file. It wants the property street, city, state, and zip, and the owner street, city, state, and zip. A row with no owner first and last name lands as incomplete.

That upload replaces the owner name and mailing. If the mailing changes, the previous phones come off the property. The old owner stays reachable from the activity log. It does not add the property to a list. It does not let you pick which phones move. That is the in-app Swap.

## What the API publishes

The catalog (`clients/datasift_catalog.json`) has no route named swap and no route named merge, because those choices happen in the modal after the mailing lookup.

| Call | Catalog name | What it is |
|---|---|---|
| `PATCH /api/internal/owner/{uuid}/` | Update owner | Name, company, address, phones, emails, deceased |
| `PATCH /api/internal/owner/{uuid}/update/` | Manual update update owner | `first_name`, `last_name`, `company`, `type_override`, `address`, `properties` |
| `PATCH /api/internal/property/{uuid}/` | Update property | Can carry an `owner` object |
| `POST /api/internal/owner/{uuid}/add-property/` | Add property owner property | Attach a property to an owner |

`Account.update_owner` calls `PATCH /api/internal/owner/{uuid}/update/`. That is the Update action. It does not open the modal. Sending a mailing that another owner already has is the bug the lookup is there to stop.

`PATCH /api/internal/property/{uuid}/` with a new `owner` is what the research writeback uses when it wants the property to point at someone else. After the call it reads the property again, because that patch might rename the owner who is already there or attach a different owner. The read is the only way to know which one happened. It does not show both owners' numbers, so it is not the modal.

## Every upload: is the owner on file current?

This is not a probate rule. Any upload that already has the address in the account asks the same question before it writes an owner: is the owner on that property still the person this row is about?

Read the property, not the autocomplete row. Autocomplete returns Owner 1's name. The property details also list the other people on the deed. SiftMap puts those on the record when the property is added, enriched, or auto-updated. The help article is [Multiple Owners](https://intercom.help/reisift/en/articles/16151804-multiple-owners-see-everyone-on-deed-for-a-property), last updated 2026-07-30. The API field is `secondary_owners`. There are up to four of them, so the names to compare are Owner 1 plus Owner 2, Owner 3, Owner 4, and Owner 5. They show on the property details. They have no phones and no mailing of their own. Outreach stays on Owner 1.

Compare the name on the row to all of those names, and compare the mailing on the row to Owner 1's mailing.

| What the row shows | What to do |
|---|---|
| Name matches Owner 1, mailing matches | Owner is current. Add the list, tags, note, and fields. Leave the owner. |
| Name matches Owner 1, mailing is different | Update, after the mailing lookup. If that mailing is already on another owner, stop. That is the swap-or-merge modal. |
| Name does not match Owner 1, mailing matches, and the name is Owner 2, 3, 4, or 5 | Owner is current. The row named someone already on the deed. Do not update, swap, or merge. Owner 1 keeps the mailing and the phones. |
| Name matches none of the five, or the mailing is a different person's | Owner may not be current. Look the mailing up. A hit on another owner is the modal. No hit, and the house now belongs to this person, is a swap from the property page. |

A same mailing and a different primary name is not, by itself, a new owner.

The decision is `decide` in `clients/owner_current.py`. Agents call `owner-current` on the DataSift account tool, which reads the property and does not write. SiftFTM has the same file in its own `clients/` folder. `add_property.py` calls it and does not rename the owner. A mailing change comes back as `lookup` until the caller passes `mailing_taken`. There is still no published route that finds an owner by mailing, so `lookup` means stop.

## Probate, as one case of that

The owner already on the record is the decedent. The petition names a personal representative who is a different person, and that person's mailing address is different. The PR is not on the deed as Owner 2, 3, 4, or 5.

That is **Swap Owner** from the property page, after the mailing lookup. If another owner already has the PR mailing, the modal is that owner: swap this house onto them and move only the numbers you mean to keep. If nobody has it, the swap creates the PR and this house moves. The decedent stays on any other property. The decedent's phones stay unless they are selected.

**Update Owner** would rewrite the decedent's name and mailing. A name change shows on every property that owner has.

**Merge Owners** only fits when the two records are the same person. A merge moves every number and every property and cannot be undone.
