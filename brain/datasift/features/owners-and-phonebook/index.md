---
type: feature
see_when:
  - update owner
  - swap owner
  - merge owner
  - multiple owners
  - owner record
  - phonebook
  - contacts
  - owner on file
  - secondary owner
---
# Owners and Phonebook

Map: [[datasift/features/index]]

Properties and owners are separate. One owner can have many properties, and a deed can have more than one owner.

## Which one do I use?
| What happened | Use |
|---|---|
| Same person, wrong name or address | **Update Owner** |
| The property belongs to someone else now | **Swap Owner** |
| Two records are the same person | **Merge Owners** |

Where you start matters. Swap from the **property** page moves one property. Swap from the **owner** page lets you choose several.

The property is already in the account? Open [[datasift/features/owners-and-phonebook/owner-already-on-the-property]] and answer from that page before you pick update, swap, or merge.

The **Phonebook** holds people who aren't sellers: buyers, agents, lenders, contractors.

## Good to know
- Owners with several properties are worth a filter of their own. One conversation can be about more than one house.
- A second owner on the deed is shown for information and can't be edited. Mail still goes to Owner 1. The names to compare are on [[datasift/features/owners-and-phonebook/owner-already-on-the-property]].

## For the AI team
Call `owner-current` before any owner write on a property already in the account. It does not hit its own route. It reads the property and compares Owner 1 plus the other deed names. `owner` is `GET /api/internal/owner/{uuid}/`. `update-owner` is `PATCH .../update/`. `add-phones` is `POST .../upsert-phones/`. There is no swap route and no merge route. When the result is `swap` or `modal`, say what the screen would ask and stop.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/owners-and-phonebook/filtering-owner-records|Filtering Owner Records]]
- [[datasift/features/owners-and-phonebook/how-to-find-owners-with-multiple-properties|How to Find Owners with Multiple Properties]]
- [[datasift/features/owners-and-phonebook/owner-records-overview|Owner Records Overview]]
- [[datasift/features/owners-and-phonebook/how-to-manually-add-an-owner|How to Manually Add an Owner]]
- [[datasift/features/owners-and-phonebook/how-to-update-owner-information|How to Update Owner Information]]
- [[datasift/features/owners-and-phonebook/multiple-owners-see-everyone-on-deed-for-a-property|Multiple Owners: See Everyone on Deed for a Property]]
- [[datasift/features/owners-and-phonebook/adding-contacts-in-datasift|Adding Contacts in DataSift]]
- [[datasift/features/owners-and-phonebook/phonebook-overview|Phonebook Overview]]
<!-- end help articles -->
