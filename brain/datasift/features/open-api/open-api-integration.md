---
type: help-article
feature: open-api
updated: 2026-11-19
source: https://intercom.help/reisift/en/articles/16007533-open-api-integration
---
# Open API Integration

DataSift help article, last updated 2026-11-19. [Read it online with pictures](https://intercom.help/reisift/en/articles/16007533-open-api-integration). If a screen looks different from a step here, trust the screen.

The **Open API** is available on Professional plan and above, and lets you connect your DataSift account to other systems and apps. You can use it to send data into DataSift, pull property data out, and build your own automations and tools on top of your account.

## Guides and Documentation

**IMPORTANT:** Always use our developer documentation when setting up your Open API integrations: **[DataSift API](https://developers.datasift.ai/)**

## Creating and Managing Open API Integrations

To get started, navigate to the **Settings -> Integrations** section of your DataSift account, and select the **Open API** option.

Use the **Open API** page to create and manage API keys for integrations with DataSift.
Each key displays its:

- **Name**
- **Masked API key**
- **Creator and creation date**

## Who Can Create API Keys

The **Open API** page is available to users with the **Lead Manager** role or higher. These users can:

- View the **Open API** page under **Settings → Integrations**
- Create new API keys
- View, copy, and remove existing keys

If you don’t see the **Open API** option in your Integrations settings, ask a teammate with Lead Manager access or higher to create a key for you.

**Tip:** API usage is tracked under the user who created the key. Have the person responsible for each integration create its key, so it’s easier to tell which integration is using your Property Usage.

### Adding a Key

1. Click **Add Key**.
2. Enter a descriptive key name.
3. Create the key.
4. Copy and store it securely before using it in your integration.

### Viewing a Key

Click the **eye icon** to reveal the full API key. Click it again to hide the key.
Copy a key
Click the **copy icon** to copy the full API key to your clipboard.

### Removing a Key

1. Click the **three-dot menu** next to the key.
2. Select **Remove key**.
3. Confirm the removal.

Removing a key permanently revokes it. Any integration using that key will stop working and must be configured with a new key.

### Keeping your keys secure

- Create a separate key for each integration, so you can remove one without breaking the others.
- Give each key a clear name so you know what it’s used for.
- Never share your keys publicly or put them in code that runs in a browser.
- If you think a key may have been exposed, remove it and create a new one.

## API usage and Property Usage

API requests that retrieve property data use your account’s free monthly **Property Usage**. In general, 1 property = 1 use. Once you reach your free limit, requests use your credits at your plan’s rate.

If you’re over your limit and don’t have enough credits to cover it, requests that need Property Usage return **402 Payment Required**. Responses that use Property Usage include the amount used, the amount remaining, and whether results were limited.

**Tip:** Turn on **auto top-up** and **auto-use** under **Settings → Credits** so your integrations aren’t paused when you reach your limit.

To learn more, see [Understanding Property Usage](https://intercom.help/reisift/en/articles/17603450-understanding-property-usage).

### Tracking API usage

API activity shows in your Property Usage history under **Settings → Credits**, with **API** as the source and the user who created the key. If you see more usage than expected, filter the history by **Source** or **User** to find which integration is responsible.

### What You Can Build

Here are a few ways customers use the Open API:

- Send leads from your website or forms straight into DataSift
- Pull property data into your own dashboards or spreadsheets
- Connect DataSift to automation tools to create and update records

### Need help or have questions?

Just click **Talk to Us** at the top right of your DataSift account to open our support chat. We’re here to help! 💬

### Related Trainings:

[Understanding Property Usage](https://intercom.help/reisift/en/articles/17603450-understanding-property-usage)

[Buying Credits](https://intercom.help/reisift/en/articles/4637023-buying-credits)
