---
type: help-article
feature: ai-scores
updated: 2026-11-24
source: https://intercom.help/reisift/en/articles/18546724-visual-distress-score
---
# Visual Distress Score

DataSift help article, last updated 2026-11-24. [Read it online with pictures](https://intercom.help/reisift/en/articles/18546724-visual-distress-score). If a screen looks different from a step here, trust the screen.

## What is the Visual Distress Score?

The Visual Distress Score uses AI and available property images, including Google Street View, to estimate how distressed a property looks from the street. Each property gets a score from **0 to 100**. **The higher the score, the more visible signs of distress.**

**Example:** A property scoring 15 shows few visible signs of distress, while a property scoring 80 shows many, such as roof damage, an overgrown yard or boarded windows.

It helps you find properties that look neglected, worn or vacant without driving by each one. You can then prioritize those leads for marketing.

## What does the AI look for?

The AI looks at the property image for signs like these:

- Roof damage or wear
- A worn or damaged exterior, such as siding, paint or staining
- Damaged or boarded windows
- An overgrown yard or landscaping
- A cluttered yard, such as debris or appliances left outside
- Signs that the property may be vacant or abandoned
- An aged or outdated appearance
- Cracked or damaged driveways and walkways

Who can use it?

The Visual Distress Score is available on **all plans**. It's pay as you go, and the price per record depends on your plan:

| **Plan** | **Visual Distress Score cost per property** |
|---|---|
| Professional | $0.02 |
| Business | $0.02 |
| Expert | $0.015 |
| AI | $0.01 |

*Note: the Essentials Legacy plan cost for visual distress score per property is $0.025

**You're only charged for properties that are successfully analyzed.** You'll see the estimated cost before you confirm.

## Which properties can be scored?

- **Condos and land are not eligible.**
- Properties without a suitable image can't be analyzed, your credits will be charged for all selected records. If a property cannot be scored, the amount will be refunded back to your credits.

## How to get a Visual Distress Score

1. Go to the **Records** page.
2. Filter your records, then select the ones you want to score.
3. Click **Send To**, then select **Visual Distress Score**.
4. Review the **Visual Distress Summary**. It shows:
  - The number of records selected
  - The estimated cost
  - The estimated processing time
5. Review the **Auto Tags**. These are added automatically to every scored record:
  - **DataSift Visual Distress**
  - **DataSift Visual Distress [MM/YY]**, which shows the month and year the records were scored (for example, DataSift Visual Distress 11/26)
6. (Optional) Under **Tags**, add your own tags to help organize the scored records.
7. Read the disclaimer, then confirm to start processing.

**Note:** **the visual distress score will take a few minutes to process.** The estimated time to complete is included under the **Review** step.

## Tracking your results

To check progress, go to **Activity** and open the **Visual Distress Score** tab. Each request shows:

- **Processed:** how many records have been scored so far. Click **See Breakdown** for details.
- **Cost:** the charge for that request.
- **Date:** when you submitted the request.
- **Status:** where the request is in processing.

## Where to find the score

Open any scored record and go to the **Additional Info** section. You'll find the score in the **Visual Distress AI Score** field.

**Tip:** To pull up all scored records, filter your Records page by the **DataSift Visual Distress** tag. You can also use the dated tag to see a specific batch.

## Re-scoring properties

You can score a property again at any time. **You'll be charged each time you process and score a record**, including records that already have a score.

## Visual Distress Score in the Open API

Within your DataSift account, you'll see the overall Visual Distress Score under the Additional Info section within the record. If you use the Open API, you get a more detailed breakdown for each property:

| Field | What it means |
|---|---|
| visual_distress_score | The overall Visual Distress Score (the same one shown in DataSift) |
| distress_explanation | A short written summary of what the AI saw |
| bad_roof_score | Signs of roof damage or wear |
| bad_exterior_score | Exterior condition, such as siding, paint and staining |
| damaged_windows_score | Broken, boarded or damaged windows |
| overgrown_score | Overgrown yard or landscaping |
| cluttered_yard_score | Debris, junk or items left in the yard |
| abandoned_score | How likely the property looks vacant or abandoned |
| aged_outdated_score | How aged or outdated the property looks |
| bad_driveways_walkways_score | Condition of driveways and walkways |
| overall_bad_score | Overall negative condition rating |
| house_visible_score | How clearly the house can be seen in the image |
| photo_quality_score | The quality of the image that was analyzed |
| photo_date / pano_date | When the image was taken |
| analysed_at | When the AI scored the property |
| score_version | The version of the scoring model used |

The response also includes basic property details, such as address, beds, baths, square footage, year built, assessed value and property type.

## Tips for using the score

- **Check the photo date.** Results depend on when the image was taken, and some images may be several years old. The score may not reflect the property's current condition.
- **Image quality matters.** Trees, cars or a blurry image can affect the result. If you use the API, check house_visible_score and photo_quality_score.
- **Use it together with your other data.** It works best alongside your lists, tags and other distress signals to help you decide which leads to work first.

## Disclaimer

Visual Distress Analysis uses available property images, including images from Google, and AI to estimate visible signs of distress, such as exterior condition and occupancy indicators. Condos and land are not eligible.

Results depend on image quality, visibility, and capture date and may not reflect the property's current condition. Properties without suitable images cannot be analyzed.

This analysis is not an inspection, appraisal, or professional assessment and does not confirm abandonment, safety, or structural damage. Always verify results before making property-related decisions.

You are charged only for successfully analyzed properties. The estimated cost is shown before you proceed.

By continuing, you acknowledge that results are informational estimates and that DataSift does not guarantee their accuracy, completeness, or currentness.

## FAQs

**What does the score mean?**
Scores run from 0 to 100. The higher the score, the more visible signs of distress.

**Will I be charged if I re-score a property?**
Yes. You're charged each time you process and score a record.

**What if a property doesn't have a usable image?**
It can't be analyzed, and you won't be charged for it.

**Can I score condos or land?**
No. Condos and land aren't eligible.

**How long does scoring take?**
The estimated time appears in the summary before you confirm. You can track progress under **Activity → Visual Distress Score**.

**Is the Visual Distress Score included in Exports?**
Not at the moment, but this will be available in a future release.

### Related Trainings

[Buying Credits](https://intercom.help/reisift/en/articles/4637023-buying-credits)

[Understanding Property Usage](https://intercom.help/reisift/en/articles/17603450-understanding-property-usage)

[Activity Page Overview](https://intercom.help/reisift/en/articles/6350615-activity-page-overview)
