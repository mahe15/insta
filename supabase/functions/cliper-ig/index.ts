// Supabase Edge Function: cliper-ig
// Hosts public HTTPS Instagram/Meta OAuth onboarding, compliance callbacks,
// creator registry sync, and light-task Instagram Graph API publishing.

const DEFAULT_GRAPH_VERSION = "v23.0";
const INSTAGRAM_LOGIN_SCOPES = [
  "instagram_business_basic",
  "instagram_business_content_publish",
  "instagram_business_manage_comments",
  "instagram_business_manage_messages",
  "instagram_business_manage_insights",
];
const FACEBOOK_LOGIN_SCOPES = [
  "instagram_basic",
  "instagram_content_publish",
  "instagram_manage_comments",
  "instagram_manage_insights",
  "instagram_manage_messages",
  "pages_show_list",
  "pages_read_engagement",
  "business_management",
];

function env(name: string, fallback = ""): string {
  return (Deno.env.get(name) ?? fallback).trim();
}

function publicFunctionBaseUrl(): string {
  const override = env("CLIPER_PUBLIC_FUNCTION_URL").replace(/\/+$/, "");
  if (override) return override;
  const supaUrl = env("SUPABASE_URL").replace(/\/+$/, "");
  return `${supaUrl}/functions/v1/cliper-ig`;
}

function normalizeAppId(raw: string, label: string): string {
  const val = (raw || "").trim();
  if (!val) return "";
  if (/\s/.test(val) || !/^[A-Za-z0-9_-]{2,64}$/.test(val)) {
    throw new Error(`Invalid ${label}: expected a single App ID without spaces or query characters`);
  }
  const dup = val.match(/^(\d{10,22})\1$/);
  if (dup) {
    console.warn(`Detected duplicated ${label}; collapsing to single App ID`);
    return dup[1];
  }
  return val;
}

function slugifyAccountKey(raw: string): string {
  const cleaned = (raw || "").trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
  return (cleaned || "ig_account").slice(0, 48);
}

function safeReturnTo(raw: string): string {
  const val = (raw || "").trim();
  if (!val) return "";
  try {
    const u = new URL(val);
    if (u.protocol === "https:") return u.toString();
    if (u.protocol === "http:" && (u.hostname === "localhost" || u.hostname === "127.0.0.1")) {
      return u.toString();
    }
  } catch {
    return "";
  }
  return "";
}

function maskToken(token: string): string {
  if (!token) return "";
  if (token.length <= 10) return "***";
  return `${token.slice(0, 6)}...${token.slice(-4)}`;
}

function timingSafeEqual(a: string, b: string): boolean {
  if (!a || !b) return false;
  const enc = new TextEncoder();
  const ab = enc.encode(a);
  const bb = enc.encode(b);
  if (ab.length !== bb.length) return false;
  let diff = 0;
  for (let i = 0; i < ab.length; i++) diff |= ab[i] ^ bb[i];
  return diff === 0;
}

function base64UrlToBytes(b64url: string): Uint8Array {
  const pad = "=".repeat((4 - (b64url.length % 4)) % 4);
  const b64 = (b64url + pad).replace(/-/g, "+").replace(/_/g, "/");
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

async function hmacSha256Bytes(secret: string, payload: Uint8Array | string): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const data = typeof payload === "string" ? new TextEncoder().encode(payload) : payload;
  const sig = await crypto.subtle.sign("HMAC", key, data);
  return new Uint8Array(sig);
}

async function verifySignedRequest(signedRequest: string, secret: string): Promise<Record<string, unknown>> {
  if (!signedRequest || !signedRequest.includes(".") || !secret) {
    throw new Error("Invalid signed_request or missing app secret");
  }
  const [encodedSig, payload] = signedRequest.split(".", 2);
  const sig = base64UrlToBytes(encodedSig);
  const expected = await hmacSha256Bytes(secret, payload);
  if (sig.length !== expected.length) throw new Error("Invalid signed_request signature");
  let diff = 0;
  for (let i = 0; i < sig.length; i++) diff |= sig[i] ^ expected[i];
  if (diff !== 0) throw new Error("Invalid signed_request signature");
  const jsonText = new TextDecoder().decode(base64UrlToBytes(payload));
  return JSON.parse(jsonText);
}

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "access-control-allow-origin": "*",
      "access-control-allow-headers": "authorization, x-cliper-key, content-type",
      "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
      "cache-control": "no-store",
    },
  });
}

