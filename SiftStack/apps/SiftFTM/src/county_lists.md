# County lists

Every county uses this file. One section per list. A list names a tag, a message-board line, or a custom field only when that list needs it. Shared is on every list. `lists.py` `pack()` passes those three out for the list on the row. The group in DataSift has the same name as the list. Shared is not a group.

A county folder may add a `<county>_fields.md`. That file only holds a tag, a board line, or a field that is true of that county. The save reads this file first, then adds the county file on top. A tag or a field already named here is not created again.

A tag the row already carries is not added twice. A board line is posted only when that column has a value. The county script can still put a longer note on the row. That note is posted after the lines.

Core details are not here. Adding the property fills beds, baths, lot size, living sqft, year built, structure, estimated value, last sale, equity percentage, and the parcel id.

Tax auction date, foreclosure date, probate open date, and the personal representative go on the property. They are not custom fields. The board can still name them.

## Shared

Tags: Courthouse Data

Board:

| Line | Column |
|---|---|
| Filed | Date Added |
| Source | Source URL |

| Column | Field | Type |
|---|---|---|
| Notice Type | Notice Type | text |
| County | County | text |
| Source URL | Source URL | url |
| Date Added | Date Added | date |

## Liens

Tags: lien

Board:

| Line | Column |
|---|---|
| Active | Liens Active vs Total |
| Type | Lien Type |
| Outstanding | Outstanding Lien Amount |
| Tax owed | Tax Deliquent Value |
| Years | Tax Delinquent Year |

| Column | Field | Type |
|---|---|---|
| Tax Deliquent Value | Tax delinquency amount | money |
| Tax Delinquent Year | Years delinquency | number |
| Total Delinquency | Total Delinquency | money |
| Outstanding Lien Amount | Outstanding Lien Amount | money |
| Liens Active vs Total | Liens Active vs Total | text |
| Lien Type | Lien Type | text |
| Debt vs Equity Pct | Debt vs Equity Pct | number |

## Tax Sale

Tags: tax_sale

Board:

| Line | Column |
|---|---|
| Auction | Tax Auction Date |
| Tax owed | Tax Deliquent Value |
| Years | Tax Delinquent Year |

| Column | Field | Type |
|---|---|---|
| Tax Deliquent Value | Tax delinquency amount | money |
| Tax Delinquent Year | Years delinquency | number |
| Total Delinquency | Total Delinquency | money |

## Condemned

Tags: code_violation

Board:

| Line | Column |
|---|---|
| Tax owed | Tax Deliquent Value |
| Years | Tax Delinquent Year |

| Column | Field | Type |
|---|---|---|
| Tax Deliquent Value | Tax delinquency amount | money |
| Tax Delinquent Year | Years delinquency | number |
| Total Delinquency | Total Delinquency | money |

## Probate

Tags: probate

Board:

| Line | Column |
|---|---|
| Deceased | Decedent Name |
| Opened | Probate Open Date |
| Representative | Personal Representative |

| Column | Field | Type |
|---|---|---|
| Decedent Name | Decedent Name | text |

## Code Violation

Tags: code_violation

## Substitute Trustee

Tags: substitute_trustee

## Public Sale

Tags: public_sale

## Court Order

Tags: order

## Eviction

Tags: eviction

## Trustee Deed

Tags: trustee_deed

## Foreclosure

Tags: foreclosure

Board:

| Line | Column |
|---|---|
| Opened | Foreclosure Date |
