import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Copy,
  ExternalLink,
  Instagram,
  KeyRound,
  MessageSquare,
  Plus,
  RefreshCw,
  Send,
  Settings2,
  Trash2,
} from "lucide-react";
import { api } from "./api";
import type {
  InstagramAccountsResponse,
  InstagramAppConfig,
  InstagramOAuthAccount,
} from "./types";
import {
  Button,
  Empty,
  ErrorBox,
  Field,
  Modal,
  PageHeading,
  useStudio,
} from "./ui";

type AccountTab = "publish" | "media" | "insights" | "messages";

export default function InstagramHub() {
  const { notify } = useStudio();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [selected, setSelected] = useState<InstagramOAuthAccount | null>(null);
  const [accountTab, setAccountTab] = useState<AccountTab>("publish");
  const [configModal, setConfigModal] = useState(false);
  const [bulkModal, setBulkModal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [authPopupError, setAuthPopupError] = useState("");

  // App credentials state
  const [igAppId, setIgAppId] = useState("");
  const [igAppSecret, setIgAppSecret] = useState("");
  const [metaAppId, setMetaAppId] = useState("");
  const [metaAppSecret, setMetaAppSecret] = useState("");
  const [unifiedConfigId, setUnifiedConfigId] = useState("");
  const [redirectUri, setRedirectUri] = useState("");
  const [fbRedirectUri, setFbRedirectUri] = useState("");
  const [publicMediaUrl, setPublicMediaUrl] = useState("");
  const [webhookToken, setWebhookToken] = useState("");

  // Single publish / schedule state
  const [postMediaKind, setPostMediaKind] = useState("REELS");
  const [postPaths, setPostPaths] = useState("");
  const [postUrls, setPostUrls] = useState("");
  const [postCaption, setPostCaption] = useState("");
  const [postScheduleAt, setPostScheduleAt] = useState("");

  // Bulk schedule state
  const [bulkAccounts, setBulkAccounts] = useState<string[]>([]);
  const [bulkTag, setBulkTag] = useState("");
  const [bulkPaths, setBulkPaths] = useState("");
  const [bulkUrls, setBulkUrls] = useState("");
  const [bulkCaption, setBulkCaption] = useState("");
  const [bulkStartAt, setBulkStartAt] = useState("");
  const [bulkStagger, setBulkStagger] = useState("60");

  // Comments & DM state
  const [activeMediaId, setActiveMediaId] = useState("");
  const [replyText, setReplyText] = useState<Record<string, string>>({});
  const [dmRecipient, setDmRecipient] = useState("");
  const [dmText, setDmText] = useState("");

  const cfgQuery = useQuery({
    queryKey: ["instagram-config"],
    queryFn: () => api<InstagramAppConfig>("/instagram/config"),
  });

  const accountsQuery = useQuery({
    queryKey: ["instagram-accounts", search, statusFilter],
    queryFn: () =>
      api<InstagramAccountsResponse>(
        `/instagram/accounts?search=${encodeURIComponent(search)}&status=${encodeURIComponent(statusFilter)}&limit=500`,
      ),
  });

  const mediaQuery = useQuery({
    queryKey: ["instagram-media", selected?.account_key],
    enabled: Boolean(selected && accountTab === "media"),
    queryFn: () =>
      api<{ data?: Array<Record<string, unknown>> }>(
        `/instagram/accounts/${selected?.account_key}/media?limit=15`,
      ),
  });

  const commentsQuery = useQuery({
    queryKey: ["instagram-comments", selected?.account_key, activeMediaId],
    enabled: Boolean(selected && activeMediaId && accountTab === "media"),
    queryFn: () =>
      api<{ data?: Array<Record<string, unknown>> }>(
        `/instagram/accounts/${selected?.account_key}/media/${activeMediaId}/comments`,
      ),
  });

  const insightsQuery = useQuery({
    queryKey: ["instagram-insights", selected?.account_key],
    enabled: Boolean(selected && accountTab === "insights"),
    queryFn: () =>
      api<{ data?: Array<Record<string, unknown>> }>(
        `/instagram/accounts/${selected?.account_key}/insights?period=day`,
      ),
  });

  const convosQuery = useQuery({
    queryKey: ["instagram-convos", selected?.account_key],
    enabled: Boolean(selected && accountTab === "messages"),
    queryFn: () =>
      api<{ data?: Array<Record<string, unknown>> }>(
        `/instagram/accounts/${selected?.account_key}/conversations`,
      ),
  });

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.data?.type === "INSTAGRAM_AUTH_SUCCESS") {
        setAuthPopupError("");
        notify("Instagram account connected via OAuth.");
        void accountsQuery.refetch();
      } else if (event.data?.type === "INSTAGRAM_AUTH_ERROR") {
        const msg = String(event.data?.message || "Instagram OAuth failed.");
        setAuthPopupError(msg);
        notify(msg, true);
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [accountsQuery, notify]);

  function openConfigModal() {
    const c = cfgQuery.data;
    setIgAppId(c?.instagram_app_id || "");
    setIgAppSecret("");
    setMetaAppId(c?.meta_app_id || "");
    setMetaAppSecret("");
    setUnifiedConfigId(c?.unified_config_id || "");
    setRedirectUri(c?.redirect_uri || "");
    setFbRedirectUri(c?.fb_redirect_uri || "");
    setPublicMediaUrl(c?.public_media_base_url || "");
    setWebhookToken("");
    setConfigModal(true);
  }

  async function saveConfig() {
    setBusy(true);
    try {
      await api("/instagram/config", "PUT", {
        instagram_app_id: igAppId,
        ...(igAppSecret ? { instagram_app_secret: igAppSecret } : {}),
        meta_app_id: metaAppId,
        ...(metaAppSecret ? { meta_app_secret: metaAppSecret } : {}),
        unified_config_id: unifiedConfigId,
        redirect_uri: redirectUri,
        fb_redirect_uri: fbRedirectUri,
        public_media_base_url: publicMediaUrl,
        ...(webhookToken ? { webhook_verify_token: webhookToken } : {}),
      });
      setConfigModal(false);
      setAuthPopupError("");
      await cfgQuery.refetch();
      notify("Instagram Meta App configuration saved.");
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function connectPopup(
    loginType: "auto" | "instagram" | "unified" | "facebook" = "auto",
  ) {
    setAuthPopupError("");
    const cfgData = cfgQuery.data;
    if (cfgData && !cfgData.ig_login_ready && !cfgData.meta_login_ready) {
      openConfigModal();
      notify(
        "Finish saving your App ID and App Secret in Meta App Setup before logging in.",
        true,
      );
      return;
    }
    const popup = window.open("", "ig_oauth", "width=560,height=740");
    try {
      const res = await api<{ auth_url: string }>(
        `/instagram/auth-url?login_type=${loginType}`,
      );
      if (popup) {
        popup.location.href = res.auth_url;
      } else {
        window.open(res.auth_url, "_blank");
      }
    } catch (e) {
      if (popup) popup.close();
      const msg = (e as Error).message;
      setAuthPopupError(msg);
      notify(msg, true);
    }
  }

  async function refreshAllTokens() {
    setBusy(true);
    try {
      const res = await api<{
        checked: number;
        refreshed: number;
        failed: number;
      }>("/instagram/refresh-all", "POST", {});
      void accountsQuery.refetch();
      notify(
        `Refreshed ${res.refreshed}/${res.checked} expiring tokens (${res.failed} failed).`,
      );
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function syncFromSupabase() {
    setBusy(true);
    try {
      const res = await api<{ synced_count: number }>(
        "/instagram/supabase/sync",
        "POST",
        {},
      );
      void accountsQuery.refetch();
      notify(`Synced ${res.synced_count} creator account(s) from Supabase.`);
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function refreshOne(key: string) {
    setBusy(true);
    try {
      await api(`/instagram/accounts/${key}/refresh`, "POST", {});
      void accountsQuery.refetch();
      notify(`Synced @${key} profile, token & quota.`);
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function removeAccount(key: string) {
    if (!window.confirm(`Disconnect Instagram account "${key}"?`)) return;
    setBusy(true);
    try {
      await api(`/instagram/accounts/${key}`, "DELETE");
      if (selected?.account_key === key) setSelected(null);
      void accountsQuery.refetch();
      notify(`Disconnected ${key}.`);
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function submitPublish() {
    if (!selected) return;
    setBusy(true);
    try {
      const due = postScheduleAt
        ? Math.floor(new Date(postScheduleAt).getTime() / 1000)
        : undefined;
      await api("/instagram/publish", "POST", {
        account: selected.account_key,
        media_kind: postMediaKind,
        paths: postPaths
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        media_urls: postUrls
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        caption: postCaption,
        due,
      });
      setPostPaths("");
      setPostUrls("");
      setPostCaption("");
      setPostScheduleAt("");
      notify(
        due
          ? `Scheduled post for @${selected.username || selected.account_key}.`
          : `Queued immediate publish for @${selected.username || selected.account_key}.`,
      );
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function submitBulkSchedule() {
    setBusy(true);
    try {
      const startAt = bulkStartAt
        ? Math.floor(new Date(bulkStartAt).getTime() / 1000)
        : undefined;
      const res = await api<{ scheduled_count: number; batch_id: string }>(
        "/instagram/bulk-schedule",
        "POST",
        {
          accounts: bulkAccounts.length ? bulkAccounts : "all",
          tag: bulkTag,
          paths: bulkPaths
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
          media_urls: bulkUrls
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
          caption: bulkCaption,
          start_at: startAt,
          stagger_seconds: Number(bulkStagger || 0),
        },
      );
      setBulkModal(false);
      notify(
        `Bulk scheduled ${res.scheduled_count} posts (batch ${res.batch_id}).`,
      );
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function sendCommentReply(commentId: string) {
    if (!selected) return;
    const msg = (replyText[commentId] || "").trim();
    if (!msg) return;
    setBusy(true);
    try {
      await api(
        `/instagram/accounts/${selected.account_key}/comments/${commentId}/reply`,
        "POST",
        { message: msg },
      );
      setReplyText((prev) => ({ ...prev, [commentId]: "" }));
      void commentsQuery.refetch();
      notify("Reply posted.");
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function sendDm() {
    if (!selected || !dmRecipient.trim() || !dmText.trim()) return;
    setBusy(true);
    try {
      await api(
        `/instagram/accounts/${selected.account_key}/messages`,
        "POST",
        {
          recipient_id: dmRecipient.trim(),
          text: dmText.trim(),
        },
      );
      setDmText("");
      void convosQuery.refetch();
      notify("Direct message sent.");
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  function copyValue(label: string, value: string) {
    if (!value) return;
    void navigator.clipboard.writeText(value);
    notify(`Copied ${label}.`);
  }

  const cfgData = cfgQuery.data;
  const igReady = Boolean(cfgData?.ig_login_ready);
  const metaReady = Boolean(cfgData?.meta_login_ready);
  const unifiedReady = Boolean(cfgData?.unified_login_ready);
  const anyReady = igReady || metaReady;
  const warnings = cfgData?.warnings || [];

  const accounts = accountsQuery.data?.accounts || [];
  const counts = accountsQuery.data?.counts || {
    total: 0,
    active: 0,
    expiring_soon: 0,
  };
  const connectUrl =
    accountsQuery.data?.connect_url || `${window.location.origin}/ig/connect`;
  const supabaseConfigured = Boolean(
    cfgData?.supabase_configured || accountsQuery.data?.supabase_configured,
  );
  const supabaseConnectUrl =
    cfgData?.supabase_connect_url ||
    accountsQuery.data?.supabase_connect_url ||
    "";

  const primaryConnectLabel = igReady
    ? "Connect Instagram"
    : unifiedReady
      ? "Connect via Meta Unified"
      : metaReady
        ? "Connect via Facebook"
        : "Connect Instagram";

  return (
    <div className="page">
      <PageHeading
        eyebrow="SCALABLE GRAPH API · 100+ ACCOUNTS"
        title="Instagram Hub"
        description="Share the public OAuth connect page so account owners sign in with Instagram or Meta, then publish, bulk-schedule, moderate comments, reply to DMs, and inspect analytics."
      >
        <Button icon={Settings2} variant="ghost" onClick={openConfigModal}>
          Meta App Setup
        </Button>
        {supabaseConfigured && (
          <Button
            icon={RefreshCw}
            variant="ghost"
            busy={busy}
            onClick={() => void syncFromSupabase()}
          >
            Sync Creators
          </Button>
        )}
        <Button
          icon={RefreshCw}
          variant="ghost"
          busy={busy}
          onClick={() => void refreshAllTokens()}
        >
          Refresh Tokens
        </Button>
        <Button
          icon={Send}
          variant="ghost"
          onClick={() => setBulkModal(true)}
          disabled={!accounts.length}
        >
          Bulk Schedule ({counts.active})
        </Button>
        {igReady && metaReady && (
          <Button
            icon={Plus}
            onClick={() =>
              void connectPopup(unifiedReady ? "unified" : "facebook")
            }
          >
            {unifiedReady ? "Meta Unified Login" : "Facebook Login"}
          </Button>
        )}
        <Button
          icon={Plus}
          variant="primary"
          onClick={() => void connectPopup("auto")}
        >
          {primaryConnectLabel}
        </Button>
      </PageHeading>

      <div className="ig-banner">
        <div className="connection-line">
          <Instagram size={18} color="#415b43" />
          <div>
            <strong>
              {counts.total} connected ({counts.active} active,{" "}
              {counts.expiring_soon} expiring soon)
            </strong>
            <small>
              {supabaseConfigured
                ? "Hosted Creator OAuth Link (HTTPS via Supabase): "
                : "Public OAuth Login Page: "}
              <code>{supabaseConnectUrl || connectUrl}</code>
            </small>
          </div>
          <Button
            variant="ghost"
            icon={Copy}
            onClick={() =>
              copyValue(
                supabaseConfigured ? "Supabase creator connect URL" : "connect URL",
                supabaseConnectUrl || connectUrl,
              )
            }
          >
            Copy Link
          </Button>
          <Button
            variant="ghost"
            icon={ExternalLink}
            onClick={() =>
              window.open(supabaseConnectUrl || connectUrl, "_blank")
            }
          >
            Open Page
          </Button>
        </div>

        <div className="ig-status-strip">
          {supabaseConfigured && (
            <span className="ig-pill ok">
              <CheckCircle2 size={12} />
              Supabase HTTPS: Active
            </span>
          )}
          <span className={`ig-pill ${igReady ? "ok" : cfgData?.instagram_app_id ? "warn" : ""}`}>
            {igReady ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
            Instagram Login:{" "}
            {igReady
              ? "Ready"
              : cfgData?.instagram_app_id
                ? "Missing Instagram App Secret"
                : "Not configured"}
          </span>
          <span className={`ig-pill ${metaReady ? "ok" : cfgData?.meta_app_id ? "warn" : ""}`}>
            {metaReady ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
            Meta / Facebook Login:{" "}
            {metaReady
              ? unifiedReady
                ? "Unified Ready"
                : "Ready"
              : cfgData?.meta_app_id
                ? "Missing Meta App Secret"
                : "Not configured"}
          </span>
          {cfgData?.redirect_uri && (
            <span className="ig-pill">
              Redirect: <code>{cfgData.redirect_uri}</code>
            </span>
          )}
        </div>
      </div>

      {!anyReady && cfgData && (
        <div className="info-note" role="status">
          <KeyRound size={16} />
          <div>
            <strong>OAuth setup incomplete:</strong>{" "}
            {cfgData.meta_app_id && !cfgData.meta_app_secret_set && !cfgData.instagram_app_id ? (
              <>
                Meta App ID <code>{cfgData.meta_app_id}</code> is saved, but{" "}
                <strong>Meta App Secret</strong> is missing (and{" "}
                <strong>Instagram App ID</strong> is empty). Note that{" "}
                <code>instagram.com/oauth/authorize</code> only accepts an{" "}
                <em>Instagram App ID</em> from{" "}
                <em>Meta App → Instagram → API setup with Instagram login</em>{" "}
                (sending a Meta App ID causes <code>Invalid platform app</code>).
              </>
            ) : (
              <>
                Configure either <strong>Instagram App ID + Secret</strong>{" "}
                (Business Login for Instagram) or{" "}
                <strong>Meta App ID + Secret</strong> (Facebook / Unified Login)
                in{" "}
                <button
                  type="button"
                  className="text-link"
                  onClick={openConfigModal}
                >
                  Meta App Setup
                </button>{" "}
                before connecting accounts.
              </>
            )}
          </div>
        </div>
      )}

      {warnings.map((w, i) => (
        <div key={i} className="info-note" role="status">
          <AlertTriangle size={16} />
          <div>
            <strong>Redirect URI warning:</strong> {w}
          </div>
        </div>
      ))}

      {authPopupError && <ErrorBox error={authPopupError} />}
      {accountsQuery.error && <ErrorBox error={accountsQuery.error} />}

      <div className="ig-toolbar">
        <input
          placeholder="Search 100+ accounts by @username, key, niche, or ID..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="deauthorized">Deauthorized</option>
          <option value="error">Error</option>
        </select>
      </div>

      {!accounts.length ? (
        <Empty
          icon={Instagram}
          title="No OAuth-connected Instagram accounts yet"
          description="Save your Instagram App ID & Secret (or Meta App ID & Secret) in Meta App Setup, then open /ig/connect or click Connect to authorize Professional accounts."
          action={
            <div className="ig-row">
              <Button icon={KeyRound} onClick={openConfigModal}>
                Meta App Setup
              </Button>
              <Button
                icon={Plus}
                variant="primary"
                onClick={() => void connectPopup("auto")}
              >
                {anyReady ? "Connect First Account" : "Configure & Connect"}
              </Button>
            </div>
          }
        />
      ) : (
        <div className={selected ? "ig-split" : undefined}>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {accounts.map((a) => (
              <button
                key={a.account_key}
                className="account-row"
                style={{
                  borderColor:
                    selected?.account_key === a.account_key
                      ? "#415b43"
                      : undefined,
                  margin: 0,
                }}
                onClick={() => {
                  setSelected(a);
                  setActiveMediaId("");
                }}
              >
                <span className="account-avatar" style={{ overflow: "hidden" }}>
                  {a.profile_picture_url ? (
                    <img
                      src={a.profile_picture_url}
                      alt=""
                      style={{
                        width: "100%",
                        height: "100%",
                        objectFit: "cover",
                      }}
                    />
                  ) : (
                    (a.username || a.account_key).slice(0, 1).toUpperCase()
                  )}
                </span>
                <div>
                  <strong>@{a.username || a.account_key}</strong>
                  <small>
                    ID {a.ig_user_id} &bull; {a.login_type} &bull;{" "}
                    {a.expires_in_days !== null
                      ? `token ${a.expires_in_days}d`
                      : "SUAT"}
                    {a.niche ? ` • #${a.niche}` : ""}
                  </small>
                </div>
                <span
                  className={
                    a.status === "active" ? "connection-label" : "muted small"
                  }
                >
                  {a.status}
                </span>
              </button>
            ))}
          </div>

          {selected && (
            <div className="settings-section">
              <div
                className="ig-row"
                style={{ justifyContent: "space-between", marginBottom: 14 }}
              >
                <div>
                  <h2 style={{ margin: 0 }}>
                    @{selected.username || selected.account_key}
                  </h2>
                  <small className="muted">
                    {selected.followers_count} followers &bull;{" "}
                    {selected.media_count} posts &bull; key{" "}
                    <code>{selected.account_key}</code>
                  </small>
                </div>
                <div className="ig-row" style={{ gap: 6 }}>
                  <Button
                    variant="ghost"
                    icon={RefreshCw}
                    busy={busy}
                    onClick={() => void refreshOne(selected.account_key)}
                  >
                    Sync
                  </Button>
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    busy={busy}
                    onClick={() => void removeAccount(selected.account_key)}
                  >
                    Disconnect
                  </Button>
                </div>
              </div>

              <div
                className="ig-row"
                style={{ gap: 6, marginBottom: 16, flexWrap: "wrap" }}
              >
                {(["publish", "media", "insights", "messages"] as AccountTab[]).map(
                  (t) => (
                    <Button
                      key={t}
                      variant={accountTab === t ? "primary" : "ghost"}
                      onClick={() => setAccountTab(t)}
                    >
                      {t === "publish"
                        ? "Post & Schedule"
                        : t === "media"
                          ? "Media & Comments"
                          : t === "insights"
                            ? "Insights"
                            : "Messages"}
                    </Button>
                  ),
                )}
              </div>

              {accountTab === "publish" && (
                <div>
                  <Field label="Media Type">
                    <select
                      value={postMediaKind}
                      onChange={(e) => setPostMediaKind(e.target.value)}
                    >
                      <option value="REELS">Reel (Video .mp4)</option>
                      <option value="IMAGE">Single Photo</option>
                      <option value="CAROUSEL">Carousel (2-10 items)</option>
                      <option value="STORIES">Story</option>
                    </select>
                  </Field>
                  <Field label="Local file path(s) (one per line — Reels upload directly via Resumable Upload)">
                    <textarea
                      rows={2}
                      value={postPaths}
                      onChange={(e) => setPostPaths(e.target.value)}
                      placeholder="C:\...\clip.mp4"
                    />
                  </Field>
                  <Field label="Or HTTPS Media URL(s) (one per line)">
                    <textarea
                      rows={2}
                      value={postUrls}
                      onChange={(e) => setPostUrls(e.target.value)}
                      placeholder="https://..."
                    />
                  </Field>
                  <Field label="Caption">
                    <textarea
                      rows={3}
                      value={postCaption}
                      onChange={(e) => setPostCaption(e.target.value)}
                    />
                  </Field>
                  <Field label="Schedule date/time (leave blank to publish now)">
                    <input
                      type="datetime-local"
                      value={postScheduleAt}
                      onChange={(e) => setPostScheduleAt(e.target.value)}
                    />
                  </Field>
                  <Button
                    icon={Send}
                    variant="primary"
                    busy={busy}
                    onClick={() => void submitPublish()}
                  >
                    {postScheduleAt ? "Schedule Post" : "Publish Now"}
                  </Button>
                </div>
              )}

              {accountTab === "media" && (
                <div>
                  {mediaQuery.isLoading && (
                    <p className="muted">Loading recent posts...</p>
                  )}
                  {mediaQuery.error && <ErrorBox error={mediaQuery.error} />}
                  <div
                    style={{ display: "flex", flexDirection: "column", gap: 8 }}
                  >
                    {(mediaQuery.data?.data || []).map((m) => {
                      const mid = String(m.id || "");
                      return (
                        <div
                          key={mid}
                          className="connection-line"
                          style={{
                            flexDirection: "column",
                            alignItems: "stretch",
                          }}
                        >
                          <div
                            className="ig-row"
                            style={{ justifyContent: "space-between" }}
                          >
                            <strong>
                              {String(
                                m.media_product_type || m.media_type || "POST",
                              )}
                            </strong>
                            <small className="muted">
                              {String(m.like_count ?? 0)} likes &bull;{" "}
                              {String(m.comments_count ?? 0)} comments
                            </small>
                          </div>
                          <small>{String(m.caption || "").slice(0, 140)}</small>
                          <div className="ig-row" style={{ gap: 8, marginTop: 6 }}>
                            <Button
                              variant="ghost"
                              icon={MessageSquare}
                              onClick={() => setActiveMediaId(mid)}
                            >
                              Load Comments
                            </Button>
                            {Boolean(m.permalink) && (
                              <a
                                href={String(m.permalink)}
                                target="_blank"
                                rel="noreferrer"
                                className="text-link"
                              >
                                View on IG
                              </a>
                            )}
                          </div>
                          {activeMediaId === mid && (
                            <div
                              style={{
                                marginTop: 8,
                                paddingTop: 8,
                                borderTop: "1px solid #edf0e7",
                              }}
                            >
                              {(commentsQuery.data?.data || []).map((c) => {
                                const cid = String(c.id || "");
                                return (
                                  <div key={cid} style={{ marginBottom: 8 }}>
                                    <strong>
                                      @{String(c.username || "user")}
                                    </strong>
                                    : {String(c.text || "")}
                                    <div
                                      className="ig-row"
                                      style={{ gap: 6, marginTop: 4 }}
                                    >
                                      <input
                                        className="ig-inline-input"
                                        style={{ flex: 1 }}
                                        placeholder="Reply..."
                                        value={replyText[cid] || ""}
                                        onChange={(e) =>
                                          setReplyText({
                                            ...replyText,
                                            [cid]: e.target.value,
                                          })
                                        }
                                      />
                                      <Button
                                        variant="ghost"
                                        onClick={() =>
                                          void sendCommentReply(cid)
                                        }
                                      >
                                        Reply
                                      </Button>
                                    </div>
                                  </div>
                                );
                              })}
                              {!commentsQuery.isLoading &&
                                !(commentsQuery.data?.data || []).length && (
                                  <small className="muted">
                                    No comments on this post.
                                  </small>
                                )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {accountTab === "insights" && (
                <div>
                  {insightsQuery.isLoading && (
                    <p className="muted">Loading insights...</p>
                  )}
                  {insightsQuery.error && (
                    <ErrorBox error={insightsQuery.error} />
                  )}
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(2, 1fr)",
                      gap: 10,
                    }}
                  >
                    {(insightsQuery.data?.data || []).map((metric, idx) => (
                      <div
                        key={idx}
                        className="connection-line"
                        style={{
                          flexDirection: "column",
                          alignItems: "flex-start",
                        }}
                      >
                        <div className="ig-row" style={{ gap: 6 }}>
                          <BarChart3 size={15} />
                          <strong>
                            {String(metric.title || metric.name || "Metric")}
                          </strong>
                        </div>
                        <span style={{ fontSize: 20, fontWeight: 700 }}>
                          {String(
                            (
                              metric.total_value as
                                | { value?: unknown }
                                | undefined
                            )?.value ?? "—",
                          )}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {accountTab === "messages" && (
                <div>
                  {convosQuery.isLoading && (
                    <p className="muted">Loading DMs...</p>
                  )}
                  {convosQuery.error && <ErrorBox error={convosQuery.error} />}
                  {(convosQuery.data?.data || []).map((conv) => (
                    <div
                      key={String(conv.id)}
                      className="connection-line"
                      style={{
                        flexDirection: "column",
                        alignItems: "flex-start",
                      }}
                    >
                      <strong>Conversation {String(conv.id)}</strong>
                      <small className="muted">
                        Updated {String(conv.updated_time || "")}
                      </small>
                    </div>
                  ))}
                  <Field label="Recipient IG Scoped ID">
                    <input
                      value={dmRecipient}
                      onChange={(e) => setDmRecipient(e.target.value)}
                      placeholder="1784..."
                    />
                  </Field>
                  <Field label="Message Text">
                    <textarea
                      rows={2}
                      value={dmText}
                      onChange={(e) => setDmText(e.target.value)}
                    />
                  </Field>
                  <Button
                    icon={Send}
                    busy={busy}
                    onClick={() => void sendDm()}
                  >
                    Send DM
                  </Button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <Modal
        open={configModal}
        onOpenChange={setConfigModal}
        title="Meta / Instagram OAuth Setup"
        description="Configure either Business Login for Instagram (no Facebook Page needed) or Meta / Facebook Login."
        wide
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="ig-modal-section">
            <h4>Option A — Business Login for Instagram (Recommended)</h4>
            <p className="ig-hint">
              In Meta Developer Console, open{" "}
              <strong>Instagram → API setup with Instagram login</strong> and
              copy the <strong>Instagram App ID</strong> &amp;{" "}
              <strong>Instagram App Secret</strong> shown there (this is
              different from your top-level Meta App ID).
            </p>
            <div className="form-grid">
              <Field label="Instagram App ID">
                <input
                  value={igAppId}
                  onChange={(e) => setIgAppId(e.target.value)}
                  placeholder="From Instagram → API setup with Instagram login"
                />
              </Field>
              <Field
                label="Instagram App Secret"
                hint={
                  cfgData?.instagram_app_secret_set
                    ? "Secret is saved. Leave blank to keep."
                    : "Required for Instagram Login."
                }
              >
                <input
                  type="password"
                  value={igAppSecret}
                  onChange={(e) => setIgAppSecret(e.target.value)}
                  placeholder="Leave blank to keep existing"
                />
              </Field>
            </div>
          </div>

          <div className="ig-modal-section">
            <h4>Option B — Facebook / Meta Unified Login (Page-linked IG)</h4>
            <p className="ig-hint">
              From Meta Developer Console → <strong>App Settings → Basic</strong>
              . Used for <code>facebook.com/dialog/oauth</code>, not{" "}
              <code>instagram.com/oauth/authorize</code>.
            </p>
            <div className="form-grid">
              <Field label="Meta App ID">
                <input
                  value={metaAppId}
                  onChange={(e) => setMetaAppId(e.target.value)}
                  placeholder="Top-level Meta App ID"
                />
              </Field>
              <Field
                label="Meta App Secret"
                hint={
                  cfgData?.meta_app_secret_set
                    ? "Secret is saved. Leave blank to keep."
                    : "Required for Facebook / Unified Login."
                }
              >
                <input
                  type="password"
                  value={metaAppSecret}
                  onChange={(e) => setMetaAppSecret(e.target.value)}
                  placeholder="Leave blank to keep existing"
                />
              </Field>
            </div>
            <Field label="Unified Login Config ID (optional)">
              <input
                value={unifiedConfigId}
                onChange={(e) => setUnifiedConfigId(e.target.value)}
                placeholder="config_id from Facebook Login for Business"
              />
            </Field>
          </div>

          <div className="ig-modal-section">
            <h4>Callback &amp; Hosting URLs</h4>
            <p className="ig-hint">
              Instagram Login requires an <strong>https://</strong> Redirect URI
              (e.g. via Cloudflare Tunnel or ngrok). Local{" "}
              <code>http://localhost:8788/ig/callback</code> works with Facebook
              Login in Dev Mode; avoid <code>https://localhost:8788</code>{" "}
              unless you run local TLS.
            </p>
            <div className="form-grid">
              <Field
                label="OAuth Redirect URI"
                hint={`Detected callback: ${cfgData?.default_callback_url || ""}`}
              >
                <input
                  value={redirectUri}
                  onChange={(e) => setRedirectUri(e.target.value)}
                  placeholder="https://your-tunnel.trycloudflare.com/ig/callback"
                />
              </Field>
              <Field
                label="Facebook Redirect URI (optional override)"
                hint="Leave blank to reuse OAuth Redirect URI."
              >
                <input
                  value={fbRedirectUri}
                  onChange={(e) => setFbRedirectUri(e.target.value)}
                  placeholder="http://localhost:8788/ig/callback"
                />
              </Field>
            </div>
            <div className="form-grid">
              <Field label="Public Media Base URL (HTTPS, for Images/Carousels)">
                <input
                  value={publicMediaUrl}
                  onChange={(e) => setPublicMediaUrl(e.target.value)}
                  placeholder="https://your-tunnel.trycloudflare.com/ig/media"
                />
              </Field>
              <Field
                label="Webhook Verify Token"
                hint={
                  cfgData?.webhook_verify_token_set
                    ? "Token is saved. Leave blank to keep."
                    : "Optional"
                }
              >
                <input
                  value={webhookToken}
                  onChange={(e) => setWebhookToken(e.target.value)}
                  placeholder="Leave blank to keep existing"
                />
              </Field>
            </div>
            {cfgData && (
              <div style={{ marginTop: 6 }}>
                {[
                  ["Creator Connect URL", cfgData.supabase_connect_url || cfgData.default_connect_url],
                  ["Callback URL", cfgData.default_callback_url],
                  ["Deauth URL", cfgData.deauth_url || ""],
                  ["Data Deletion URL", cfgData.data_deletion_url || ""],
                  ["Webhook URL", cfgData.webhook_url || ""],
                  ["Privacy Policy URL", cfgData.privacy_url || ""],
                ]
                  .filter(([, u]) => Boolean(u))
                  .map(([lbl, u]) => (
                    <div key={lbl} className="ig-url-row">
                      <span>
                        <strong>{lbl}:</strong> <code>{u}</code>
                      </span>
                      <Button
                        variant="ghost"
                        icon={Copy}
                        onClick={() => copyValue(lbl, u)}
                      >
                        Copy
                      </Button>
                    </div>
                  ))}
              </div>
            )}
          </div>

          <Button
            variant="primary"
            busy={busy}
            onClick={() => void saveConfig()}
          >
            Save Configuration
          </Button>
        </div>
      </Modal>

      <Modal
        open={bulkModal}
        onOpenChange={setBulkModal}
        title="Bulk Schedule Across Accounts"
        wide
      >
        <div>
          <Field label="Filter by Niche / Tag (or leave blank for all active accounts)">
            <input
              value={bulkTag}
              onChange={(e) => setBulkTag(e.target.value)}
              placeholder="e.g. finance"
            />
          </Field>
          <Field label="Or select specific accounts (Ctrl/Shift click; empty = all matching)">
            <select
              multiple
              size={5}
              value={bulkAccounts}
              onChange={(e) =>
                setBulkAccounts(
                  Array.from(e.target.selectedOptions, (o) => o.value),
                )
              }
            >
              {accounts.map((a) => (
                <option key={a.account_key} value={a.account_key}>
                  @{a.username || a.account_key}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Local Video/Image Path(s) (one per line)">
            <textarea
              rows={2}
              value={bulkPaths}
              onChange={(e) => setBulkPaths(e.target.value)}
            />
          </Field>
          <Field label="Or HTTPS Media URL(s) (one per line)">
            <textarea
              rows={2}
              value={bulkUrls}
              onChange={(e) => setBulkUrls(e.target.value)}
            />
          </Field>
          <Field label="Caption">
            <textarea
              rows={3}
              value={bulkCaption}
              onChange={(e) => setBulkCaption(e.target.value)}
            />
          </Field>
          <div className="form-grid">
            <Field label="Start Time (blank = now)">
              <input
                type="datetime-local"
                value={bulkStartAt}
                onChange={(e) => setBulkStartAt(e.target.value)}
              />
            </Field>
            <Field label="Stagger Seconds Between Accounts">
              <input
                type="number"
                min="0"
                value={bulkStagger}
                onChange={(e) => setBulkStagger(e.target.value)}
              />
            </Field>
          </div>
          <Button
            variant="primary"
            icon={Send}
            busy={busy}
            onClick={() => void submitBulkSchedule()}
          >
            Queue Bulk Campaign
          </Button>
        </div>
      </Modal>
    </div>
  );
}
