"""Public Instagram OAuth connect pages, Meta compliance callbacks, and Studio API routes."""
from __future__ import annotations

import hashlib
import hmac
import html as html_lib
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

from .instagram_graph import (
    FACEBOOK_LOGIN_SCOPES,
    INSTAGRAM_LOGIN_SCOPES,
    InstagramAccountStore,
    InstagramGraphClient,
    build_instagram_auth_url,
    get_instagram_app_config,
    get_supabase_config,
    publish_via_supabase,
    redirect_uri_warnings,
    refresh_expiring_tokens,
    resolve_login_type,
    save_instagram_app_config,
    sync_accounts_from_supabase,
    upload_file_to_supabase_storage,
    verify_signed_request,
)


def _base_url_from_request(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")


def _resolve_redirect_uri(request: Request, app_cfg: dict[str, Any], login_type: str) -> str:
    if login_type in {"facebook", "unified"} and app_cfg.get("fb_redirect_uri"):
        return app_cfg["fb_redirect_uri"]
    if app_cfg.get("redirect_uri"):
        return app_cfg["redirect_uri"]
    return f"{_base_url_from_request(request)}/ig/callback"


def _connect_page_html(
    *,
    app_cfg: dict[str, Any],
    default_redirect: str,
    fb_redirect: str = "",
    connected_count: int,
    error: str = "",
    studio_origin: str = "",
) -> str:
    ig_id = str(app_cfg.get("instagram_app_id") or "").strip()
    ig_secret_ok = bool(app_cfg.get("instagram_app_secret"))
    meta_id = str(app_cfg.get("meta_app_id") or "").strip()
    meta_secret_ok = bool(app_cfg.get("meta_app_secret"))
    unified_cfg = str(app_cfg.get("unified_config_id") or "").strip()

    ig_ready = bool(ig_id and ig_secret_ok)
    meta_ready = bool(meta_id and meta_secret_ok)
    unified_ready = bool(meta_ready and unified_cfg)
    any_ready = ig_ready or meta_ready

    err_block = f'<div class="alert error"><strong>Could not start login</strong><br />{html_lib.escape(error)}</div>' if error else ""

    warnings: list[str] = []
    if ig_ready:
        warnings.extend(redirect_uri_warnings(default_redirect, has_ig=True, has_meta=False))
    elif meta_ready:
        warnings.extend(redirect_uri_warnings(fb_redirect or default_redirect, has_ig=False, has_meta=True))
    else:
        warnings.extend(redirect_uri_warnings(default_redirect, has_ig=bool(ig_id), has_meta=bool(meta_id)))
    warn_blocks = "".join(
        f'<div class="alert warn"><strong>Redirect URI note:</strong> {html_lib.escape(w)}</div>'
        for w in warnings
    )

    setup_warn = ""
    if not any_ready:
        missing_parts: list[str] = []
        if meta_id and not meta_secret_ok:
            missing_parts.append(
                f"Meta App ID <code>{html_lib.escape(meta_id)}</code> is saved, but <strong>Meta App Secret</strong> is empty."
            )
        if ig_id and not ig_secret_ok:
            missing_parts.append(
                f"Instagram App ID <code>{html_lib.escape(ig_id)}</code> is saved, but <strong>Instagram App Secret</strong> is empty."
            )
        if not ig_id and not meta_id:
            missing_parts.append("No Instagram App ID or Meta App ID is saved yet.")
        elif meta_id and not ig_id:
            missing_parts.append(
                "Note: <strong>Instagram Login</strong> requires the separate <em>Instagram App ID &amp; Secret</em> from "
                "<em>Meta App &rarr; Instagram &rarr; API setup with Instagram login</em> (using a Meta App ID on "
                "<code>instagram.com/oauth/authorize</code> causes <code>Invalid platform app</code>)."
            )
        hub_link = (
            f' <a class="inline-link" href="{html_lib.escape(studio_origin)}/instagram">Open Instagram Hub &rarr;</a>'
            if studio_origin
            else ""
        )
        setup_warn = (
            '<div class="alert warn">'
            "<strong>OAuth setup required before login:</strong>"
            f'<ul>{"".join(f"<li>{p}</li>" for p in missing_parts)}</ul>'
            f"Open <strong>Cliper Studio &rarr; Instagram Hub &rarr; Meta App Setup</strong> to save your App ID &amp; Secret.{hub_link}"
            "</div>"
        )

    ig_badge = (
        '<span class="pill ok">Ready</span>'
        if ig_ready
        else '<span class="pill warn">Missing Secret</span>'
        if ig_id
        else '<span class="pill muted">Not Set</span>'
    )
    meta_badge = (
        '<span class="pill ok">Ready</span>'
        if meta_ready
        else '<span class="pill warn">Missing Secret</span>'
        if meta_id
        else '<span class="pill muted">Not Set</span>'
    )

    buttons = []
    if ig_ready:
        buttons.append(
            '<button type="submit" name="login_type" value="instagram" class="btn primary">'
            "Continue with Instagram</button>"
        )
    if unified_ready:
        btn_cls = "btn secondary" if ig_ready else "btn primary"
        buttons.append(
            f'<button type="submit" name="login_type" value="unified" class="{btn_cls}">'
            "Continue with Meta Unified Login</button>"
        )
    elif meta_ready:
        btn_cls = "btn secondary" if ig_ready else "btn primary"
        buttons.append(
            f'<button type="submit" name="login_type" value="facebook" class="{btn_cls}">'
            "Continue with Facebook (Page-linked IG)</button>"
        )
    if not buttons:
        buttons.append(
            '<button type="submit" name="login_type" value="instagram" class="btn primary" disabled>'
            "Continue with Instagram</button>"
        )

    active_redirect = (fb_redirect or default_redirect) if (meta_ready and not ig_ready) else default_redirect

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Connect Instagram · Cliper Studio</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; min-height: 100vh;
      font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #fafbf8;
      color: #252a25;
      display: flex; align-items: center; justify-content: center; padding: 28px 18px;
      -webkit-font-smoothing: antialiased;
    }}
    .shell {{ width: 100%; max-width: 520px; }}
    .brand-bar {{
      display: flex; align-items: center; justify-content: space-between;
      margin-bottom: 14px; padding: 0 4px;
    }}
    .brand {{
      display: inline-flex; align-items: center; gap: 9px;
      font-size: 15px; font-weight: 600; letter-spacing: -0.4px; color: #252a25;
    }}
    .brand-mark {{
      display: inline-flex; gap: 2.5px; align-items: flex-end; height: 14px;
    }}
    .brand-mark i {{
      display: block; width: 3px; border-radius: 2px; background: #415b43;
    }}
    .brand-mark i:nth-child(1) {{ height: 8px; }}
    .brand-mark i:nth-child(2) {{ height: 14px; }}
    .brand-mark i:nth-child(3) {{ height: 10px; opacity: 0.65; }}
    .count-pill {{
      font-size: 11px; font-weight: 500; padding: 4px 10px; border-radius: 999px;
      background: #eaf0e7; color: #415b43; border: 1px solid #d5e0cf;
    }}
    .card {{
      width: 100%; background: #ffffff;
      border: 1px solid #e4e7df; border-radius: 14px; padding: 30px;
      box-shadow: 0 10px 30px rgba(37, 42, 37, 0.06);
    }}
    .eyebrow {{
      display: block; font-size: 10px; font-weight: 600; letter-spacing: 1.3px;
      text-transform: uppercase; color: #5b6352; margin-bottom: 8px;
    }}
    h1 {{ margin: 0 0 8px; font-size: 25px; font-weight: 560; letter-spacing: -0.7px; line-height: 1.22; }}
    .sub {{ color: #5b6154; font-size: 13px; line-height: 1.6; margin: 0 0 20px; }}
    .status-grid {{
      display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 16px;
    }}
    .status-box {{
      border: 1px solid #e4e7df; border-radius: 9px; padding: 10px 12px; background: #fafbf8;
      display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px;
    }}
    .status-box span.lbl {{ font-weight: 500; color: #434b3d; }}
    .pill {{
      font-size: 10px; font-weight: 600; padding: 2px 8px; border-radius: 999px; white-space: nowrap;
    }}
    .pill.ok {{ background: #eaf0e7; color: #365038; border: 1px solid #cddcc6; }}
    .pill.warn {{ background: #fef3e2; color: #8c5319; border: 1px solid #f3d5a5; }}
    .pill.muted {{ background: #f1f3ed; color: #6e7568; border: 1px solid #dfe3d8; }}
    .perms {{
      background: #f5f7f1; border: 1px solid #e4e7df;
      border-radius: 10px; padding: 13px 15px; margin-bottom: 18px; font-size: 12px; color: #4b5444;
    }}
    .perms strong {{ display: block; color: #252a25; margin-bottom: 4px; }}
    .perms ul {{ margin: 6px 0 0; padding-left: 18px; line-height: 1.65; }}
    .callback-box {{
      background: #fafbf8; border: 1px solid #e4e7df; border-radius: 8px;
      padding: 9px 12px; margin-bottom: 16px; font-size: 11px; color: #5b6352;
      word-break: break-all;
    }}
    .callback-box code {{ color: #252a25; font-weight: 500; }}
    .field-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }}
    @media (max-width: 520px) {{
      .status-grid, .field-row {{ grid-template-columns: 1fr; }}
      .card {{ padding: 22px; }}
    }}
    label {{ display: block; font-size: 11px; font-weight: 600; color: #4b5444; margin: 12px 0 5px; }}
    input {{
      width: 100%; padding: 9px 11px; border-radius: 7px; border: 1px solid #dce1d3;
      background: #ffffff; color: #252a25; font-size: 13px; outline: none;
    }}
    input:focus {{ border-color: #415b43; box-shadow: 0 0 0 3px rgba(65, 91, 67, 0.12); }}
    .actions {{ display: flex; flex-direction: column; gap: 9px; margin-top: 20px; }}
    .btn {{
      width: 100%; border: 1px solid #dce0d5; border-radius: 8px; padding: 12px 16px; font-size: 14px;
      font-weight: 550; cursor: pointer; transition: background .15s ease, border-color .15s ease, transform .1s ease;
    }}
    .btn:hover:not(:disabled) {{ transform: translateY(-1px); }}
    .btn:disabled {{ opacity: 0.45; cursor: not-allowed; }}
    .btn.primary {{
      background: #30372e; border-color: #30372e; color: #ffffff;
    }}
    .btn.primary:hover:not(:disabled) {{ background: #415b43; border-color: #415b43; }}
    .btn.secondary {{ background: #ffffff; color: #252a25; border-color: #cfd6c5; }}
    .btn.secondary:hover:not(:disabled) {{ background: #f1f3ec; }}
    .alert {{
      border-radius: 9px; padding: 11px 13px; font-size: 12px; line-height: 1.55; margin-bottom: 14px;
    }}
    .alert ul {{ margin: 6px 0 6px; padding-left: 18px; }}
    .alert.warn {{ background: #fcf6ee; border: 1px solid #ecd3b3; color: #7c4a18; }}
    .alert.error {{ background: #fef2f2; border: 1px solid #f5c2c2; color: #8f2424; }}
    .inline-link {{ color: #365038; font-weight: 600; text-decoration: underline; }}
    .foot {{ margin-top: 18px; font-size: 11px; color: #757c72; text-align: center; line-height: 1.6; }}
    .foot a {{ color: #415b43; text-decoration: underline; }}
    code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }}
  </style>
</head>
<body>
  <div class="shell">
    <div class="brand-bar">
      <div class="brand">
        <span class="brand-mark"><i></i><i></i><i></i></span>
        <span>cliper.</span>
      </div>
      <span class="count-pill">{connected_count} connected</span>
    </div>
    <div class="card">
      <span class="eyebrow">Official Meta &amp; Instagram OAuth</span>
      <h1>Connect Your Instagram</h1>
      <p class="sub">Sign in with your <strong>Instagram Professional (Business or Creator)</strong> account to enable automated publishing, scheduling, comments, DMs, and insights.</p>
      {err_block}{setup_warn}{warn_blocks}
      <div class="status-grid">
        <div class="status-box"><span class="lbl">Instagram Login</span>{ig_badge}</div>
        <div class="status-box"><span class="lbl">Meta / Facebook Login</span>{meta_badge}</div>
      </div>
      <div class="callback-box">
        OAuth Redirect URI: <code>{html_lib.escape(active_redirect)}</code>
      </div>
      <div class="perms">
        <strong>Permissions requested via official OAuth</strong>
        <ul>
          <li>Publish &amp; schedule Reels, Photos, Carousels &amp; Stories</li>
          <li>Read &amp; reply to comments and direct messages</li>
          <li>Sync profile stats &amp; account/media insights</li>
        </ul>
      </div>
      <form method="GET" action="/ig/authorize">
        <div class="field-row">
          <div>
            <label for="account">Account Label (optional)</label>
            <input id="account" name="account" placeholder="e.g. brand_main" maxlength="48" />
          </div>
          <div>
            <label for="niche">Niche / Group Tag (optional)</label>
            <input id="niche" name="niche" placeholder="e.g. finance, clips" maxlength="48" />
          </div>
        </div>
        <div class="actions">
          {"".join(buttons)}
        </div>
      </form>
      <div class="foot">
        Personal Instagram accounts must be switched to Professional (Business or Creator) before connecting.<br />
        <a href="/ig/privacy">Privacy Policy</a>{f' &bull; <a href="{html_lib.escape(studio_origin)}/instagram">Back to Instagram Hub</a>' if studio_origin else ""}
      </div>
    </div>
  </div>
</body>
</html>"""


def _callback_result_html(
    *,
    ok: bool,
    title: str,
    message: str,
    accounts: list[dict[str, Any]] | None = None,
) -> str:
    color = "#365038" if ok else "#a14530"
    badge_bg = "#eaf0e7" if ok else "#fef2f2"
    badge_txt = "Connected" if ok else "Connection Failed"
    payload_json = json.dumps(
        {
            "type": "INSTAGRAM_AUTH_SUCCESS" if ok else "INSTAGRAM_AUTH_ERROR",
            "message": message,
            "accounts": accounts or [],
        }
    )
    items_html = ""
    if accounts:
        items_html = "<ul class='acct-list'>" + "".join(
            f"<li><strong>@{html_lib.escape(a.get('username') or a.get('account_key', ''))}</strong> "
            f"(ID: <code>{html_lib.escape(str(a.get('ig_user_id', '')))}</code>)</li>"
            for a in accounts
        ) + "</ul>"
    close_script = "setTimeout(() => window.close(), 1800);" if ok else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html_lib.escape(title)} · Cliper Studio</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #fafbf8; color: #252a25; display: flex; align-items: center; justify-content: center;
      min-height: 100vh; margin: 0; padding: 24px;
    }}
    .card {{
      background: #ffffff; border: 1px solid #e4e7df; border-radius: 14px; padding: 32px;
      text-align: center; max-width: 460px; width: 100%; box-shadow: 0 10px 30px rgba(37,42,37,0.06);
    }}
    .pill {{
      display: inline-block; font-size: 11px; font-weight: 600; padding: 4px 10px; border-radius: 999px;
      background: {badge_bg}; color: {color}; margin-bottom: 12px;
    }}
    h2 {{ color: #252a25; margin: 0 0 10px; font-size: 22px; letter-spacing: -0.5px; }}
    p {{ color: #5b6154; font-size: 13px; line-height: 1.6; margin: 0; }}
    .acct-list {{
      text-align: left; color: #252a25; font-size: 13px; padding: 12px 14px 12px 28px;
      background: #f5f7f1; border: 1px solid #e4e7df; border-radius: 9px; margin: 16px 0 0;
    }}
    .actions {{ display: flex; gap: 10px; justify-content: center; margin-top: 20px; flex-wrap: wrap; }}
    a.btn, button.btn {{
      display: inline-block; padding: 10px 16px; border-radius: 8px; background: #30372e; color: #ffffff;
      text-decoration: none; font-weight: 550; font-size: 13px; border: 0; cursor: pointer;
    }}
    a.btn.ghost, button.btn.ghost {{ background: #f1f3ec; color: #252a25; border: 1px solid #dce0d5; }}
  </style>
</head>
<body>
  <div class="card">
    <span class="pill">{badge_txt}</span>
    <h2>{html_lib.escape(title)}</h2>
    <p>{html_lib.escape(message)}</p>
    {items_html}
    <div class="actions">
      <a class="btn" href="/ig/connect">{"Connect Another Account" if ok else "Back to Connect Page"}</a>
      <button type="button" class="btn ghost" onclick="window.close()">Close Window</button>
    </div>
  </div>
  <script>
    if (window.opener) {{
      try {{ window.opener.postMessage({payload_json}, '*'); }} catch (e) {{}}
      {close_script}
    }}
  </script>
</body>
</html>"""


def install_routes(app, cfg, store, owner: int, publications):
    """Register public /ig/* OAuth/compliance routes and authenticated /api/instagram/* routes."""
    ig_store = InstagramAccountStore(store)
    root = Path(getattr(app.state, "project_root", Path(__file__).resolve().parent.parent))

    # =========================================================================
    # PUBLIC ROUTES (/ig/*) - accessible to any external account owner or Meta
    # =========================================================================

    @app.get("/ig/connect")
    def ig_connect_page(request: Request, error: str = ""):
        app_cfg = get_instagram_app_config(root)
        default_redirect = _resolve_redirect_uri(request, app_cfg, "instagram")
        fb_redirect = _resolve_redirect_uri(request, app_cfg, "facebook")
        counts = ig_store.count_accounts()
        host = (request.headers.get("host") or "").split(":")[0].lower()
        studio_origin = _base_url_from_request(request) if host in {"127.0.0.1", "localhost", "::1"} else ""
        return HTMLResponse(
            _connect_page_html(
                app_cfg=app_cfg,
                default_redirect=default_redirect,
                fb_redirect=fb_redirect,
                connected_count=counts["total"],
                error=error,
                studio_origin=studio_origin,
            )
        )

    @app.get("/ig/authorize")
    def ig_authorize(
        request: Request,
        account: str = "",
        niche: str = "",
        tags: str = "",
        login_type: str = "auto",
    ):
        app_cfg = get_instagram_app_config(root)
        try:
            resolved_type = resolve_login_type(app_cfg, login_type)
            redirect_uri = _resolve_redirect_uri(request, app_cfg, resolved_type)
            supa_cfg = get_supabase_config()
            if supa_cfg["configured"] and redirect_uri == f"{supa_cfg['function_url']}/ig/callback":
                return_to = f"{_base_url_from_request(request)}/ig/connected"
                params = {
                    "account": account,
                    "niche": niche,
                    "tags": tags,
                    "login_type": resolved_type,
                    "return_to": return_to,
                }
                clean_params = {k: v for k, v in params.items() if v}
                return RedirectResponse(url=f"{supa_cfg['function_url']}/ig/authorize?{urlencode(clean_params)}", status_code=302)
            tag_list = [t.strip() for t in tags.split(",") if t.strip()]
            if niche.strip():
                tag_list.append(niche.strip())
            state = ig_store.create_oauth_state(
                account_key=account,
                niche=niche,
                tags=tag_list,
                login_type=resolved_type,
                redirect_uri=redirect_uri,
                owner=owner,
            )
            auth_url, _ = build_instagram_auth_url(
                app_cfg,
                state=state,
                redirect_uri=redirect_uri,
                login_type=resolved_type,
            )
        except ValueError as exc:
            return RedirectResponse(url=f"/ig/connect?{urlencode({'error': str(exc)})}", status_code=302)
        return RedirectResponse(url=auth_url, status_code=302)

    @app.get("/ig/connected")
    async def ig_supabase_connected(
        ok: str = "1",
        account_key: str = "",
        username: str = "",
        ig_user_id: str = "",
        error: str = "",
    ):
        if ok != "1":
            return HTMLResponse(
                _callback_result_html(
                    ok=False,
                    title="Instagram Connection Failed",
                    message=error or "OAuth login failed on Supabase.",
                ),
                status_code=400,
            )
        synced_accounts: list[dict[str, Any]] = []
        try:
            res = await sync_accounts_from_supabase(ig_store, owner=owner)
            synced_accounts = res.get("accounts", [])
        except Exception:
            pass
        if not synced_accounts and (username or account_key or ig_user_id):
            synced_accounts = [{"account_key": account_key, "username": username, "ig_user_id": ig_user_id}]
        return HTMLResponse(
            _callback_result_html(
                ok=True,
                title="Instagram Connected via Supabase!",
                message="Creator account authorized over HTTPS and synced with Cliper Studio.",
                accounts=synced_accounts,
            )
        )

    @app.get("/ig/callback")
    async def ig_oauth_callback(
        request: Request,
        code: str = "",
        state: str = "",
        error: str = "",
        error_description: str = "",
        error_reason: str = "",
        error_message: str = "",
    ):
        if error or error_message:
            msg = error_description or error_message or error_reason or error
            return HTMLResponse(
                _callback_result_html(ok=False, title="Instagram Connection Cancelled", message=msg),
                status_code=400,
            )
        if not code or not state:
            return HTMLResponse(
                _callback_result_html(ok=False, title="Missing OAuth Parameters", message="Missing authorization code or state parameter."),
                status_code=400,
            )

        state_row = ig_store.consume_oauth_state(state)
        if not state_row:
            return HTMLResponse(
                _callback_result_html(ok=False, title="Expired or Invalid Session", message="Please restart the Instagram login flow from /ig/connect."),
                status_code=400,
            )

        app_cfg = get_instagram_app_config(root)
        login_type = state_row.get("login_type", "instagram")
        redirect_uri = state_row.get("redirect_uri") or _resolve_redirect_uri(request, app_cfg, login_type)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])

        try:
            saved_accounts: list[dict[str, Any]] = []
            if login_type in {"facebook", "unified"}:
                discovered = await graph.exchange_facebook_code(
                    code=code,
                    redirect_uri=redirect_uri,
                    app_id=app_cfg["meta_app_id"],
                    app_secret=app_cfg["meta_app_secret"],
                    is_unified=(login_type == "unified"),
                )
                scopes = list(FACEBOOK_LOGIN_SCOPES)
                for idx, entry in enumerate(discovered):
                    prof = entry["profile"]
                    desired_alias = state_row["account_key"] if idx == 0 and state_row["account_key"] else ""
                    saved = ig_store.upsert_account(
                        ig_user_id=entry["ig_user_id"],
                        access_token=entry["access_token"],
                        username=prof.get("username", ""),
                        name=prof.get("name", ""),
                        account_type=prof.get("account_type", "BUSINESS"),
                        profile_picture_url=prof.get("profile_picture_url", ""),
                        followers_count=int(prof.get("followers_count") or 0),
                        media_count=int(prof.get("media_count") or 0),
                        login_type=entry["login_type"],
                        page_id=entry.get("page_id", ""),
                        token_type=entry.get("token_type", "bearer"),
                        scopes=scopes,
                        token_expires_at=entry.get("expires_at"),
                        account_key=desired_alias,
                        niche=state_row.get("niche", ""),
                        tags=state_row.get("tags", []),
                        owner=state_row.get("owner", owner),
                    )
                    saved_accounts.append(saved)
            else:
                app_id = app_cfg.get("instagram_app_id")
                app_secret = app_cfg.get("instagram_app_secret")
                if not app_id or not app_secret:
                    raise ValueError("Instagram App ID and Instagram App Secret are required for Instagram Login.")
                exchanged = await graph.exchange_instagram_code(
                    code=code,
                    redirect_uri=redirect_uri,
                    app_id=app_id,
                    app_secret=app_secret,
                )
                prof = exchanged["profile"]
                saved = ig_store.upsert_account(
                    ig_user_id=exchanged["ig_user_id"],
                    access_token=exchanged["access_token"],
                    username=prof.get("username", ""),
                    name=prof.get("name", ""),
                    account_type=prof.get("account_type", "BUSINESS"),
                    profile_picture_url=prof.get("profile_picture_url", ""),
                    followers_count=int(prof.get("followers_count") or 0),
                    media_count=int(prof.get("media_count") or 0),
                    login_type="instagram",
                    token_type=exchanged.get("token_type", "bearer"),
                    scopes=app_cfg.get("scopes") or INSTAGRAM_LOGIN_SCOPES,
                    token_expires_at=exchanged.get("expires_at"),
                    account_key=state_row.get("account_key", ""),
                    niche=state_row.get("niche", ""),
                    tags=state_row.get("tags", []),
                    owner=state_row.get("owner", owner),
                )
                saved_accounts.append(saved)
        except Exception as exc:
            return HTMLResponse(
                _callback_result_html(ok=False, title="Authorization Failed", message=str(exc)),
                status_code=400,
            )

        return HTMLResponse(
            _callback_result_html(
                ok=True,
                title="Instagram Connected!",
                message="Your account is now authorized for publishing, scheduling, comments, messages, and insights.",
                accounts=saved_accounts,
            )
        )

    @app.get("/ig/privacy")
    def ig_privacy_policy():
        return HTMLResponse(
            """<!DOCTYPE html><html><head><meta charset='utf-8'><title>Privacy Policy</title>
            <style>body{font-family:system-ui,sans-serif;max-width:740px;margin:40px auto;padding:0 20px;line-height:1.6;color:#1e293b;}</style></head>
            <body><h1>Privacy Policy</h1>
            <p>This application connects to authorized Instagram Professional accounts via Meta's official Instagram Graph API exclusively to publish and schedule user-approved media, manage comments and messages, and display analytics insights.</p>
            <p>Access tokens and account identifiers are stored locally for the authorized workspace and are deleted immediately upon disconnection or Meta data deletion request.</p>
            <p>To revoke access or delete your data, remove the app from your Instagram account settings (Apps and Websites) or send a data deletion request.</p>
            </body></html>"""
        )

    @app.post("/ig/deauth")
    async def ig_deauthorize_callback(request: Request):
        form = await request.form()
        signed_req = str(form.get("signed_request") or "")
        app_cfg = get_instagram_app_config(root)
        secret = app_cfg.get("instagram_app_secret") or app_cfg.get("meta_app_secret")
        data = verify_signed_request(signed_req, secret)
        user_id = str(data.get("user_id") or "")
        if user_id:
            ig_store.mark_deauthorized_by_ig_user_id(user_id)
            ig_store.log_event("", user_id, "deauth", "ok", "Deauthorized by Meta callback")
        return {"ok": True}

    @app.post("/ig/delete")
    async def ig_data_deletion_callback(request: Request):
        form = await request.form()
        signed_req = str(form.get("signed_request") or "")
        app_cfg = get_instagram_app_config(root)
        secret = app_cfg.get("instagram_app_secret") or app_cfg.get("meta_app_secret")
        data = verify_signed_request(signed_req, secret)
        user_id = str(data.get("user_id") or "")
        code = secrets.token_hex(8)
        if user_id:
            ig_store.delete_by_ig_user_id(user_id)
            ig_store.log_event("", user_id, "data_deletion", "ok", f"Deleted via callback code={code}")
        status_url = f"{_base_url_from_request(request)}/ig/delete/status/{code}"
        return JSONResponse({"url": status_url, "confirmation_code": code})

    @app.get("/ig/delete/status/{code}")
    def ig_deletion_status(code: str):
        if not re.fullmatch(r"[0-9a-f]{16}", code):
            raise HTTPException(404, "Invalid deletion status code")
        return HTMLResponse(
            f"<!DOCTYPE html><html><body style='font-family:system-ui,sans-serif;padding:40px'><h2>Data Deletion Completed</h2><p>Confirmation code: <code>{code}</code>. All stored Instagram tokens and account metadata for this request have been removed.</p></body></html>"
        )

    @app.get("/ig/webhook")
    def ig_webhook_verify(request: Request):
        params = request.query_params
        mode = params.get("hub.mode", "")
        token_in = params.get("hub.verify_token", "")
        challenge = params.get("hub.challenge", "")
        app_cfg = get_instagram_app_config(root)
        expected = app_cfg.get("webhook_verify_token")
        if mode == "subscribe" and expected and secrets.compare_digest(token_in, expected):
            return PlainTextResponse(challenge)
        raise HTTPException(403, "Invalid webhook verification token")

    @app.post("/ig/webhook")
    async def ig_webhook_events(request: Request):
        raw = await request.body()
        app_cfg = get_instagram_app_config(root)
        secret = app_cfg.get("instagram_app_secret") or app_cfg.get("meta_app_secret")
        sig = request.headers.get("x-hub-signature-256", "")
        if secret:
            expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
            if not secrets.compare_digest(sig, expected):
                raise HTTPException(403, "Invalid webhook signature")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise HTTPException(400, "Invalid JSON") from None
        for entry in payload.get("entry", []):
            entry_id = str(entry.get("id") or "")
            acc = ig_store.find_account(entry_id)
            ig_store.log_event(
                acc["account_key"] if acc else "",
                entry_id,
                "webhook",
                "ok",
                json.dumps(entry)[:900],
            )
        return {"ok": True}

    @app.get("/ig/media/{identity}/{filename}")
    def ig_public_media(identity: str, filename: str):
        if not re.fullmatch(r"[0-9a-f]{12}", identity) or not re.fullmatch(r"[1-9]\d?\.(?:mp4|jpg|jpeg)", filename):
            raise HTTPException(404, "Media not found")
        media_root = Path(os.getenv("PUBLIC_MEDIA_DIR", str(cfg.data_dir / "public-media"))).resolve()
        target = (media_root / identity / filename).resolve()
        if not target.is_relative_to(media_root) or target.is_symlink() or target.parent.is_symlink() or not target.is_file():
            raise HTTPException(404, "Media not found")
        return FileResponse(target)

    # =========================================================================
    # STUDIO ADMIN API (/api/instagram/*) - session + CSRF protected
    # =========================================================================

    @app.get("/api/instagram/config")
    def get_ig_config_endpoint(request: Request):
        app_cfg = get_instagram_app_config(root)
        base_url = _base_url_from_request(request)
        supa_cfg = get_supabase_config()
        ig_ready = bool(app_cfg["instagram_app_id"] and app_cfg["instagram_app_secret"])
        meta_ready = bool(app_cfg["meta_app_id"] and app_cfg["meta_app_secret"])
        unified_ready = bool(meta_ready and app_cfg["unified_config_id"])
        recommended = "instagram" if ig_ready else ("unified" if unified_ready else ("facebook" if meta_ready else ""))
        active_redirect = app_cfg["redirect_uri"] or (
            f"{supa_cfg['function_url']}/ig/callback" if supa_cfg["configured"] else f"{base_url}/ig/callback"
        )
        if not ig_ready and meta_ready and app_cfg["fb_redirect_uri"]:
            active_redirect = app_cfg["fb_redirect_uri"]
        warnings = redirect_uri_warnings(
            active_redirect,
            has_ig=bool(app_cfg["instagram_app_id"]),
            has_meta=bool(app_cfg["meta_app_id"]),
        )
        https_base = supa_cfg["function_url"] if supa_cfg["configured"] else base_url
        return {
            "instagram_app_id": app_cfg["instagram_app_id"],
            "instagram_app_secret_set": bool(app_cfg["instagram_app_secret"]),
            "meta_app_id": app_cfg["meta_app_id"],
            "meta_app_secret_set": bool(app_cfg["meta_app_secret"]),
            "unified_config_id": app_cfg["unified_config_id"],
            "redirect_uri": app_cfg["redirect_uri"],
            "fb_redirect_uri": app_cfg["fb_redirect_uri"],
            "webhook_verify_token_set": bool(app_cfg["webhook_verify_token"]),
            "public_media_base_url": app_cfg["public_media_base_url"],
            "graph_version": app_cfg["graph_version"],
            "scopes": app_cfg["scopes"],
            "ig_login_ready": ig_ready,
            "meta_login_ready": meta_ready,
            "unified_login_ready": unified_ready,
            "recommended_login_type": recommended,
            "warnings": warnings,
            "supabase_configured": supa_cfg["configured"],
            "supabase_function_url": supa_cfg["function_url"],
            "supabase_connect_url": f"{supa_cfg['function_url']}/ig/connect" if supa_cfg["configured"] else "",
            "supabase_media_base_url": supa_cfg["media_base_url"],
            "default_connect_url": f"{base_url}/ig/connect",
            "default_callback_url": f"{https_base}/ig/callback",
            "deauth_url": f"{https_base}/ig/deauth",
            "data_deletion_url": f"{https_base}/ig/delete",
            "webhook_url": f"{https_base}/ig/webhook",
            "privacy_url": f"{https_base}/ig/privacy",
        }

    @app.put("/api/instagram/config")
    def update_ig_config_endpoint(body: dict):
        from dotenv import set_key

        saved = save_instagram_app_config(body, root)
        env_path = root / ".env"
        if env_path.is_file() or (root / "pyproject.toml").is_file():
            env_map = {
                "instagram_app_id": "INSTAGRAM_APP_ID",
                "instagram_app_secret": "INSTAGRAM_APP_SECRET",
                "meta_app_id": "META_APP_ID",
                "meta_app_secret": "META_APP_SECRET",
                "unified_config_id": "INSTAGRAM_UNIFIED_CONFIG_ID",
                "redirect_uri": "INSTAGRAM_REDIRECT_URI",
                "fb_redirect_uri": "INSTAGRAM_FB_REDIRECT_URI",
                "webhook_verify_token": "INSTAGRAM_WEBHOOK_VERIFY_TOKEN",
                "public_media_base_url": "PUBLIC_MEDIA_BASE_URL",
                "graph_version": "INSTAGRAM_GRAPH_VERSION",
            }
            for json_key, env_key in env_map.items():
                if json_key in body:
                    val = str(saved.get(json_key) or "")
                    set_key(str(env_path), env_key, val)
                    if val:
                        os.environ[env_key] = val
                    else:
                        os.environ.pop(env_key, None)
        return {"ok": True}

    @app.get("/api/instagram/auth-url")
    def ig_auth_url_endpoint(
        request: Request,
        account: str = "",
        niche: str = "",
        login_type: str = "auto",
    ):
        app_cfg = get_instagram_app_config(root)
        resolved_type = resolve_login_type(app_cfg, login_type)
        redirect_uri = _resolve_redirect_uri(request, app_cfg, resolved_type)
        supa_cfg = get_supabase_config()
        if supa_cfg["configured"] and redirect_uri == f"{supa_cfg['function_url']}/ig/callback":
            return_to = f"{_base_url_from_request(request)}/ig/connected"
            params = {
                "account": account,
                "niche": niche,
                "login_type": resolved_type,
                "return_to": return_to,
            }
            clean_params = {k: v for k, v in params.items() if v}
            return {
                "auth_url": f"{supa_cfg['function_url']}/ig/authorize?{urlencode(clean_params)}",
                "redirect_uri": redirect_uri,
                "login_type": resolved_type,
                "via": "supabase",
            }
        state = ig_store.create_oauth_state(
            account_key=account,
            niche=niche,
            tags=[niche] if niche else [],
            login_type=resolved_type,
            redirect_uri=redirect_uri,
            owner=owner,
        )
        auth_url, resolved_redirect = build_instagram_auth_url(
            app_cfg,
            state=state,
            redirect_uri=redirect_uri,
            login_type=resolved_type,
        )
        return {"auth_url": auth_url, "redirect_uri": resolved_redirect, "login_type": resolved_type}

    @app.post("/api/instagram/supabase/sync")
    async def ig_supabase_sync():
        res = await sync_accounts_from_supabase(ig_store, owner=owner)
        return {"ok": True, **res}

    @app.post("/api/instagram/supabase/publish")
    async def ig_supabase_publish(body: dict):
        account = str(body.get("account") or "").strip().lstrip("@")
        if not account:
            raise ValueError("Choose an Instagram account")
        media_urls = [str(u).strip() for u in (body.get("media_urls") or []) if str(u).strip()]
        paths = [str(p).strip() for p in (body.get("paths") or []) if str(p).strip()]
        if not media_urls and paths:
            batch = secrets.token_hex(6)
            for idx, p in enumerate(paths):
                src = Path(p)
                media_urls.append(upload_file_to_supabase_storage(src, f"light/{batch}/{idx + 1}{src.suffix.lower()}"))
        if not media_urls:
            raise ValueError("Provide HTTPS media_urls or local file paths")
        res = await publish_via_supabase(
            account=account,
            media_urls=media_urls,
            media_kind=str(body.get("media_kind") or "").upper(),
            caption=str(body.get("caption") or ""),
            share_to_feed=bool(body.get("share_to_feed", True)),
            cover_url=body.get("cover_url"),
            alt_text=body.get("alt_text"),
        )
        return {"ok": True, **res}

    @app.get("/api/instagram/accounts")
    def ig_list_accounts(
        request: Request,
        search: str = "",
        status: str = "",
        tag: str = "",
        limit: int = 500,
        offset: int = 0,
    ):
        accounts = ig_store.list_accounts(search=search, status=status, tag=tag, limit=limit, offset=offset)
        counts = ig_store.count_accounts()
        supa_cfg = get_supabase_config()
        return {
            "accounts": accounts,
            "counts": counts,
            "connect_url": f"{_base_url_from_request(request)}/ig/connect",
            "supabase_configured": supa_cfg["configured"],
            "supabase_connect_url": f"{supa_cfg['function_url']}/ig/connect" if supa_cfg["configured"] else "",
        }

    @app.put("/api/instagram/accounts/{account_key}")
    def ig_update_account_meta(account_key: str, body: dict):
        niche = body.get("niche")
        tags = body.get("tags")
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        updated = ig_store.update_metadata(account_key, niche=niche, tags=tags)
        return {"ok": True, "account": updated}

    @app.delete("/api/instagram/accounts/{account_key}")
    def ig_delete_account_endpoint(account_key: str):
        if not ig_store.delete_account(account_key):
            raise HTTPException(404, "Instagram account not found")
        return {"ok": True}

    @app.post("/api/instagram/accounts/{account_key}/refresh")
    async def ig_refresh_single_account(account_key: str):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        login_type = creds.get("login_type", "instagram")
        token = creds["access_token"]
        if login_type == "instagram":
            refreshed = await graph.refresh_long_lived_token(token)
            token = refreshed["access_token"]
            ig_store.update_token(creds["account_key"], token, refreshed["expires_at"])
        profile = await graph.get_profile(creds["ig_user_id"], token, login_type=login_type)
        ig_store.update_profile(creds["account_key"], profile)
        try:
            quota = await graph.get_publishing_limit(creds["ig_user_id"], token, login_type=login_type)
            ig_store.update_rate_limit(creds["account_key"], quota)
        except Exception:
            pass
        return {"ok": True, "account": ig_store.get_account(creds["account_key"])}

    @app.post("/api/instagram/refresh-all")
    async def ig_refresh_all_accounts():
        app_cfg = get_instagram_app_config(root)
        res = await refresh_expiring_tokens(ig_store, graph_version=app_cfg["graph_version"])
        return {"ok": True, **res}

    @app.post("/api/instagram/publish")
    def ig_publish_or_schedule(body: dict):
        account = str(body.get("account") or "").strip().lstrip("@")
        if not account:
            raise ValueError("Choose an Instagram account")
        acc = ig_store.find_account(account)
        if not acc:
            raise ValueError(f"Instagram account '{account}' is not connected via OAuth")
        paths = [str(p) for p in (body.get("paths") or []) if str(p).strip()]
        media_urls = [str(u) for u in (body.get("media_urls") or []) if str(u).strip()]
        if not paths and not media_urls:
            raise ValueError("Provide local file paths or HTTPS media_urls")
        caption = str(body.get("caption") or "")
        hashtags = [str(h) for h in (body.get("hashtags") or [])]
        due = body.get("due")
        media_kind = str(body.get("media_kind") or "").upper()
        share_to_feed = bool(body.get("share_to_feed", True))
        origin = str(body.get("origin") or f"ig-api:{acc['account_key']}:{secrets.token_hex(6)}")
        post = publications.add(
            owner,
            0,
            origin,
            "f1",
            acc["account_key"],
            paths,
            caption,
            hashtags,
            auto=True,
            due=float(due) if due is not None else time.time(),
            platform="instagram",
            extra_payload={
                "media_urls": media_urls,
                "media_kind": media_kind,
                "share_to_feed": share_to_feed,
                "cover_url": body.get("cover_url"),
                "alt_text": body.get("alt_text"),
                "delivery": "graph_api",
            },
        )
        return {"ok": True, "publication": post}

    @app.post("/api/instagram/bulk-schedule")
    def ig_bulk_schedule(body: dict):
        """Schedule the same media/campaign across up to 100+ connected accounts with optional stagger."""
        paths = [str(p) for p in (body.get("paths") or []) if str(p).strip()]
        media_urls = [str(u) for u in (body.get("media_urls") or []) if str(u).strip()]
        if not paths and not media_urls:
            raise ValueError("Provide local file paths or HTTPS media_urls")
        caption = str(body.get("caption") or "")
        hashtags = [str(h) for h in (body.get("hashtags") or [])]
        media_kind = str(body.get("media_kind") or "").upper()
        share_to_feed = bool(body.get("share_to_feed", True))
        start_at = float(body.get("start_at") or time.time())
        stagger_seconds = max(0.0, float(body.get("stagger_seconds") or 0.0))

        targets = body.get("accounts")
        if targets == "all" or not targets:
            tag_filter = str(body.get("tag") or "")
            selected_accounts = ig_store.list_accounts(status="active", tag=tag_filter, limit=1000)
        else:
            selected_accounts = []
            for key in targets:
                acc = ig_store.find_account(str(key))
                if acc and acc.get("status") == "active":
                    selected_accounts.append(acc)

        if not selected_accounts:
            raise ValueError("No active connected Instagram accounts matched")

        batch_id = secrets.token_hex(5)
        created = []
        for idx, acc in enumerate(selected_accounts):
            due_ts = start_at + (idx * stagger_seconds)
            post = publications.add(
                owner,
                0,
                f"bulk:{batch_id}:{acc['account_key']}",
                "f1",
                acc["account_key"],
                paths,
                caption,
                hashtags,
                auto=True,
                due=due_ts,
                platform="instagram",
                extra_payload={
                    "media_urls": media_urls,
                    "media_kind": media_kind,
                    "share_to_feed": share_to_feed,
                    "delivery": "graph_api",
                    "batch_id": batch_id,
                },
            )
            created.append({"id": post["id"], "account": acc["account_key"], "due": due_ts})
        return {"ok": True, "batch_id": batch_id, "scheduled_count": len(created), "publications": created}

    @app.get("/api/instagram/accounts/{account_key}/media")
    async def ig_list_media_endpoint(account_key: str, limit: int = 25, after: str = ""):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        return await graph.list_media(
            creds["ig_user_id"],
            creds["access_token"],
            limit=limit,
            after=after,
            login_type=creds.get("login_type", "instagram"),
        )

    @app.get("/api/instagram/accounts/{account_key}/insights")
    async def ig_account_insights_endpoint(account_key: str, period: str = "day", metrics: str = ""):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        metric_list = [m.strip() for m in metrics.split(",") if m.strip()] or None
        return await graph.get_account_insights(
            creds["ig_user_id"],
            creds["access_token"],
            period=period,
            metrics=metric_list,
            login_type=creds.get("login_type", "instagram"),
        )

    @app.get("/api/instagram/accounts/{account_key}/media/{media_id}/insights")
    async def ig_media_insights_endpoint(account_key: str, media_id: str):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        return await graph.get_media_insights(
            media_id,
            creds["access_token"],
            login_type=creds.get("login_type", "instagram"),
        )

    @app.get("/api/instagram/accounts/{account_key}/media/{media_id}/comments")
    async def ig_list_comments_endpoint(account_key: str, media_id: str, limit: int = 50):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        return await graph.list_comments(
            media_id,
            creds["access_token"],
            limit=limit,
            login_type=creds.get("login_type", "instagram"),
        )

    @app.post("/api/instagram/accounts/{account_key}/comments/{comment_id}/reply")
    async def ig_reply_comment_endpoint(account_key: str, comment_id: str, body: dict):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        return await graph.reply_comment(
            comment_id,
            creds["access_token"],
            message=str(body.get("message") or ""),
            login_type=creds.get("login_type", "instagram"),
        )

    @app.post("/api/instagram/accounts/{account_key}/comments/{comment_id}/hide")
    async def ig_hide_comment_endpoint(account_key: str, comment_id: str, body: dict):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        return await graph.toggle_comment_visibility(
            comment_id,
            creds["access_token"],
            hide=bool(body.get("hide", True)),
            login_type=creds.get("login_type", "instagram"),
        )

    @app.delete("/api/instagram/accounts/{account_key}/comments/{comment_id}")
    async def ig_delete_comment_endpoint(account_key: str, comment_id: str):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        return await graph.delete_comment(
            comment_id,
            creds["access_token"],
            login_type=creds.get("login_type", "instagram"),
        )

    @app.get("/api/instagram/accounts/{account_key}/conversations")
    async def ig_conversations_endpoint(account_key: str, limit: int = 25):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        return await graph.list_conversations(
            creds["ig_user_id"],
            creds["access_token"],
            limit=limit,
            login_type=creds.get("login_type", "instagram"),
        )

    @app.post("/api/instagram/accounts/{account_key}/messages")
    async def ig_send_message_endpoint(account_key: str, body: dict):
        creds = ig_store.get_credentials(account_key)
        app_cfg = get_instagram_app_config(root)
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"])
        return await graph.send_message(
            creds["ig_user_id"],
            creds["access_token"],
            recipient_id=str(body.get("recipient_id") or ""),
            text=str(body.get("text") or ""),
            login_type=creds.get("login_type", "instagram"),
        )

    @app.get("/api/instagram/events")
    def ig_events_endpoint(limit: int = 50):
        return {"events": ig_store.recent_events(limit=limit)}
