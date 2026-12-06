-- Store Cliper Studio legal documents (Privacy Policy & Terms) in Supabase Postgres

CREATE TABLE IF NOT EXISTS public.cliper_ig_legal_docs (
    slug TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content_markdown TEXT NOT NULL,
    content_html TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.cliper_ig_legal_docs ENABLE ROW LEVEL SECURITY;

INSERT INTO public.cliper_ig_legal_docs (slug, title, content_markdown, content_html)
VALUES (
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
You may revoke access and delete all stored data at any time using any of the following methods:
1. Click **Disconnect** next to your account inside Cliper Studio's Instagram Hub.
2. Remove **Cliper Studio** in your Instagram settings (**Settings → Apps and Websites**) or Facebook Business Integrations. Meta will automatically trigger our Deauthorization (`/ig/deauth`) and Data Deletion (`/ig/delete`) callbacks to revoke and erase stored tokens and metadata.
3. Contact us directly to request immediate deletion of all stored account records and staged media.

## 5. Contact Information
If you have questions about this Privacy Policy or wish to request data deletion, contact:
Email: mahendradesaiyou@gmail.com
Data Deletion Endpoint: https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/delete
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
  <p>When you authorize Cliper Studio to connect your Instagram Professional (Business or Creator) account or linked Facebook Page, we collect only the information permitted by the scopes you approve:</p>
  <ul>
    <li><strong>Account identifiers:</strong> Instagram user ID, username, display name, account type, profile picture URL, follower count, media count, and linked Facebook Page ID.</li>
    <li><strong>Authentication credentials:</strong> OAuth access tokens, token type, granted scopes, and token expiration timestamps.</li>
    <li><strong>Content &amp; engagement data:</strong> Media items, captions, comments, direct message threads, and account/media insights requested through the Instagram Graph API at your direction.</li>
    <li><strong>Optional workspace metadata:</strong> Account alias, niche label, and tags you provide.</li>
  </ul>

  <h2>2. How We Use Information</h2>
  <ul>
    <li>Publishing and scheduling Reels, Photos, Carousels, and Stories to your connected Instagram accounts.</li>
    <li>Displaying your media, comments, direct messages, and analytics insights inside Cliper Studio.</li>
    <li>Refreshing long-lived OAuth tokens so your authorized connections stay active.</li>
    <li>Processing Meta compliance callbacks for deauthorization and data deletion.</li>
  </ul>
  <p>We do <strong>not</strong> sell, rent, or trade your personal data, Instagram data, or OAuth tokens to third parties, and we do not use your data for third-party advertising.</p>

  <h2>3. Data Storage &amp; Security</h2>
  <ul>
    <li>OAuth tokens and account metadata are stored securely in Supabase Postgres with Row Level Security (RLS) enabled and restricted to service-role access.</li>
    <li>Media staged for publishing is stored in Supabase Storage solely so Meta/Instagram servers can fetch approved media over HTTPS during publishing.</li>
    <li>All communication with Meta, Instagram, and Supabase uses encrypted HTTPS (TLS).</li>
  </ul>

  <h2>4. Data Retention &amp; User Data Deletion</h2>
  <p>We retain your account identifiers and access tokens only while your account remains connected. You can revoke access and delete your stored data at any time:</p>
  <ul>
    <li>Click <strong>Disconnect</strong> next to your account inside Cliper Studio's Instagram Hub.</li>
    <li>Remove <strong>Cliper Studio</strong> from Instagram (<em>Settings &rarr; Apps and Websites</em>) or Facebook Business Integrations, which triggers our automatic Deauthorization and Data Deletion callbacks.</li>
    <li>Email us at <strong>mahendradesaiyou@gmail.com</strong> to request immediate deletion of all stored records and media.</li>
  </ul>

  <h2>5. Contact</h2>
  <p>Email: <a href="mailto:mahendradesaiyou@gmail.com">mahendradesaiyou@gmail.com</a><br />
  Data Deletion Callback: <code>https://nedxzqddjjptrcfvgkam.supabase.co/functions/v1/cliper-ig/ig/delete</code></p>
</body>
</html>$html$
)
ON CONFLICT (slug) DO UPDATE SET
    title = EXCLUDED.title,
    content_markdown = EXCLUDED.content_markdown,
    content_html = EXCLUDED.content_html,
    updated_at = now();

UPDATE storage.buckets
SET allowed_mime_types = ARRAY['image/jpeg', 'image/png', 'image/webp', 'video/mp4', 'text/html', 'text/plain']
WHERE id = 'cliper-ig-media';
