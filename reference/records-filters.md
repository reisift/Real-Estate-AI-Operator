# Records filter reference

These keys filter properties **already in the account**: uploaded, or added from SiftMap. They are not SiftMap keys and not Sold Properties keys.

The Records page search is `POST /api/internal/property/` with the GET override (the client) or `POST /api/internal/property/columns/` (the web app). Filters go in `query.must`. Exclude puts the same keys in `query.must.must_not`.

Read this page with `record-filter-keys` before building a Records filter. A misspelled key is ignored and the count comes back too high.

## Folders

Records Filter Records → Filter Presets keeps presets in folders. Folder titles are the names. Match them case-insensitively. Use ASCII in a new title. An em dash is stripped on save.

Create in the app: Filter Records → View Presets → Create New Folder. Name it, leave Who can access on Everybody, Create Folder.

API, captured live 2026-12-22 from that form:

| What | Call |
|---|---|
| List folders | `GET /api/internal/filter-preset-folder/?type=properties&limit=999&ordering=title` |
| Create folder | `POST /api/internal/filter-preset-folder/` body `{"title":"<name>","type":"properties","permissions":[]}` |
| Presets in a folder | `GET /api/internal/filter-preset-folder/{uuid}/filter-preset/?type=properties` |
| Save a preset | `POST /api/internal/filter-preset/` with the folder uuid |

`permissions: []` is Everybody. A filled list scopes the folder to those users or roles. Quinn's `create-folder` sends Everybody.

Default Build folders on a new account:

| Folder | What lives there |
|---|---|
| `0. My Tasks` | Overdue, due today, future tasks |
| `1. Lead Management` | Lead Management task and missing-task presets |
| `2. Acquisitions` | Offer and contract task presets |
| `3. Transactions` | Contract and title follow-ups |
| `4. QC Boards` | Board hygiene presets |
| `5. Rehash` | Dead, ghosting, not-interested rehash |
| `default` | Catch-all. Title is lowercase `default` |

`REISift Base Presets` (Stacked, Vacant, Ouchies, Equity) shows in the Filter Presets panel. The folder list API does not return it. Read `filter-folders` for the live titles on this account. Other folders, such as Daily Sprint or Hot Lists, exist only after someone created them.

## Which source

| Question | Source | Already-in-account flag |
|---|---|---|
| What is already in my account | Records (`record-count` / `records`) | The search is already the account |
| What is on SiftMap | SiftMap (`map-search`) | `in_my_account_mode`: `in` or `not_in` |
| Investor sales / list hit rate | Sold Properties | `in_my_records` |

Account absentee is `system-lists` or `any_system_lists`. SiftMap absentee is `absentee: true`. Sold Properties absentee is a distressor flag.

## Rules

- `all_` = AND. `any_` = OR.
- Exclude moves the ids into `must_not` and flips all/any (exclude on All Lists → `must_not.any_lists`).
- Ranges are `[min, max]`. A blank side is `null`, except Equity Percent which sends `""`.
- Most dates are `["YYYY-MM-DD","YYYY-MM-DD"]`. `uploaded`, `updated`, `created`, `owner_updated`, `last_offer` are full ISO timestamps.
- Location pickers (street, city, state, county, ZIP, neighborhood, structure type) send the stored text, not a uuid.
- Lists, tags, phone tags, statuses, boards, columns, and system lists need uuids. The client resolves titles.
- System lists use `any_system_lists` / `all_system_lists`. A system-list uuid on `any_lists` matches nothing.
- Structure Types wants the stored title, e.g. `Single Family Residential`, not `SFR`.
- Property ZIP is `any_zip5`. Owner/mailing ZIP is `any_zip5_mailing`.
- Call Attempts is `predictivecall_attempts`. Stories is `storeys`.
- Lead Temperature UI 1–3 remaps: 1→0, 3→4, 5→5.
- Custom fields are account-specific. Read `custom-fields` first, then key by field uuid. Never hardcode another account's field ids.

## Custom field buckets