function textResponse(text: string, status = 200): Response {
  return new Response(text, {
    status,
    headers: {
      "content-type": "text/plain; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

function redirectResponse(location: string): Response {
  return new Response(null, {
    status: 302,
    headers: {
      location,
      "cache-control": "no-store",
    },
  });
}

// ---- Minimal PostgREST helper using SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY ----

async function pgRest<T = unknown>(
  path: string,
  init: { method?: string; body?: unknown; prefer?: string } = {},
): Promise<T> {
  const supaUrl = env("SUPABASE_URL").replace(/\/+$/, "");
  const serviceKey = env("SUPABASE_SERVICE_ROLE_KEY");
  if (!supaUrl || !serviceKey) {
    throw new Error("SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY missing in function environment");
  }
  const headers: Record<string, string> = {
    apikey: serviceKey,
    Authorization: `Bearer ${serviceKey}`,
  };
  if (init.body !== undefined) headers["content-type"] = "application/json";
  if (init.prefer) headers["prefer"] = init.prefer;
  const res = await fetch(`${supaUrl}/rest/v1/${path}`, {
    method: init.method ?? "GET",
    headers,
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  const raw = await res.text();
  if (!res.ok) {
    throw new Error(`Supabase DB error (${res.status}): ${raw}`);
  }
  return (raw ? JSON.parse(raw) : null) as T;
}

async function logAudit(accountKey: string, igUserId: string, action: string, status: string, detail = "") {
  try {
    await pgRest("cliper_ig_audit_log", {
      method: "POST",
      body: {
        account_key: accountKey,
        ig_user_id: igUserId,
        action,
        status,
        detail: detail.slice(0, 1000),
      },
    });
  } catch (err) {
    console.warn("Audit log write failed:", err);
  }
}

// ---- OAuth Config & Helpers ----

function getOAuthSettings() {
  const igAppId = normalizeAppId(env("INSTAGRAM_APP_ID"), "INSTAGRAM_APP_ID");
  const igAppSecret = env("INSTAGRAM_APP_SECRET");
  const metaAppId = normalizeAppId(env("META_APP_ID"), "META_APP_ID");
  const metaAppSecret = env("META_APP_SECRET");
  const unifiedConfigId = env("INSTAGRAM_UNIFIED_CONFIG_ID");
  const graphVersion = /^v\d+\.\d+$/.test(env("INSTAGRAM_GRAPH_VERSION"))
    ? env("INSTAGRAM_GRAPH_VERSION")
    : DEFAULT_GRAPH_VERSION;
  const envScopes = env("INSTAGRAM_SCOPES")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const scopes = envScopes.length ? envScopes : INSTAGRAM_LOGIN_SCOPES;
  const baseUrl = publicFunctionBaseUrl();
  const callbackUrl = env("INSTAGRAM_REDIRECT_URI") || `${baseUrl}/ig/callback`;
  const fbCallbackUrl = env("INSTAGRAM_FB_REDIRECT_URI") || callbackUrl;
  return {
    igAppId,
    igAppSecret,
    metaAppId,
    metaAppSecret,
    unifiedConfigId,
    graphVersion,
    scopes,
    baseUrl,
    callbackUrl,
    fbCallbackUrl,
    webhookVerifyToken: env("INSTAGRAM_WEBHOOK_VERIFY_TOKEN"),
  };
}

function resolveLoginType(cfg: ReturnType<typeof getOAuthSettings>, requested: string): "instagram" | "facebook" | "unified" {
  const req = (requested || "auto").trim().toLowerCase();
  const igReady = Boolean(cfg.igAppId && cfg.igAppSecret);
  const metaReady = Boolean(cfg.metaAppId && cfg.metaAppSecret);
  const unifiedReady = Boolean(metaReady && cfg.unifiedConfigId);

  if (!req || req === "auto") {
    if (igReady) return "instagram";
    if (unifiedReady) return "unified";
    if (metaReady) return "facebook";
    throw new Error("Instagram/Meta OAuth credentials are not configured in Supabase secrets");
  }
  if (req === "instagram") {
    if (!cfg.igAppId) {
      throw new Error(
        cfg.metaAppId
          ? "Instagram Login requires INSTAGRAM_APP_ID (not META_APP_ID)."
          : "INSTAGRAM_APP_ID is not configured.",
      );
    }
    if (!cfg.igAppSecret) throw new Error("INSTAGRAM_APP_SECRET is not configured.");
    return "instagram";
  }
  if (req === "facebook" || req === "unified") {
    if (!cfg.metaAppId || !cfg.metaAppSecret) throw new Error("META_APP_ID and META_APP_SECRET are required.");
    if (req === "unified" && !cfg.unifiedConfigId) throw new Error("INSTAGRAM_UNIFIED_CONFIG_ID is required.");
    return req;
  }
  throw new Error(`Unsupported login_type: ${requested}`);
}

function buildOAuthUrl(cfg: ReturnType<typeof getOAuthSettings>, loginType: "instagram" | "facebook" | "unified", state: string): { authUrl: string; redirectUri: string } {
  if (loginType === "facebook" || loginType === "unified") {
    const redirectUri = cfg.fbCallbackUrl;
    const url = new URL(`https://www.facebook.com/${cfg.graphVersion}/dialog/oauth`);
    url.searchParams.set("client_id", cfg.metaAppId);
    url.searchParams.set("redirect_uri", redirectUri);
    url.searchParams.set("state", state);
    url.searchParams.set("response_type", "code");
    if (loginType === "unified" || cfg.unifiedConfigId) {
      url.searchParams.set("config_id", cfg.unifiedConfigId);
      url.searchParams.set("override_default_response_type", "true");
    } else {
      url.searchParams.set("scope", FACEBOOK_LOGIN_SCOPES.join(","));
    }
    const authUrl = url.toString();
    console.info("Generated Meta OAuth authorization URL:", authUrl);
    return { authUrl, redirectUri };
  }

  const redirectUri = cfg.callbackUrl;
  const parsed = new URL(redirectUri);
  if (parsed.protocol !== "https:") {
    throw new Error("Instagram Login Redirect URI must be https://");
  }
  const url = new URL("https://www.instagram.com/oauth/authorize");
  url.searchParams.set("enable_fb_login", "0");
  url.searchParams.set("force_authentication", "1");
  url.searchParams.set("client_id", cfg.igAppId);
  url.searchParams.set("redirect_uri", redirectUri);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("scope", cfg.scopes.join(","));
  url.searchParams.set("state", state);
  const authUrl = url.toString();
  console.info("Generated Instagram OAuth authorization URL:", authUrl);
  return { authUrl, redirectUri };
}

async function igFetch(url: string, init: RequestInit = {}): Promise<Record<string, unknown>> {
  const res = await fetch(url, init);
  const text = await res.text();
  let body: Record<string, unknown>;
  try {
    body = JSON.parse(text);
  } catch {
    throw new Error(`Instagram returned non-JSON (HTTP ${res.status}): ${text.slice(0, 200)}`);
  }
  if (!res.ok || body.error) {
    const err = body.error as Record<string, unknown> | string | undefined;
    if (err && typeof err === "object") {
      throw new Error(`Instagram API error ${err.code ?? res.status}: ${err.message ?? body.error_message ?? "Unknown error"}`);
    }
    throw new Error(`Instagram API error (${res.status}): ${body.error_message ?? err ?? "Unknown error"}`);
  }
  return body;
}

async function allocateAccountKey(desired: string, igUserId: string): Promise<string> {
  const existing = await pgRest<Array<{ account_key: string }>>(
    `cliper_ig_accounts?ig_user_id=eq.${encodeURIComponent(igUserId)}&select=account_key&limit=1`,
  );
  if (existing.length) return existing[0].account_key;
  const base = slugifyAccountKey(desired);
  let candidate = base;
  let idx = 2;
  while (true) {
    const taken = await pgRest<Array<{ account_key: string }>>(
      `cliper_ig_accounts?account_key=eq.${encodeURIComponent(candidate)}&select=account_key&limit=1`,
    );
    if (!taken.length) return candidate;
    const suffix = `_${idx}`;
    candidate = base.slice(0, 48 - suffix.length) + suffix;
    idx++;
  }
}

async function upsertAccount(input: {
  igUserId: string;
  accessToken: string;
  username?: string;
  name?: string;
  accountType?: string;
  profilePictureUrl?: string;
  followersCount?: number;
  mediaCount?: number;
  loginType: string;
  pageId?: string;
  tokenType?: string;
  scopes: string[];
  tokenExpiresAt: number | null;
  desiredKey?: string;
  niche?: string;
  tags?: string[];
}) {
  const accountKey = await allocateAccountKey(input.desiredKey || input.username || input.igUserId, input.igUserId);
  const nowSec = Math.floor(Date.now() / 1000);
  const row = {
    account_key: accountKey,
    ig_user_id: input.igUserId,
    username: input.username || "",
    name: input.name || "",
    account_type: input.accountType || "BUSINESS",
    profile_picture_url: input.profilePictureUrl || "",
    followers_count: input.followersCount || 0,
    media_count: input.mediaCount || 0,
    login_type: input.loginType,
    page_id: input.pageId || "",
    access_token: input.accessToken,
    token_type: input.tokenType || "bearer",
    scopes: input.scopes,
    token_expires_at: input.tokenExpiresAt,
    last_refreshed_at: nowSec,
    status: "active",
    last_error: "",
    niche: (input.niche || "").trim().slice(0, 64),
    tags: Array.from(new Set((input.tags || []).map((t) => t.trim()).filter(Boolean))),
    updated_at: new Date().toISOString(),
  };
  await pgRest("cliper_ig_accounts?on_conflict=ig_user_id", {
    method: "POST",
    prefer: "resolution=merge-duplicates",
    body: row,
  });
  await logAudit(accountKey, input.igUserId, "oauth_connect", "ok", `Connected @${row.username || input.igUserId} via ${input.loginType}`);
  return {
    account_key: accountKey,
    ig_user_id: input.igUserId,
    username: row.username,
    name: row.name,
    account_type: row.account_type,
    login_type: row.login_type,
  };
}

function requireSyncAuth(req: Request): Response | null {
  const expected = env("CLIPER_SYNC_SECRET");
  if (!expected) {
    return jsonResponse({ detail: "CLIPER_SYNC_SECRET is not configured on Supabase" }, 503);
  }
  const authHeader = req.headers.get("authorization") || "";
  const bearer = authHeader.toLowerCase().startsWith("bearer ") ? authHeader.slice(7).trim() : "";
  const headerKey = (req.headers.get("x-cliper-key") || "").trim();
  const provided = headerKey || bearer;
  if (!timingSafeEqual(provided, expected)) {
    return jsonResponse({ detail: "Unauthorized" }, 401);
  }
  return null;
}

function graphBase(loginType: string, version: string): string {
  const host = loginType === "facebook" || loginType === "unified" ? "graph.facebook.com" : "graph.instagram.com";
  return `https://${host}/${version}`;
}

async function waitForContainer(base: string, containerId: string, token: string): Promise<void> {
  const deadline = Date.now() + 90_000;
  while (Date.now() < deadline) {
    const res = await igFetch(`${base}/${containerId}?fields=status_code,status`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    const status = String(res.status_code || "");
    if (status === "FINISHED" || status === "PUBLISHED") return;
    if (status === "ERROR" || status === "EXPIRED") {
      throw new Error(`Instagram container failed (${res.status || status})`);
    }
    await new Promise((r) => setTimeout(r, 2500));
  }
  throw new Error("Instagram media processing timed out");
}

function normalizeRoutePath(pathname: string): string {
  let p = pathname.replace(/^\/functions\/v1/, "");
  if (p === "/cliper-ig" || p === "/cliper-ig/") return "/";
  if (p.startsWith("/cliper-ig/")) p = p.slice("/cliper-ig".length);
  return p || "/";
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    return jsonResponse({ ok: true });
  }

  const reqUrl = new URL(req.url);
  const path = normalizeRoutePath(reqUrl.pathname);
  const cfg = getOAuthSettings();

  try {
    // 1. Health & Public Metadata
    if ((path === "/" || path === "/api/health") && req.method === "GET") {
      if (path === "/api/health") {
        const denied = requireSyncAuth(req);
        if (denied) return denied;
      }
      const rows = await pgRest<Array<{ status: string }>>("cliper_ig_accounts?select=status");
      const total = rows.length;
      const active = rows.filter((r) => r.status === "active").length;
      return jsonResponse({
        ok: true,
        service: "cliper-ig",
        ig_login_ready: Boolean(cfg.igAppId && cfg.igAppSecret),
        meta_login_ready: Boolean(cfg.metaAppId && cfg.metaAppSecret),
        unified_login_ready: Boolean(cfg.metaAppId && cfg.metaAppSecret && cfg.unifiedConfigId),
        accounts: { total, active },
        endpoints: {
          connect_url: `${cfg.baseUrl}/ig/connect`,
          authorize_url: `${cfg.baseUrl}/ig/authorize`,
          callback_url: cfg.callbackUrl,
          deauth_url: `${cfg.baseUrl}/ig/deauth`,
          data_deletion_url: `${cfg.baseUrl}/ig/delete`,
          data_deletion_instructions_url: `${cfg.baseUrl}/ig/data-deletion`,
          webhook_url: `${cfg.baseUrl}/ig/webhook`,
          privacy_url: `${cfg.baseUrl}/ig/privacy`,
          terms_url: `${cfg.baseUrl}/ig/terms`,
        },
      });
    }

    // 2. Public Connect Entry (/ig/connect) -> redirects external creators straight into OAuth
    if (path === "/ig/connect" && req.method === "GET") {
      if (reqUrl.searchParams.get("format") === "json") {
        const rows = await pgRest<Array<{ status: string }>>("cliper_ig_accounts?select=status");
        return jsonResponse({
          ok: true,
          connected_count: rows.length,
          ig_login_ready: Boolean(cfg.igAppId && cfg.igAppSecret),
          meta_login_ready: Boolean(cfg.metaAppId && cfg.metaAppSecret),
          authorize_url: `${cfg.baseUrl}/ig/authorize`,
          callback_url: cfg.callbackUrl,
        });
      }
      const target = new URL(`${cfg.baseUrl}/ig/authorize`);
      for (const k of ["account", "niche", "tags", "login_type", "return_to"]) {
        const v = reqUrl.searchParams.get(k);
        if (v) target.searchParams.set(k, v);
      }
      return redirectResponse(target.toString());
    }

    // 3. Start OAuth (/ig/authorize)
    if (path === "/ig/authorize" && req.method === "GET") {
      const requestedType = reqUrl.searchParams.get("login_type") || "auto";
      const loginType = resolveLoginType(cfg, requestedType);
      const accountKey = slugifyAccountKey(reqUrl.searchParams.get("account") || "");
      const rawAccount = (reqUrl.searchParams.get("account") || "").trim();
      const niche = (reqUrl.searchParams.get("niche") || "").trim().slice(0, 64);
      const rawTags = (reqUrl.searchParams.get("tags") || "").split(",").map((s) => s.trim()).filter(Boolean);
      if (niche) rawTags.push(niche);
      const returnTo = safeReturnTo(reqUrl.searchParams.get("return_to") || "");

      const randBytes = new Uint8Array(24);
      crypto.getRandomValues(randBytes);
      const state = Array.from(randBytes, (b) => b.toString(16).padStart(2, "0")).join("");
      const { authUrl, redirectUri } = buildOAuthUrl(cfg, loginType, state);

      // Clean expired states and persist new state
      const nowIso = new Date().toISOString();
      await pgRest(`cliper_ig_oauth_states?expires_at=lt.${encodeURIComponent(nowIso)}`, { method: "DELETE" });
      await pgRest("cliper_ig_oauth_states", {
        method: "POST",
        body: {
          state,
          account_key: rawAccount ? accountKey : "",
          niche,
          tags: Array.from(new Set(rawTags)),
          login_type: loginType,
          redirect_uri: redirectUri,
          return_to: returnTo,
          expires_at: new Date(Date.now() + 15 * 60 * 1000).toISOString(),
        },
      });

      if (reqUrl.searchParams.get("format") === "json") {
        return jsonResponse({ auth_url: authUrl, redirect_uri: redirectUri, login_type: loginType });
      }
      return redirectResponse(authUrl);
    }

    // 4. OAuth Callback (/ig/callback)
    if (path === "/ig/callback" && req.method === "GET") {
      const err = reqUrl.searchParams.get("error") || "";
      const errMsg =
        reqUrl.searchParams.get("error_description") ||
        reqUrl.searchParams.get("error_message") ||
        reqUrl.searchParams.get("error_reason") ||
        err;
      if (err || errMsg) {
        return textResponse(`Instagram connection cancelled or failed: ${errMsg}`, 400);
      }

      const code = (reqUrl.searchParams.get("code") || "").trim();
      const state = (reqUrl.searchParams.get("state") || "").trim();
      if (!code || !state) {
        return textResponse("Missing OAuth code or state parameter.", 400);
      }

      const states = await pgRest<
        Array<{
          state: string;
          account_key: string;
          niche: string;
          tags: string[];
          login_type: string;
          redirect_uri: string;
          return_to: string;
          expires_at: string;
        }>
      >(`cliper_ig_oauth_states?state=eq.${encodeURIComponent(state)}&limit=1`);

      if (!states.length) {
        return textResponse("Expired or invalid OAuth session. Please restart login from /ig/connect.", 400);
      }
      const st = states[0];
      await pgRest(`cliper_ig_oauth_states?state=eq.${encodeURIComponent(state)}`, { method: "DELETE" });
      if (new Date(st.expires_at).getTime() < Date.now()) {
        return textResponse("OAuth session expired. Please restart login from /ig/connect.", 400);
      }

      const returnTo = safeReturnTo(st.return_to || "");
      const failRedirectOrText = (msg: string) => {
        if (returnTo) {
          const u = new URL(returnTo);
          u.searchParams.set("ok", "0");
          u.searchParams.set("error", msg);
          return redirectResponse(u.toString());
        }
        return textResponse(`Instagram authorization failed: ${msg}`, 400);
      };

      try {
        const savedAccounts: Array<Record<string, unknown>> = [];
        if (st.login_type === "facebook" || st.login_type === "unified") {
          const isUnified = st.login_type === "unified";
          const tokenUrl = new URL(`https://graph.facebook.com/${cfg.graphVersion}/oauth/access_token`);
          tokenUrl.searchParams.set("client_id", cfg.metaAppId);
          tokenUrl.searchParams.set("redirect_uri", st.redirect_uri || cfg.fbCallbackUrl);
          tokenUrl.searchParams.set("client_secret", cfg.metaAppSecret);
          tokenUrl.searchParams.set("code", code);
          const shortRes = await igFetch(tokenUrl.toString());
          const shortToken = String(shortRes.access_token || "");
          if (!shortToken) throw new Error("Meta did not return an access token");

          let longToken = shortToken;
          let expiresAt: number | null = null;
          if (!isUnified) {
            const longUrl = new URL(`https://graph.facebook.com/${cfg.graphVersion}/oauth/access_token`);
            longUrl.searchParams.set("grant_type", "fb_exchange_token");
            longUrl.searchParams.set("client_id", cfg.metaAppId);
            longUrl.searchParams.set("client_secret", cfg.metaAppSecret);
            longUrl.searchParams.set("fb_exchange_token", shortToken);
            const longRes = await igFetch(longUrl.toString());
            longToken = String(longRes.access_token || shortToken);
            expiresAt = Math.floor(Date.now() / 1000) + Number(longRes.expires_in || 5184000);
          }

          const pagesRes = await igFetch(
            `https://graph.facebook.com/${cfg.graphVersion}/me/accounts?fields=id,name,instagram_business_account{id,username,name,profile_picture_url,followers_count,media_count}&limit=100`,
            { headers: { Authorization: `Bearer ${longToken}` } },
          );
          const pages = (pagesRes.data as Array<Record<string, unknown>>) || [];
          for (let i = 0; i < pages.length; i++) {
            const ig = pages[i].instagram_business_account as Record<string, unknown> | undefined;
            if (!ig?.id) continue;
            const saved = await upsertAccount({
              igUserId: String(ig.id),
              accessToken: longToken,
              username: String(ig.username || ""),
              name: String(ig.name || pages[i].name || ""),
              accountType: "BUSINESS",
              profilePictureUrl: String(ig.profile_picture_url || ""),
              followersCount: Number(ig.followers_count || 0),
              mediaCount: Number(ig.media_count || 0),
              loginType: st.login_type,
              pageId: String(pages[i].id || ""),
              scopes: FACEBOOK_LOGIN_SCOPES,
              tokenExpiresAt: expiresAt,
              desiredKey: i === 0 ? st.account_key : "",
              niche: st.niche,
              tags: Array.isArray(st.tags) ? st.tags : [],
            });
            savedAccounts.push(saved);
          }
          if (!savedAccounts.length) {
            throw new Error("No Instagram Professional account linked to a Facebook Page was granted.");
          }
        } else {
          if (!cfg.igAppId || !cfg.igAppSecret) {
            throw new Error("INSTAGRAM_APP_ID and INSTAGRAM_APP_SECRET must be set on Supabase.");
          }
          const cleanCode = code.endsWith("#_") ? code.slice(0, -2) : code;
          const form = new URLSearchParams({
            client_id: cfg.igAppId,
            client_secret: cfg.igAppSecret,
            grant_type: "authorization_code",
            redirect_uri: st.redirect_uri || cfg.callbackUrl,
            code: cleanCode,
          });
          const shortRes = await igFetch("https://api.instagram.com/oauth/access_token", {
            method: "POST",
            headers: { "content-type": "application/x-www-form-urlencoded" },
            body: form.toString(),
          });
          const shortToken = String(shortRes.access_token || "");
          if (!shortToken) throw new Error("Instagram did not return a short-lived access token");

          const longUrl = new URL("https://graph.instagram.com/access_token");
          longUrl.searchParams.set("grant_type", "ig_exchange_token");
          longUrl.searchParams.set("client_secret", cfg.igAppSecret);
          longUrl.searchParams.set("access_token", shortToken);
          const longRes = await igFetch(longUrl.toString());
          const longToken = String(longRes.access_token || shortToken);
          const expiresAt = Math.floor(Date.now() / 1000) + Number(longRes.expires_in || 5184000);

          const profile = await igFetch(
            `https://graph.instagram.com/${cfg.graphVersion}/me?fields=user_id,username,name,account_type,profile_picture_url,followers_count,media_count`,
            { headers: { Authorization: `Bearer ${longToken}` } },
          );
          const igUserId = String(profile.user_id || profile.id || shortRes.user_id || "");
          if (!igUserId) throw new Error("Could not resolve Instagram user ID from profile");

          const saved = await upsertAccount({
            igUserId,
            accessToken: longToken,
            username: String(profile.username || ""),
            name: String(profile.name || ""),
            accountType: String(profile.account_type || "BUSINESS"),
            profilePictureUrl: String(profile.profile_picture_url || ""),
            followersCount: Number(profile.followers_count || 0),
            mediaCount: Number(profile.media_count || 0),
            loginType: "instagram",
            tokenType: String(longRes.token_type || "bearer"),
            scopes: cfg.scopes,
            tokenExpiresAt: expiresAt,
            desiredKey: st.account_key,
            niche: st.niche,
            tags: Array.isArray(st.tags) ? st.tags : [],
          });
          savedAccounts.push(saved);
        }

        if (returnTo) {
          const first = savedAccounts[0];
          const u = new URL(returnTo);
          u.searchParams.set("ok", "1");
          u.searchParams.set("account_key", String(first.account_key || ""));
          u.searchParams.set("username", String(first.username || ""));
          u.searchParams.set("ig_user_id", String(first.ig_user_id || ""));
          return redirectResponse(u.toString());
        }

        if (reqUrl.searchParams.get("format") === "json") {
          return jsonResponse({ ok: true, accounts: savedAccounts });
        }

        const lines = savedAccounts.map((a) => `- @${a.username || a.account_key} (ID: ${a.ig_user_id})`).join("\n");
        return textResponse(
          `Instagram Connected!\n\n${lines}\n\nYour account is now authorized for Cliper Studio. You can close this tab.`,
        );
      } catch (exc) {
        return failRedirectOrText((exc as Error).message);
      }
    }

    // 5. Meta Compliance & Webhooks
    const serveLegalDoc = async (slug: string, fallback: string) => {
      try {
        const docs = await pgRest<Array<{ content_markdown: string; content_html: string }>>(
          `cliper_ig_legal_docs?slug=eq.${encodeURIComponent(slug)}&select=content_markdown,content_html&limit=1`,
        );
        if (docs.length) {
          if (reqUrl.searchParams.get("format") === "html") {
            return new Response(docs[0].content_html, {
              status: 200,
              headers: { "content-type": "text/html; charset=utf-8", "cache-control": "public, max-age=300" },
            });
          }
          return textResponse(docs[0].content_markdown);
        }
      } catch (err) {
        console.warn(`Legal doc (${slug}) DB lookup failed:`, err);
      }
      return textResponse(fallback);
    };

    if (path === "/ig/privacy" && req.method === "GET") {
      return await serveLegalDoc(
        "privacy-policy",
        "Privacy Policy — Cliper Studio\nContact: manojshirol48@gmail.com",
      );
    }

    if (path === "/ig/terms" && req.method === "GET") {
      return await serveLegalDoc(
        "terms-of-service",
        "Terms of Service — Cliper Studio\nContact: manojshirol48@gmail.com",
      );
    }

    if ((path === "/ig/data-deletion" || (path === "/ig/delete" && req.method === "GET")) && req.method === "GET") {
      return await serveLegalDoc(
        "data-deletion",
        "User Data Deletion Instructions — Cliper Studio\nDisconnect inside Cliper Studio or remove the app in Meta/Instagram settings. Contact: manojshirol48@gmail.com",
      );
    }

    if (path === "/ig/deauth" && req.method === "POST") {
      const form = await req.formData();
      const signedReq = String(form.get("signed_request") || "");
      const secret = cfg.igAppSecret || cfg.metaAppSecret;
      const data = await verifySignedRequest(signedReq, secret);
      const userId = String(data.user_id || "");
      if (userId) {
        await pgRest(`cliper_ig_accounts?ig_user_id=eq.${encodeURIComponent(userId)}`, {
          method: "PATCH",
          body: { status: "deauthorized", last_error: "User revoked app access", updated_at: new Date().toISOString() },
        });
        await logAudit("", userId, "deauth", "ok", "Deauthorized by Meta callback");
      }
      return jsonResponse({ ok: true });
    }

    if (path === "/ig/delete" && req.method === "POST") {
      const form = await req.formData();
      const signedReq = String(form.get("signed_request") || "");
      const secret = cfg.igAppSecret || cfg.metaAppSecret;
      const data = await verifySignedRequest(signedReq, secret);
      const userId = String(data.user_id || "");
      const bytes = new Uint8Array(8);
      crypto.getRandomValues(bytes);
      const code = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
      if (userId) {
        await pgRest(`cliper_ig_accounts?ig_user_id=eq.${encodeURIComponent(userId)}`, { method: "DELETE" });
        await logAudit("", userId, "data_deletion", "ok", `Deleted via callback code=${code}`);
      }
      return jsonResponse({
        url: `${cfg.baseUrl}/ig/delete/status/${code}`,
        confirmation_code: code,
      });
    }

    if (path.startsWith("/ig/delete/status/") && req.method === "GET") {
      const code = path.slice("/ig/delete/status/".length);
      if (!/^[0-9a-f]{16}$/.test(code)) return textResponse("Invalid deletion status code", 404);
      return textResponse(`Data Deletion Completed\nConfirmation code: ${code}\nAll stored Instagram tokens and metadata have been removed.`);
    }

    if (path === "/ig/webhook" && req.method === "GET") {
      const mode = reqUrl.searchParams.get("hub.mode") || "";
      const tokenIn = reqUrl.searchParams.get("hub.verify_token") || "";
      const challenge = reqUrl.searchParams.get("hub.challenge") || "";
      if (mode === "subscribe" && cfg.webhookVerifyToken && timingSafeEqual(tokenIn, cfg.webhookVerifyToken)) {
        return textResponse(challenge);
      }
      return textResponse("Invalid webhook verification token", 403);
    }

    if (path === "/ig/webhook" && req.method === "POST") {
      const rawBytes = new Uint8Array(await req.arrayBuffer());
      const secret = cfg.igAppSecret || cfg.metaAppSecret;
      const sig = req.headers.get("x-hub-signature-256") || "";
      if (secret) {
        const expectedBytes = await hmacSha256Bytes(secret, rawBytes);
        const expected = "sha256=" + Array.from(expectedBytes, (b) => b.toString(16).padStart(2, "0")).join("");
        if (!timingSafeEqual(sig, expected)) return textResponse("Invalid webhook signature", 403);
      }
      const payload = JSON.parse(new TextDecoder().decode(rawBytes));
      for (const entry of payload.entry || []) {
        await logAudit("", String(entry.id || ""), "webhook", "ok", JSON.stringify(entry).slice(0, 900));
      }
      return jsonResponse({ ok: true });
    }

    // 6. Authenticated Light-Task Creator & Publishing APIs
    if (path === "/api/accounts" && req.method === "GET") {
      const denied = requireSyncAuth(req);
      if (denied) return denied;
      const includeTokens = reqUrl.searchParams.get("include_tokens") === "1";
      const rows = await pgRest<Array<Record<string, unknown>>>("cliper_ig_accounts?order=updated_at.desc&limit=500");
      const accounts = rows.map((r) => {
        const tok = String(r.access_token || "");
        const base = { ...r, token_preview: maskToken(tok), token_configured: Boolean(tok) };
        if (!includeTokens) delete (base as Record<string, unknown>).access_token;
        return base;
      });
      return jsonResponse({ ok: true, accounts, count: accounts.length });
    }

    if (path.startsWith("/api/accounts/") && req.method === "DELETE") {
      const denied = requireSyncAuth(req);
      if (denied) return denied;
      const key = decodeURIComponent(path.slice("/api/accounts/".length));
      await pgRest(`cliper_ig_accounts?account_key=eq.${encodeURIComponent(key)}`, { method: "DELETE" });
      return jsonResponse({ ok: true });
    }

    if (path === "/api/publish" && req.method === "POST") {
      const denied = requireSyncAuth(req);
      if (denied) return denied;
      const body = (await req.json()) as {
        account?: string;
        media_kind?: string;
        media_urls?: string[];
        caption?: string;
        share_to_feed?: boolean;
        cover_url?: string;
        alt_text?: string;
      };
      const account = (body.account || "").trim().replace(/^@/, "").toLowerCase();
      if (!account) return jsonResponse({ detail: "account is required" }, 400);
      const mediaUrls = (body.media_urls || []).map((u) => u.trim()).filter(Boolean);
      if (!mediaUrls.length) return jsonResponse({ detail: "media_urls (HTTPS) is required for light-task Supabase publishing" }, 400);

      const rows = await pgRest<Array<Record<string, unknown>>>(
        `cliper_ig_accounts?or=(account_key.eq.${encodeURIComponent(account)},username.ilike.${encodeURIComponent(account)},ig_user_id.eq.${encodeURIComponent(account)})&limit=1`,
      );
      if (!rows.length) return jsonResponse({ detail: `Account '${account}' not found in Supabase` }, 404);
      const acc = rows[0];
      if (acc.status === "deauthorized") return jsonResponse({ detail: "Account is deauthorized" }, 400);

      const token = String(acc.access_token);
      const igUserId = String(acc.ig_user_id);
      const loginType = String(acc.login_type || "instagram");
      const base = graphBase(loginType, cfg.graphVersion);
      const kind = (body.media_kind || "").toUpperCase();
      const caption = body.caption || "";

      const createContainer = async (params: Record<string, string>) => {
        const res = await igFetch(`${base}/${igUserId}/media`, {
          method: "POST",
          headers: { Authorization: `Bearer ${token}`, "content-type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams(params).toString(),
        });
        return String(res.id);
      };

      let containerId = "";
      if (kind === "STORIES") {
        containerId = await createContainer({ media_type: "STORIES", image_url: mediaUrls[0] });
      } else if (mediaUrls.length > 1 || kind === "CAROUSEL") {
        if (mediaUrls.length < 2 || mediaUrls.length > 10) {
          return jsonResponse({ detail: "Carousel requires 2 to 10 HTTPS media_urls" }, 400);
        }
        const childIds: string[] = [];
        for (const u of mediaUrls) {
          const isVideo = u.toLowerCase().split("?")[0].endsWith(".mp4");
          const cid = await createContainer(
            isVideo ? { media_type: "VIDEO", video_url: u, is_carousel_item: "true" } : { image_url: u, is_carousel_item: "true" },
          );
          await waitForContainer(base, cid, token);
          childIds.push(cid);
        }
        containerId = await createContainer({ media_type: "CAROUSEL", children: childIds.join(","), caption });
      } else if (kind === "REELS" || mediaUrls[0].toLowerCase().split("?")[0].endsWith(".mp4")) {
        const p: Record<string, string> = {
          media_type: "REELS",
          video_url: mediaUrls[0],
          caption,
          share_to_feed: body.share_to_feed === false ? "false" : "true",
        };
        if (body.cover_url) p.cover_url = body.cover_url;
        containerId = await createContainer(p);
      } else {
        const p: Record<string, string> = { image_url: mediaUrls[0], caption };
        if (body.alt_text) p.alt_text = body.alt_text;
        containerId = await createContainer(p);
      }

      await waitForContainer(base, containerId, token);
      const pub = await igFetch(`${base}/${igUserId}/media_publish`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ creation_id: containerId }).toString(),
      });
      const mediaId = String(pub.id || "");
      await logAudit(String(acc.account_key), igUserId, "supabase_publish", "ok", `media_id=${mediaId}`);
      return jsonResponse({ ok: true, media_id: mediaId, account_key: acc.account_key });
    }

    if (path === "/api/refresh-tokens" && req.method === "POST") {
      const denied = requireSyncAuth(req);
      if (denied) return denied;
      const nowSec = Math.floor(Date.now() / 1000);
      const dueThreshold = nowSec + 14 * 86400;
      const rows = await pgRest<Array<Record<string, unknown>>>(
        `cliper_ig_accounts?status=eq.active&login_type=eq.instagram&token_expires_at=lte.${dueThreshold}`,
      );
      let refreshed = 0;
      let failed = 0;
      for (const r of rows) {
        try {
          const u = new URL("https://graph.instagram.com/refresh_access_token");
          u.searchParams.set("grant_type", "ig_refresh_token");
          u.searchParams.set("access_token", String(r.access_token));
          const res = await igFetch(u.toString());
          const newTok = String(res.access_token || "");
          const exp = nowSec + Number(res.expires_in || 5184000);
          await pgRest(`cliper_ig_accounts?account_key=eq.${encodeURIComponent(String(r.account_key))}`, {
            method: "PATCH",
            body: { access_token: newTok, token_expires_at: exp, last_refreshed_at: nowSec, updated_at: new Date().toISOString() },
          });
          refreshed++;
        } catch (exc) {
          failed++;
          await logAudit(String(r.account_key), String(r.ig_user_id), "token_refresh", "error", (exc as Error).message);
        }
      }
      return jsonResponse({ ok: true, checked: rows.length, refreshed, failed });
    }

    if (path === "/api/events" && req.method === "GET") {
      const denied = requireSyncAuth(req);
      if (denied) return denied;
      const events = await pgRest("cliper_ig_audit_log?order=created_at.desc&limit=50");
      return jsonResponse({ ok: true, events });
    }

    return jsonResponse({ detail: `Not found: ${req.method} ${path}` }, 404);
  } catch (exc) {
    console.error("cliper-ig error:", exc);
    return jsonResponse({ detail: (exc as Error).message || "Internal error" }, 400);
  }
});
