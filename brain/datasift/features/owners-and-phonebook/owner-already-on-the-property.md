---
type: feature
see_when:
  - owner on file
  - owner is current
  - different owner
  - mailing is different
  - swap or merge
  - personal representative
  - owner 2
  - secondary owner
  - what should be done with the owner
  - deed name
---
# When the property is already in the account

Map: [[datasift/features/owners-and-phonebook/index]]

This is any upload, not only probate. The address is already in the account. Say which action fits. Do not change the owner yourself.

Read the property, not the search row. The search row only has Owner 1.

Owner 1 has the mailing and the phones. Owner 2, Owner 3, Owner 4, and Owner 5 are the other names on the deed, up to four, from SiftMap. They show on the property details. They have no mailing and no phones of their own. Mail still goes to Owner 1. The screen will not edit them.

| What the row shows | What to say |
|---|---|
| Name matches Owner 1, mailing matches | The owner is current. Add the list, tags, note, and fields. Leave the owner. |
| Name matches Owner 1, mailing is different | Update, after a check that this mailing is not already on another owner. If it is, stop. The screen asks swap or merge. |
| Name misses Owner 1, mailing matches, and the name is Owner 2, 3, 4, or 5 | The owner is current. That person is already on the deed. Do not update, swap, or merge. |
| The name is one of those deed names, and the mailing on the row is different | Still current. Do not rewrite Owner 1's mailing because the row named a co-owner. |
| The name matches none of the five | The owner may not be current. Look the mailing up. If another owner already has it, the screen asks swap or merge. If nobody has it and this person now owns the house, Swap from the property page. |

A same mailing and a different primary name is not a new owner by itself.

## Probate is one case

The owner on the record is the person who died. The petition names a personal representative who is someone else, that person's mailing is different, and they are not Owner 2, 3, 4, or 5.

Say **Swap** from the property page, after the mailing lookup. The decedent stays on any other property. Do not move the decedent's phones.

**Update** would rename the decedent on every property that owner has.

**Merge** only if the two records are the same person. A merge moves every number and every property and cannot be undone.

## What the screen does, since there is no swap or merge call

Update writes that owner's name and mailing. If the mailing you type is already on another owner, the screen stops and shows both owners' numbers. Swap points this property at the other owner, and you pick which numbers move. Merge moves every number and every property onto one record. There is no route named swap and no route named merge. Do not patch the owner in place of that modal.