| field_type | bucket | value |
|---|---|---|
| select, multiselect | `custom_fields.<field uuid>` | `[option uuid, …]` |
| number, money, date | `custom_fields_range.<field uuid>` | `[min, max]` or `[date, date]` |
| text, text_input | `custom_fields_partial_match.<field uuid>` | contains text |
| phone, url, other | `custom_fields.<field uuid>` | `[value, …]` |

## Blocks

| Section | Filter | Key | Example | Notes |
|---|---|---|---|---|
| General | All Custom Lists (AND) | `all_lists` | `{"all_lists":["<uuid>"]}` | UI key: lists. Value shape: uuid[]. Exclude puts the ids in must_not.any_lists. Verified live. Lookup: GET /api/internal/list/?offset=0&limit=5000&ordering=title |
| General | Any Custom Lists (OR) | `any_lists` | `{"any_lists":["<uuid>"]}` | UI key: any_lists. Value shape: uuid[]. Exclude → must_not.all_lists Lookup: GET /api/internal/list/?offset=0&limit=5000&ordering=title |
| General | All System Lists (AND) | `all_system_lists` | `{"all_system_lists":["<system-list-uuid>"]}` | UI key: system_lists. Value shape: uuid[]. Exclude → must_not.any_system_lists Lookup: GET /api/internal/system-list/?offset=0&limit=5000&ordering=title ; GET /api/internal/addon/siftmap_pro/ |
| General | Any System Lists (OR) | `any_system_lists` | `{"any_system_lists":["<system-list-uuid>"]}` | UI key: any_system_lists. Value shape: uuid[]. Exclude → must_not.all_system_lists |
| General | System List Stacking (Count) | `system_list_count` | `{"system_list_count":[1,null]}` | UI key: system_list_count. Value shape: [min,max]. Blank side becomes null |
| General | All Tags (AND) | `all_tags` | `{"all_tags":["<uuid>"]}` | UI key: tags. Value shape: uuid[]. Exclude → must_not.any_tags Lookup: None (tags served from cache) |
| General | Any Tags (OR) | `any_tags` | `{"any_tags":["<uuid>"]}` | UI key: any_tags. Value shape: uuid[]. Exclude → must_not.all_tags Lookup: None (tags served from cache) |
| General | Phone Tags | `all_phone_tags` | `{"all_phone_tags":["<phone-tag-uuid>"]}` | UI key: phone_tags. Value shape: uuid[]. Exclude → must_not.any_phone_tags Lookup: GET /api/internal/phone/tag/?offset=0&limit=5000&ordering=title |
| General | Phone Types | `any_phone_type` | `{"any_phone_type":["mobile"]}` | UI key: any_phone_type. Value shape: string[]. Lookup: GET /api/internal/phone/type/ |
| General | Phone Statuses | `any_phone_status` | `{"any_phone_status":["CORRECT"]}` | UI key: phoneStatuses. Value shape: {mode,entries}. Mode ANY = straight list. Mode ALL (default) inverts: must_not.any_phone_status = every other status, and adds must.phone:1 |
| General | Custom List Stacking (Count) | `list_count` | `{"list_count":[1,null]}` | UI key: list_count. Value shape: [min,max]. |
| General | Last Skip Trace Date | `last_skip_traced` | `{"last_skip_traced":["2026-11-19","2026-12-19"]}` | UI key: last_skip_traced. Value shape: [date,date]. Date-only strings |
| General | Upload Date | `uploaded` | `{"uploaded":["2026-12-01T05:00:00.000Z","2026-12-20T04:59:59.999Z"]}` | UI key: uploaded. Value shape: [iso,iso]. Full timestamps; end pushed to 23:59:59.999 local. Verified live. |
| General | Tag Count | `tag_count` | `{"tag_count":[1,null]}` | UI key: tag_count. Value shape: [min,max]. |
| General | Last Visual Distress Date | `last_visual_distress_date` | `{"last_visual_distress_date":["2026-11-19","2026-12-19"]}` | UI key: last_visual_distress_date. Value shape: [date,date]. |
| General | Params & Others | `absentee_type` | `{"absentee_type":"is"}` | UI key: absentee (+ owner_vacant, property_vacant, po_box, po_box_mailing, phone, phone_type, owner_type, dnc, opt_out, skiptraced, direct_mailed, deceased). Value shape: flag / enum. One block holding several toggles. Each one passes straight through under its own key; absentee switches to absentee_type when value is is/oos Lookup: GET /api/internal/phone/type/ |
| AI Filters | Off-Market Investor Score | `investor_score` | `{"investor_score":[1,null]}` | UI key: investor_score. Value shape: [min,max]. Needs the matching add-on; the panel checks /addon/<name>/ |
| AI Filters | On-Market Investor Score | `on_market_score` | `{"on_market_score":[1,null]}` | UI key: on_market_score. Value shape: [min,max]. Needs the matching add-on; the panel checks /addon/<name>/ |
| AI Filters | Realtor Score | `realtor_score` | `{"realtor_score":[1,null]}` | UI key: realtor_score. Value shape: [min,max]. Needs the matching add-on; the panel checks /addon/<name>/ |
| AI Filters | Visual Distress AI Score | `visual_distress_score` | `{"visual_distress_score":[1,null]}` | UI key: visual_distress_score. Value shape: [min,max]. Needs the matching add-on; the panel checks /addon/<name>/ |
| Task | Task Count | `tasks_total` | `{"tasks_total":[1,null]}` | UI key: taskCount. Value shape: [min,max,mode]. The third value picks tasks_total / tasks_incomplete / tasks_complete |
| Task | Task | `tasks` | `{"tasks":[{"title":"Follow up","due_date":[null,"<now>"],"is_completed":false}]}` | UI key: task. Value shape: object. Combined task match. Overdue = due_date [null, now] Lookup: GET /api/internal/account/user/?offset=0&limit=999 |
| Task | Task Name | `tasks` | `{"tasks":[{"title":"Follow up","is_completed":false}]}` | UI key: taskName. Value shape: string. |
| Task | Task Assigned To | `tasks` | `{"tasks":[{"any_assigned_to_user":["<uuid>"],"is_completed":false}]}` | UI key: taskAssignedTo. Value shape: [{uuid}]. Role ids go to any_assigned_to_role Lookup: GET /api/internal/account/user/?offset=0&limit=999 |
| Task | Task Status | `tasks` | `{"tasks":[{"due_date":[null,"<now>"],"is_completed":false}]}` | UI key: taskStatus. Value shape: {status,date}. due_today / overdue / to_do / due_date are all turned into a due_date range |
| Appointment | Appointment Count | `appointments_total` | `{"appointments_total":[1,null]}` | UI key: appointmentCount. Value shape: [min,max,mode]. Same as Task, with the appointments_* keys |
| Appointment | Appointment | `appointments` | `{"appointments":[{"title":"Walkthrough","end_time":[null,"<now>"],"is_completed":false}]}` | UI key: appointment. Value shape: object. Uses end_time in place of due_date Lookup: GET /api/internal/account/user/?offset=0&limit=999 |
| Appointment | Appointment Name | `appointments` | `{"appointments":[{"title":"Walkthrough","is_completed":false}]}` | UI key: appointmentName. Value shape: string. |
| Appointment | Appointment Assigned To | `appointments` | `{"appointments":[{"any_assigned_to_user":["<uuid>"],"is_completed":false}]}` | UI key: appointmentAssignedTo. Value shape: [{uuid}]. Lookup: GET /api/internal/account/user/?offset=0&limit=999 |
| Appointment | Appointment Status | `appointments` | `{"appointments":[{"end_time":[null,"<now>"],"is_completed":false}]}` | UI key: appointmentStatus. Value shape: {status,date}. |
| Appointment | Appointment Outcome | `appointments` | `{"appointments":[{"outcome_status":"<outcome>","is_completed":true}]}` | UI key: appointmentOutcome. Value shape: string. The only task/appointment filter that sets is_completed:true |
| Property | Property Street | `any_property_street` | `{"any_property_street":["Main St"]}` | UI key: any_property_street. Value shape: string[]. Sends the typed text value, not a uuid. Exclude → must_not.any_property_street Lookup: None (search fires as you type) |
| Property | Property City | `any_property_city` | `{"any_property_city":["Jacksonville"]}` | UI key: cities. Value shape: string[]. Sends the typed text value, not a uuid. Exclude → must_not.any_property_city Lookup: None (search fires as you type) |
| Property | Property State | `any_property_state` | `{"any_property_state":["FL"]}` | UI key: states. Value shape: string[]. Sends the typed text value, not a uuid. Exclude → must_not.any_property_state |
| Property | Property County | `any_county` | `{"any_county":["Duval"]}` | UI key: counties. Value shape: string[]. Sends the typed text value, not a uuid. Exclude → must_not.any_county Lookup: None (search fires as you type) |
| Property | Property ZIP Code | `any_zip5` | `{"any_zip5":["32218"]}` | UI key: zipcodes. Value shape: string[]. Sends the typed text value, not a uuid. Exclude → must_not.any_zip5 Lookup: None (search fires as you type) |
| Property | Property Neighborhood | `any_neighborhood` | `{"any_neighborhood":["Riverside"]}` | UI key: neighborhood. Value shape: string[]. Sends the typed text value, not a uuid. Exclude → must_not.any_neighborhood |
| Property | Property Status | `any_property_status` | `{"any_property_status":["<status-uuid>"]}` | UI key: propertyStatus. Value shape: uuid[]. |
| Property | Assignee (User) | `any_assigned_to` | `{"any_assigned_to":["<uuid>"]}` | UI key: assignedTo. Value shape: uuid[]. "Me" is resolved to your user uuid. The Assigned-to-me toggle sends assigned_to instead |
| Property | Last Vacant Date | `last_vacant` | `{"last_vacant":["2026-11-19","2026-12-19"]}` | UI key: last_vacant. Value shape: [date,date]. |
| Property | Lead Temperature | `hotness` | `{"hotness":[0,4]}` | UI key: hotness. Value shape: [min,max]. UI scale is remapped: 1→0, 3→4, 5→5 |
| Property | Last Unvacant | `last_unvacant` | `{"last_unvacant":["2026-11-19","2026-12-19"]}` | UI key: last_unvacant. Value shape: [date,date]. |
| Property | Last Updated Date | `updated` | `{"updated":["2026-11-19T05:00:00.000Z","2026-12-20T04:59:59.999Z"]}` | UI key: updated. Value shape: [iso,iso]. |
| Property | Last Updated By | `any_updated_by` | `{"any_updated_by":["<uuid>"]}` | UI key: any_updated_by. Value shape: uuid[]. Lookup: GET /api/internal/account/user/?offset=0&limit=999 |
| Property | Created Date | `created` | `{"created":["2026-11-19T05:00:00.000Z","2026-12-20T04:59:59.999Z"]}` | UI key: created. Value shape: [iso,iso]. |
| Property | Upload Activity | `uploads` | `{"uploads":["<upload-uuid>"]}` | UI key: uploads. Value shape: {uuid}. One upload at a time Lookup: GET /api/internal/activity/ |
| Property | Last Updated Field | `last_updated_by, last_updated_date` | `{"last_updated_by":[{"field":"record_status","options":["<uuid>"]}],"last_updated_date":[{"field":"record_status","options":["2026-11-19T05:00:00.000Z","2026-12-20T04:59:59.999Z"]}]}` | UI key: lastUpdatedFieldsV2. Value shape: [{fieldName,roleUser,sources,date}]. Splits into three arrays: last_updated_by, last_updated_source and last_updated_date Lookup: GET /api/internal/account/user/?offset=0&limit=999 |
| Owner | Owner Street | `any_mailing_street` | `{"any_mailing_street":["Main St"]}` | UI key: any_mailing_street. Value shape: string[]. Mailing-address version of the Property block Lookup: None (search fires as you type) |
| Owner | Owner City | `any_mailing_city` | `{"any_mailing_city":["Jacksonville"]}` | UI key: ownerCities. Value shape: string[]. Mailing-address version of the Property block Lookup: None (search fires as you type) |
| Owner | Owner State | `any_mailing_state` | `{"any_mailing_state":["FL"]}` | UI key: ownerStates. Value shape: string[]. Mailing-address version of the Property block |
| Owner | Owner County | `any_county_mailing` | `{"any_county_mailing":["Duval"]}` | UI key: ownerCounties. Value shape: string[]. Mailing-address version of the Property block Lookup: None (search fires as you type) |
| Owner | Owner ZIP Code | `any_zip5_mailing` | `{"any_zip5_mailing":["32218"]}` | UI key: ownerZipcodes. Value shape: string[]. Mailing-address version of the Property block |
| Owner | Phone Count | `phone_count` | `{"phone_count":[1,null]}` | UI key: phone_count. Value shape: [min,max]. |
| Owner | Email Count | `email_count` | `{"email_count":[1,null]}` | UI key: email_count. Value shape: [min,max]. |
| Owner | Last Updated Date (Owner) | `owner_updated` | `{"owner_updated":["2026-11-19T05:00:00.000Z","2026-12-20T04:59:59.999Z"]}` | UI key: owner_updated. Value shape: [iso,iso]. Same label as the Property block |
| Owner | Last Updated By (Owner) | `any_owner_updated_by` | `{"any_owner_updated_by":["<uuid>"]}` | UI key: any_owner_updated_by. Value shape: uuid[]. |
| Owner | Owner — Properties Owned | `properties_count` | `{"properties_count":[2,null]}` | UI key: ownerPropertiesOwned. Value shape: object. Spread straight into must |
| Owner | Last Updated Field (Owner) | `owner_last_updated_by, owner_last_updated_date` | `{"owner_last_updated_by":[{"field":"record_status","options":["<user-uuid>"]}]}` | UI key: ownerLastUpdatedFieldsV2. Same structure as the Property block, with the owner_ prefix |
| Owner | Exhausted Owners | `phone, must_not.any_phone_status` | `{"phone":1,"must_not":{"any_phone_status":["CORRECT","CORRECT_DNC","UNKNOWN"]}}` | UI key: _exhausted. Value shape: 0/1. UI-only key. It is translated into a phone-status rule and echoed in query._ui._exhausted |
| Owner | Multiple Owners | `multiple_owners` | `{"multiple_owners":1}` | UI key: multiple_owners. Value shape: 0/1. Passes straight through |
| Owner | Owners With No Mailing Address | `owner_no_mailing_address` | `{"owner_no_mailing_address":1}` | UI key: owner_no_mailing_address. Value shape: 0/1. Passes straight through |
| Offer | Offer Count | `offer_count` | `{"offer_count":[1,null]}` | UI key: offer_count. Value shape: [min,max]. |
| Offer | Offer Status | `any_offer_status` | `{"any_offer_status":["<offer-status>"]}` | UI key: offerStatus. Value shape: id[]. |
| Offer | Deal Post Contract Status | `any_deal_post_contract_status` | `{"any_deal_post_contract_status":["<deal-status>"]}` | UI key: dealStatus. Value shape: id[]. |
| Offer | Last Offer | `last_offer` | `{"last_offer":["2026-11-19T05:00:00.000Z","2026-12-20T04:59:59.999Z"]}` | UI key: last_offer. Value shape: [iso,iso]. |
| Marketing | Direct Mail Attempts | `directmail_attempts` | `{"directmail_attempts":[1,null]}` | UI key: directmail_attempts. Value shape: [min,max]. |
| Marketing | Call Attempts | `predictivecall_attempts` | `{"predictivecall_attempts":[1,null]}` | UI key: predictivecall_attempts. Value shape: [min,max]. Call Attempts use the predictivecall key |
| Marketing | RVM Attempts | `rvm_attempts` | `{"rvm_attempts":[1,null]}` | UI key: rvm_attempts. Value shape: [min,max]. |
| Marketing | SMS Attempts | `sms_attempts` | `{"sms_attempts":[1,null]}` | UI key: sms_attempts. Value shape: [min,max]. |
| Marketing | Direct Mail Attempts (Owner) | `owner_directmail_attempts` | `{"owner_directmail_attempts":[1,null]}` | UI key: owner_directmail_attempts. Value shape: [min,max]. |
| Marketing | Call Attempts (Owner) | `owner_predictivecall_attempts` | `{"owner_predictivecall_attempts":[1,null]}` | UI key: owner_predictivecall_attempts. Value shape: [min,max]. Call Attempts use the predictivecall key |
| Marketing | RVM Attempts (Owner) | `owner_rvm_attempts` | `{"owner_rvm_attempts":[1,null]}` | UI key: owner_rvm_attempts. Value shape: [min,max]. |
| Marketing | SMS Attempts (Owner) | `owner_sms_attempts` | `{"owner_sms_attempts":[1,null]}` | UI key: owner_sms_attempts. Value shape: [min,max]. |
| Marketing | Last Mail Status | `any_mail_campaign_situation` | `{"any_mail_campaign_situation":["<mail-status>"]}` | UI key: mailStatus. Value shape: id[]. Lookup: None (statuses served from cache) |
| Marketing | Direct Mail Campaign Status | `any_mail_campaign_status` | `{"any_mail_campaign_status":["<campaign-status>"]}` | UI key: campaignStatus. Value shape: id[]. Lookup: None (statuses served from cache) |
| Marketing | Direct Mail Campaign Name | `any_mail_campaigns` | `{"any_mail_campaigns":["<campaign-uuid>"]}` | UI key: campaignName. Value shape: uuid[]. Lookup: None (campaigns served from cache) |
| Marketing | Do Not Mail Ever (Property) | `do_not_mail_ever` | `{"do_not_mail_ever":true}` | UI key: propertyDoNotMailEver. Value shape: bool. |
| Additional Fields | Above Grade | `above_grade` | `{"above_grade":[1,null]}` | UI key: above_grade. Value shape: [min,max]. |
| Additional Fields | Number of Units | `units` | `{"units":[1,null]}` | UI key: units. Value shape: [min,max]. |
| Additional Fields | Bathrooms | `bathrooms` | `{"bathrooms":[1,null]}` | UI key: bathrooms. Value shape: [min,max]. |
| Additional Fields | Bedrooms | `bedrooms` | `{"bedrooms":[1,null]}` | UI key: bedrooms. Value shape: [min,max]. Verified live |
| Additional Fields | Estimate Value | `estimate_value` | `{"estimate_value":[1,null]}` | UI key: estimate_value. Value shape: [min,max]. |
| Additional Fields | Equity Percent | `equity_percent` | `{"equity_percent":[1,""]}` | UI key: equity_percent. Value shape: [min,max]. Not mapped by the serializer (passes straight through), so a blank side is sent as "" rather than null |
| Additional Fields | Last Sale Price | `sale_price` | `{"sale_price":{"source":"ANY","value":[1,null]}}` | UI key: sale_price. Value shape: {source,value}. source is ANY / ASSESSOR / MLS. Per-source keys also exist in code (last_sale_price, last_sold_price): confirm which one this block sends with one live apply |
| Additional Fields | Loan To Value | `loan_to_value` | `{"loan_to_value":[1,null]}` | UI key: loan_to_value. Value shape: [min,max]. |
| Additional Fields | Lot Size | `lot_size` | `{"lot_size":[1,null]}` | UI key: lot_size. Value shape: [min,max]. |
| Additional Fields | Lot Size (SqFt) | `lot_sqft` | `{"lot_sqft":[1,null]}` | UI key: lot_sqft. Value shape: [min,max]. |
| Additional Fields | Neighborhood Rating | `neighborhood_rating` | `{"neighborhood_rating":[1,null]}` | UI key: neighborhood_rating. Value shape: [min,max]. |
| Additional Fields | Open Mortgages | `open_mortgages` | `{"open_mortgages":[1,null]}` | UI key: open_mortgages. Value shape: [min,max]. |
| Additional Fields | Rental Value | `rental_value` | `{"rental_value":[1,null]}` | UI key: rental_value. Value shape: [min,max]. |
| Additional Fields | Sqft | `sqft` | `{"sqft":[1,null]}` | UI key: sqft. Value shape: [min,max]. |
| Additional Fields | Stories | `storeys` | `{"storeys":[1,null]}` | UI key: storeys. Value shape: [min,max]. The key is spelled storeys |
| Additional Fields | Tax Delinquent Value | `tax_delinquent_value` | `{"tax_delinquent_value":[1,null]}` | UI key: tax_delinquent_value. Value shape: [min,max]. |
| Additional Fields | Tax Delinquent Year | `tax_delinquent_year` | `{"tax_delinquent_year":[1,null]}` | UI key: tax_delinquent_year. Value shape: [min,max]. |
| Additional Fields | Total Taxes | `total_taxes` | `{"total_taxes":[1,null]}` | UI key: total_taxes. Value shape: [min,max]. |
| Additional Fields | Year | `year` | `{"year":[1,null]}` | UI key: year. Value shape: [min,max]. |
| Additional Fields | Year Behind On Taxes | `year_behind_on_taxes` | `{"year_behind_on_taxes":[1,null]}` | UI key: year_behind_on_taxes. Value shape: [min,max]. |
| Additional Fields | Bankruptcy Recording Date | `bankruptcy_recording_date` | `{"bankruptcy_recording_date":["2026-11-19","2026-12-19"]}` | UI key: bankruptcy_recording_date. Value shape: [date,date]. |
| Additional Fields | Divorce File Date | `divorce_file_date` | `{"divorce_file_date":["2026-11-19","2026-12-19"]}` | UI key: divorce_file_date. Value shape: [date,date]. |
| Additional Fields | Foreclosure Date | `foreclosure_date` | `{"foreclosure_date":["2026-11-19","2026-12-19"]}` | UI key: foreclosure_date. Value shape: [date,date]. |
| Additional Fields | Foreclosure Auction Date | `auction_date` | `{"auction_date":["2026-11-19","2026-12-19"]}` | UI key: auction_date. Value shape: [date,date]. The key is auction_date |
| Additional Fields | Last Direct Mailed | `last_direct_mailed` | `{"last_direct_mailed":["2026-11-19","2026-12-19"]}` | UI key: last_direct_mailed. Value shape: [date,date]. |
| Additional Fields | Last Sold | `sale_date` | `{"sale_date":{"source":"ANY","value":["2026-11-19","2026-12-19"]}}` | UI key: sale_date. Value shape: {source,value}. Code also has last_sold (MLS, plain [date,date]) and assessor_last_sold: confirm which one this block sends with one live apply |
| Additional Fields | Lien Recording Date | `lien_recording_date` | `{"lien_recording_date":["2026-11-19","2026-12-19"]}` | UI key: lien_recording_date. Value shape: [date,date]. |
| Additional Fields | Owned Since | `owned_since` | `{"owned_since":["2026-11-19","2026-12-19"]}` | UI key: owned_since. Value shape: [date,date]. |
| Additional Fields | Probate Open Date | `probate_open_date` | `{"probate_open_date":["2026-11-19","2026-12-19"]}` | UI key: probate_open_date. Value shape: [date,date]. |
| Additional Fields | Tax Auction Date | `tax_auction_date` | `{"tax_auction_date":["2026-11-19","2026-12-19"]}` | UI key: tax_auction_date. Value shape: [date,date]. |
| Additional Fields | Structure Types | `any_structure_type` | `{"any_structure_type":["Single Family Residential"]}` | UI key: any_structure_type. Value shape: string[]. Sends the title text |
| Additional Fields | Last Obituary Date | `last_obituary_date` | `{"last_obituary_date":["2026-11-19","2026-12-19"]}` | UI key: last_obituary_date. Value shape: [date,date]. |
| SiftLine | SiftLine Boards | `any_boards, any_columns` | `{"any_boards":["<board-uuid>"],"any_columns":["<phase-uuid>"]}` | UI key: siftlineCardLocations. Value shape: [{board,phase}]. Two parallel arrays, matched by position |

## Open items

- Last Sold and Last Sale Price: both `sale_date` / `sale_price` (`{source, value}`) and per-source keys (`last_sold`, `last_sale_price`) change the count. Prefer the preset shape when one exists.
- Some lookup calls were not captured from the UI. Titles still resolve through the client where a catalog route exists.
