# 2Captcha and Apify

Two accounts. Two different jobs.

2Captcha solves the captcha and hands back a token. ClerkQuest's login is Cloudflare Turnstile, and that is the account that clears it. Apify Proxy is the rotating IP: one account, a pool of addresses, a different IP on each run. The Tennessee notice site is the one that refuses an office IP. Okaloosa's public search did not.

Paste the values into `.env` in this folder. Do not commit that file. Do not paste a key into chat.

## 2Captcha

The line in `.env` is `CAPTCHA_API_KEY`.

1. Register at https://2captcha.com/auth/register.
2. Add funds at https://2captcha.com/pay. The minimum deposit is $3. A solve with a zero balance comes back `ERROR_ZERO_BALANCE` and the login never finishes.
3. Open https://2captcha.com/setting. Copy the API key. It is a 32-character string on that settings page. Stay on the customer account. The Worker menu is a different key and this app does not use it.
4. Paste it:

```
CAPTCHA_API_KEY=the-key-from-the-settings-page
```

One solve covers the rest of that run. The sitekey is read off the live page. You do not copy a sitekey into `.env`.

ClerkQuest's login is a standalone Turnstile widget. The pull posts `TurnstileTaskProxyless` to `https://api.2captcha.com/createTask` with the page URL and that sitekey, then reads the token from `getTaskResult`. The dollars charged are the `cost` field on that response, and `getBalance` is the account balance. That `cost` is what the SiftFTM page stores for the pull.

## Apify

Two names in `.env`. `APIFY_TOKEN` is the API token. `APIFY_PROXY_GROUPS` is the pool.

The API token is not the proxy password, and it is not your Apify login password. The pull sends the token to Apify, Apify returns the proxy password, and the pull builds the proxy URL from that. You never paste the proxy password into `.env`.

Using the proxy from this machine, outside Apify's own platform, requires a paid Apify plan.

1. Create the account at https://console.apify.com/sign-up.
2. In the console, open **Settings**, then **API & Integrations**.
3. Under **Personal API tokens**, choose **Create a new token**. Name it `SiftFTM`. **Limit token permissions** stays unchecked. It is not required. Create the token. Copy the value on that screen. Apify shows the full token once. If you lose it, rotate that token and copy the new value.

The county pull does not run an Actor. It calls `GET /v2/users/me` and reads the proxy password off the account. An unlimited token is the one that can do that. Checking the box and then picking Run, Read, or a single Actor does not add that permission. Those boxes cover Actors, Tasks, and Storages. A token created with the box checked comes back `403 insufficient permissions` on `users/me`, and the pull never gets a proxy password.
4. Paste it:

```
APIFY_TOKEN=the-token-from-that-screen
```

5. Open **Proxy** in the left panel. https://console.apify.com/proxy. That page lists the groups your plan includes, and it shows the proxy password. Leave the password there.
6. The group name is `RESIDENTIAL`. That is the large pool of home addresses, a different IP each run. On the Tennessee notice site a residential IP was served the page with no captcha. A datacenter IP still hit Turnstile. An office IP was refused.

```
APIFY_PROXY_GROUPS=RESIDENTIAL
```

Confirm the Proxy page lists `RESIDENTIAL` with a count above 0. A plan that does not include it shows `availableCount: 0`. The pull then uses a group on the account that has addresses. On the current plan that is `BUYPROXIES94952`, the datacenter group that cleared the Tennessee block. It is about 27 US IPs, not the large pool. Leave `RESIDENTIAL` in `.env`. The switch happens at run time.

A pull uses a proxy. The plan has to be **Starter**. The free plan only proxies traffic inside an Apify Actor, so a run from this computer stops until Starter is on. Starter is currently $20 a month: https://apify.com/pricing. The HTTP settings tab says access from external HTTP clients is not enabled. Hostname `proxy.apify.com` and port `8000` are the address, not a switch. Starter includes 30 datacenter IPs. Residential is extra, about $8 per GB, and only when a site still refuses those datacenter addresses.

`--no-proxy` is the one-off that uses this computer. Okaloosa loaded that way from this house. Do not use it on Fly. A Fly machine ignores that flag and stops.

If the `APIFY_PROXY_GROUPS` line is missing, the code asks for `BUYPROXIES94952`. If the line is present and empty, Apify is not used.

A session id may contain letters, digits, `_` and `.`. A hyphen in that id comes back as `407` and looks like a bad password. The pull already strips hyphens.

## A proxy you already pay for

Bright Data, Oxylabs, IPRoyal, Smartproxy, or any other rotating proxy. Paste its URL. This line wins over Apify.

```
SIFTSTACK_PROXY_URL=http://user:password@host:port
```

## Check

The county script uses `SIFTSTACK_PROXY_URL` when that line is set, and Apify when it is not. A hyphen in a session id is stripped before the request.
