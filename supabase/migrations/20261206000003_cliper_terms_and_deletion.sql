-- Update Privacy Policy contact email and add Terms of Service & Data Deletion Instructions

INSERT INTO public.cliper_ig_legal_docs (slug, title, content_markdown, content_html)
VALUES
(
    'privacy-policy',
    'Privacy Policy — Cliper Studio',
    $md$# Privacy Policy — Cliper Studio

Last Updated: December 6, 2026

Cliper Studio ("we", "our", or "the Application") provides video clipping, social media scheduling, and Instagram account management tools. This Privacy Policy explains how we collect, use, store, and delete information when you connect your Instagram or Facebook account via Meta's official OAuth and Graph APIs.

## 1. Information We Collect
When you authorize Cliper Studio to connect your Instagram Professional (Business or Creator) account or linked Facebook Page, we collect only the information permitted by the scopes you approve:
- Account identifiers: Instagram user ID (`ig_user_id`), username, display name, account type, profile picture URL, follower count, media count, and linked Facebook Page ID (`page_id`).
- Authentication credentials: OAuth access tokens, token type, granted scopes, and token expiration timestamps.
- Content & engagement data: Media items, captions, comments, direct message threads, and account/media insights requested through the Instagram Graph API at your direction.
- Optional workspace metadata: Account alias (`account_key`), niche label, and tags you provide.

## 2. How We Use Information
We use your authorized data solely to provide features you explicitly enable:
- Publishing and scheduling Reels, Photos, Carousels, and Stories to your connected Instagram accounts.
- Displaying your media, comments, direct messages, and analytics insights inside Cliper Studio.
- Refreshing long-lived OAuth tokens automatically so your authorized connections stay active.
- Responding to Meta compliance webhooks, deauthorization callbacks, and data deletion requests.

We do **not** sell, rent, or trade your personal data, Instagram data, or OAuth tokens to third parties, and we do not use your data for third-party advertising.

## 3. Data Storage & Security
- OAuth tokens and account metadata are stored securely in our Supabase Postgres database with Row Level Security (RLS) enabled and restricted to authenticated service-role access.
- Media staged for publishing is stored in our Supabase Storage bucket (`cliper-ig-media`) solely so Meta/Instagram servers can fetch approved media over HTTPS during publishing.
- All communication with Meta, Instagram, and Supabase uses encrypted HTTPS (TLS).

## 4. Data Retention & Deletion
We retain your account identifiers and access tokens only while your account remains connected to Cliper Studio.
You may revoke access and delete all stored data at any time:
1. Click **Disconnect** next to your account inside Cliper Studio's Instagram Hub.
2. Remove **Cliper Studio** in your Instagram settings (**Settings → Apps and Websites**) or Facebook Business Integrations (**Settings → Business Integrations**). Meta will automatically trigger our Deauthorization (`/ig/deauth`) and Data Deletion (`/ig/delete`) callbacks to revoke and erase stored tokens and metadata.
3. Follow the Data Deletion Instructions at https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/data-deletion or email us directly.

## 5. Contact Information
If you have questions about this Privacy Policy or wish to request data deletion, contact:
Email: manojshirol48@gmail.com
Data Deletion Instructions: https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/data-deletion
Data Deletion Callback: https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/delete
$md$,
    $html$<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Privacy Policy — Cliper Studio</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; max-width: 780px; margin: 40px auto; padding: 0 20px; color: #1e293b; line-height: 1.65; background: #fafbf8; }
    h1 { font-size: 28px; margin-bottom: 6px; }
    h2 { font-size: 18px; margin-top: 28px; color: #252a25; }
    .meta { color: #64748b; font-size: 14px; margin-bottom: 24px; }
    ul { padding-left: 20px; }
    li { margin-bottom: 6px; }
    code { background: #eef2e6; padding: 2px 6px; border-radius: 4px; font-size: 13px; }
  </style>
</head>
<body>
  <h1>Privacy Policy — Cliper Studio</h1>
  <p class="meta">Last Updated: December 6, 2026</p>
  <p>Cliper Studio ("we", "our", or "the Application") provides video clipping, social media scheduling, and Instagram account management tools. This Privacy Policy explains how we collect, use, store, and delete information when you connect your Instagram or Facebook account via Meta's official OAuth and Graph APIs.</p>
  <h2>1. Information We Collect</h2>
  <ul>
    <li><strong>Account identifiers:</strong> Instagram user ID, username, display name, account type, profile picture URL, follower count, media count, and linked Facebook Page ID.</li>
    <li><strong>Authentication credentials:</strong> OAuth access tokens, token type, granted scopes, and token expiration timestamps.</li>
    <li><strong>Content &amp; engagement data:</strong> Media items, captions, comments, direct message threads, and account/media insights requested through the Instagram Graph API at your direction.</li>
  </ul>
  <h2>2. How We Use Information</h2>
  <ul>
    <li>Publishing and scheduling Reels, Photos, Carousels, and Stories to your connected Instagram accounts.</li>
    <li>Displaying your media, comments, direct messages, and analytics insights inside Cliper Studio.</li>
    <li>Refreshing long-lived OAuth tokens and handling Meta compliance callbacks.</li>
  </ul>
  <p>We do <strong>not</strong> sell, rent, or trade your personal data, Instagram data, or OAuth tokens to third parties.</p>
  <h2>3. Data Retention &amp; Deletion</h2>
  <p>You may disconnect inside Cliper Studio or remove Cliper Studio in Facebook Business Integrations / Instagram Apps &amp; Websites at any time. See full instructions at <code>https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/data-deletion</code>.</p>
  <h2>4. Contact</h2>
  <p>Email: <a href="mailto:manojshirol48@gmail.com">manojshirol48@gmail.com</a></p>
</body>
</html>$html$
),
(
    'terms-of-service',
    'Terms of Service — Cliper Studio',
    $md$# Terms of Service — Cliper Studio

Last Updated: December 6, 2026

By accessing or using **Cliper Studio** ("Service"), including connecting your Instagram Professional account or Facebook Page through Meta OAuth, you agree to be bound by these Terms of Service.

## 1. Description of Service
Cliper Studio provides automated video clipping, captioning, content scheduling, publishing, comment moderation, direct message management, and analytics tools for authorized Instagram Professional (Business and Creator) accounts using Meta's official Graph APIs.

## 2. Eligibility & Account Authorization
- You must be at least 18 years old (or the age of majority in your jurisdiction) and legally authorized to manage any Instagram account or Facebook Page you connect to Cliper Studio.
- You represent and warrant that all accounts connected via OAuth belong to you or that you have explicit permission from the account owner.
- You are responsible for maintaining the security of your Cliper Studio workspace and credentials.

## 3. Acceptable Use & Platform Compliance
You agree that you will NOT use Cliper Studio to:
- Violate Meta Platform Terms, Instagram Terms of Use, Instagram Community Guidelines, or Facebook Community Standards.
- Publish spam, deceptive, infringing, unlawful, hateful, or unauthorized content.
- Circumvent Instagram API rate limits, automate abusive engagement, or scrape unauthorized data.
- Upload media that infringes third-party copyrights, trademarks, or privacy rights.

## 4. User Content & Permissions
- You retain all ownership rights to the videos, images, captions, and other content you upload or publish through Cliper Studio.
- By scheduling or publishing content, you grant Cliper Studio a limited, temporary license to process, stage in HTTPS storage, and transmit that media to Instagram/Meta on your behalf.

## 5. Third-Party Services (Meta & Supabase)
Cliper Studio relies on Meta/Instagram Graph APIs and Supabase cloud infrastructure. Service availability may depend on third-party API uptime, Meta App Review permissions, and rate limits. We are not liable for downtime, API changes, or account actions enforced by Meta or Instagram.

## 6. Termination & Revocation
You may stop using Cliper Studio and revoke API access at any time by disconnecting your account in Cliper Studio or removing Cliper Studio from your Instagram/Facebook app permissions. We reserve the right to suspend access if these Terms or Meta's Platform Terms are violated.

## 7. Disclaimer & Limitation of Liability
The Service is provided "AS IS" and "AS AVAILABLE" without warranties of any kind. To the maximum extent permitted by law, Cliper Studio and its operators shall not be liable for any indirect, incidental, special, consequential, or punitive damages resulting from your use of the Service.

## 8. Contact Information
For questions regarding these Terms of Service, contact:
Email: manojshirol48@gmail.com
Privacy Policy: https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/privacy
$md$,
    $html$<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Terms of Service — Cliper Studio</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; max-width: 780px; margin: 40px auto; padding: 0 20px; color: #1e293b; line-height: 1.65; background: #fafbf8; }
    h1 { font-size: 28px; margin-bottom: 6px; }
    h2 { font-size: 18px; margin-top: 28px; color: #252a25; }
    .meta { color: #64748b; font-size: 14px; margin-bottom: 24px; }
    ul { padding-left: 20px; }
    li { margin-bottom: 6px; }
  </style>
</head>
<body>
  <h1>Terms of Service — Cliper Studio</h1>
  <p class="meta">Last Updated: December 6, 2026</p>
  <p>By accessing or using <strong>Cliper Studio</strong> ("Service"), including connecting your Instagram Professional account or Facebook Page through Meta OAuth, you agree to these Terms of Service.</p>
  <h2>1. Description of Service</h2>
  <p>Cliper Studio provides video clipping, scheduling, publishing, comment moderation, direct messaging, and analytics tools for authorized Instagram Professional accounts via Meta's official Graph APIs.</p>
  <h2>2. Eligibility &amp; Authorization</h2>
  <ul>
    <li>You must be legally authorized to manage every Instagram account or Facebook Page you connect.</li>
    <li>You are responsible for maintaining the security of your Cliper Studio access keys and workspace.</li>
  </ul>
  <h2>3. Acceptable Use</h2>
  <p>You agree to comply with Meta Platform Terms, Instagram Terms of Use, and all applicable copyright and privacy laws. Spam, abuse, or unauthorized automation is prohibited.</p>
  <h2>4. User Content</h2>
  <p>You retain full ownership of your media and captions. You grant Cliper Studio only the limited right to stage and transmit approved media to Instagram on your behalf.</p>
  <h2>5. Termination &amp; Liability</h2>
  <p>You may revoke access at any time via Cliper Studio or Meta settings. The Service is provided "AS IS" without warranties of any kind.</p>
  <h2>6. Contact</h2>
  <p>Email: <a href="mailto:manojshirol48@gmail.com">manojshirol48@gmail.com</a></p>
</body>
</html>$html$
),
(
    'data-deletion',
    'User Data Deletion Instructions — Cliper Studio',
    $md$# User Data Deletion Instructions — Cliper Studio

Last Updated: December 6, 2026

Cliper Studio stores only the Instagram/Facebook identifiers and OAuth tokens required to operate the features you authorize. You can delete all of your stored data at any time using any of the methods below:

## Method 1: Disconnect Directly in Cliper Studio
1. Open **Cliper Studio → Instagram Hub**.
2. Select your connected account and click **Disconnect**.
3. Your access token, account record, and metadata are immediately deleted from both local storage and Supabase.

## Method 2: Remove Cliper Studio from Facebook or Instagram
1. **Via Facebook:** Go to **Settings & Privacy → Settings → Security and Login → Business Integrations** (or **Apps and Websites**), select **Cliper Studio**, and click **Remove**.
2. **Via Instagram:** Go to **Settings → Website Permissions → Apps and Websites**, select **Cliper Studio**, and click **Remove**.
3. Meta automatically sends a signed data deletion request to our automated endpoint (`https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/delete`), which permanently deletes your account row and OAuth tokens and returns a confirmation code and status URL.

## Method 3: Request Deletion by Email
Email **manojshirol48@gmail.com** with the subject **"Cliper Studio Data Deletion Request"** and include your Instagram `@username`. We will permanently erase all associated account records, OAuth tokens, audit logs, and staged media within 48 hours and send confirmation.
$md$,
    $html$<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>User Data Deletion Instructions — Cliper Studio</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; max-width: 780px; margin: 40px auto; padding: 0 20px; color: #1e293b; line-height: 1.65; background: #fafbf8; }
    h1 { font-size: 28px; margin-bottom: 6px; }
    h2 { font-size: 18px; margin-top: 28px; color: #252a25; }
    .meta { color: #64748b; font-size: 14px; margin-bottom: 24px; }
    ol { padding-left: 20px; }
    li { margin-bottom: 6px; }
    code { background: #eef2e6; padding: 2px 6px; border-radius: 4px; font-size: 13px; }
  </style>
</head>
<body>
  <h1>User Data Deletion Instructions — Cliper Studio</h1>
  <p class="meta">Last Updated: December 6, 2026</p>
  <p>You can permanently delete all account data and OAuth tokens stored by <strong>Cliper Studio</strong> at any time:</p>
  <h2>Option 1: Disconnect in Cliper Studio</h2>
  <ol>
    <li>Open <strong>Cliper Studio &rarr; Instagram Hub</strong>.</li>
    <li>Select your connected account and click <strong>Disconnect</strong>.</li>
  </ol>
  <h2>Option 2: Remove via Facebook / Instagram Settings</h2>
  <ol>
    <li>In Facebook, open <strong>Settings &rarr; Business Integrations</strong> (or in Instagram, <strong>Settings &rarr; Apps and Websites</strong>).</li>
    <li>Select <strong>Cliper Studio</strong> and click <strong>Remove</strong>.</li>
    <li>Meta automatically invokes our deletion callback (<code>https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/delete</code>), erasing your tokens and records immediately.</li>
  </ol>
  <h2>Option 3: Email Request</h2>
  <p>Send an email to <a href="mailto:manojshirol48@gmail.com">manojshirol48@gmail.com</a> with your Instagram <code>@username</code> to request full deletion within 48 hours.</p>
</body>
</html>$html$
)
ON CONFLICT (slug) DO UPDATE SET
    title = EXCLUDED.title,
    content_markdown = EXCLUDED.content_markdown,
    content_html = EXCLUDED.content_html,
    updated_at = now();
