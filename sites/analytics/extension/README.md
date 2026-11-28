# Marketian Ads Sender (Chrome extension)

Sends an ad account's report to Marketian Analytics (`admin.marketian.net`), for ad accounts that
can't use the Google Ads script (an account that is not verified yet). Two ways:

- **Send the table on this page:** reads the report table of the page you are looking at
  (Google Ads or Meta Ads Manager), scrolling it to the end, and sends it.
- **Send a report file:** sends a CSV file you exported from the ad platform.

Both arrive at the same place as a file uploaded under Uploads, so campaign names, ad text,
assignments and reports work the same.

## Risk: read this once

Reading figures off Google's pages with a tool is against the Google Ads Terms & Conditions
(automated data extraction). Google can suspend an account for it. The owner chose to use it
until the account is verified. "Send a report file" carries no such risk: it only sends a file
you exported yourself. Switch to the Google Ads script (Data sources → Google Ads script) as soon
as the account is verified.

## Install

1. Chrome → `chrome://extensions` → switch on **Developer mode** → **Load unpacked** → choose this folder.
2. In Marketian Admin: **Data sources → Add**, "Browser plugin", with the ad account's ID. Then **Make the key**.
3. Click the extension's icon → **Settings** → add the account: name, platform, address, ad account ID, key.

## Use

1. Open the report in the ad platform with **one row per day**:
   Google Ads: Segment → Time → Day. Meta Ads Manager: Breakdown → Time → Day.
   Show the columns you want: Campaign, Impr., Clicks, Cost; for ad reports also Ad group, Ad ID,
   Headline 1.., Description 1.., Final URL.
2. Click the extension's icon, pick the account, press **Send the table on this page**.
3. It says how many rows were stored, or what is missing.

Sending the same days again replaces them: nothing is counted twice.

## Limits

- The page reader was written without access to a real Google Ads or Meta screen. If it finds no
  table or mixes columns up, use "Send a report file" and report what happened.
- It sends only when you press the button. Nothing runs in the background.
- Keys are stored in this browser only (`chrome.storage.local`).

`node test.js` checks the parts that need no browser.
