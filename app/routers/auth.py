from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import AuthStatusResponse, ExchangeCodeRequest, ManualTokenCreate
from app.upwork.auth import UpworkAuth, UpworkAuthError, UpworkCloudflareError

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/status", response_model=AuthStatusResponse)
def auth_status(db: Session = Depends(get_db)):
    auth = UpworkAuth(db)
    if auth.is_authenticated():
        return AuthStatusResponse(authenticated=True, message="Connected to Upwork API")
    return AuthStatusResponse(
        authenticated=False,
        message="Not authenticated. Complete OAuth login or set tokens in .env",
        login_url="/api/auth/login",
    )


@router.get("/config")
def auth_config(db: Session = Depends(get_db)):
    auth = UpworkAuth(db)
    redirect = auth.settings.effective_redirect_uri
    client_id = auth.settings.upwork_client_id
    return {
        "client_id_set": bool(client_id),
        "client_id_preview": f"{client_id[:8]}..." if len(client_id) > 8 else client_id,
        "redirect_uri": redirect,
        "redirect_uri_alternatives": list(
            dict.fromkeys(
                [
                    redirect,
                    redirect.replace("127.0.0.1", "localhost"),
                    redirect.replace("localhost", "127.0.0.1"),
                ]
            )
        ),
        "port": auth.settings.port,
        "authorize_url_preview": auth.get_authorization_url() if client_id else None,
        "setup_page": "/api/auth/setup",
        "error_fix": (
            "If you see 'No redirect URI configured for client', your Upwork API key "
            "was created WITHOUT a Callback URL. Create a NEW OAuth 2.0 key at "
            "https://www.upwork.com/developer/keys/apply and paste the Callback URL during creation."
        ),
    }


@router.get("/setup", response_class=HTMLResponse)
def auth_setup_page(db: Session = Depends(get_db)):
    auth = UpworkAuth(db)
    redirect = auth.settings.effective_redirect_uri
    client_preview = (
        f"{auth.settings.upwork_client_id[:8]}..."
        if len(auth.settings.upwork_client_id) > 8
        else "(not set in .env)"
    )
    login_url = auth.get_authorization_url() if auth.settings.upwork_client_id else "#"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Upwork OAuth Setup</title>
  <style>
    body {{ font-family: system-ui, sans-serif; max-width: 720px; margin: 2rem auto; padding: 0 1rem; line-height: 1.6; }}
    code, pre {{ background: #f4f4f4; padding: 0.2rem 0.4rem; border-radius: 4px; }}
    pre {{ padding: 1rem; overflow-x: auto; }}
    .warn {{ background: #fff3cd; border: 1px solid #ffc107; padding: 1rem; border-radius: 8px; }}
    ol li {{ margin-bottom: 0.75rem; }}
    a.btn {{ display: inline-block; background: #14a800; color: #fff; padding: 0.6rem 1rem; border-radius: 6px; text-decoration: none; }}
  </style>
</head>
<body>
  <h1>Fix: No redirect URI configured for client</h1>

  <div class="warn">
    <strong>This error means Upwork has no Callback URL saved for your API key.</strong>
    The Callback URL is usually set only when you <em>create</em> the key. You likely need a
    <strong>new OAuth 2.0 key</strong>.
  </div>

  <h2>Your app settings</h2>
  <ul>
    <li>Client ID (preview): <code>{client_preview}</code></li>
    <li>Port: <code>{auth.settings.port}</code></li>
    <li>Callback URL to register in Upwork:<pre>{redirect}</pre></li>
  </ul>

  <h2>Step-by-step fix</h2>
  <ol>
    <li>Open <a href="https://www.upwork.com/developer/keys/apply" target="_blank">Upwork → Create API Key</a></li>
    <li>Key type: <strong>OAuth 2.0</strong></li>
    <li>Paste this in <strong>Callback URL</strong>:<pre>{redirect}</pre></li>
    <li>Enable: <strong>Read marketplace Job Postings - Public</strong></li>
    <li>Save the key and copy new Client ID + Secret into <code>.env</code></li>
    <li>Restart the app → Connect Upwork</li>
  </ol>

  <p><a class="btn" href="{login_url}">Try Connect Upwork</a> &nbsp; <a href="/">Back to dashboard</a></p>
</body>
</html>"""


@router.get("/login")
def login(db: Session = Depends(get_db)):
    auth = UpworkAuth(db)
    if not auth.settings.upwork_client_id:
        raise HTTPException(status_code=400, detail="UPWORK_CLIENT_ID not set in .env")
    return RedirectResponse(auth.get_authorization_url())


@router.get("/callback")
def oauth_callback(code: str = Query(...), db: Session = Depends(get_db)):
    auth = UpworkAuth(db)
    try:
        auth.exchange_code(code)
    except UpworkCloudflareError:
        return RedirectResponse(f"/api/auth/manual?code={code}")
    except UpworkAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RedirectResponse("/?auth=success")


@router.get("/manual", response_class=HTMLResponse)
def auth_manual_page(code: str | None = Query(None), db: Session = Depends(get_db)):
    auth = UpworkAuth(db)
    curl_cmd = auth.get_manual_curl_command(code) if code else None
    code_block = f"<pre>{curl_cmd}</pre>" if curl_cmd else "<p>No code in URL. Connect Upwork first.</p>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Manual Upwork Token</title>
  <style>
    body {{ font-family: system-ui, sans-serif; max-width: 760px; margin: 2rem auto; padding: 0 1rem; line-height: 1.6; }}
    pre {{ background: #f4f4f4; padding: 1rem; overflow-x: auto; font-size: 0.85rem; }}
    .warn {{ background: #fff3cd; border: 1px solid #ffc107; padding: 1rem; border-radius: 8px; margin: 1rem 0; }}
    input {{ width: 100%; padding: 0.5rem; margin: 0.25rem 0 1rem; box-sizing: border-box; }}
    button {{ background: #14a800; color: #fff; border: none; padding: 0.6rem 1.2rem; border-radius: 6px; cursor: pointer; }}
    .ok {{ color: #14a800; display: none; }}
    .err {{ color: #c0392b; display: none; }}
  </style>
</head>
<body>
  <h1>Manual token setup</h1>
  <div class="warn">
    <strong>Cloudflare blocked automatic token exchange.</strong>
    This is common when exchanging the code from a server. Run the curl command below
    in <em>your terminal</em> (replace YOUR_CLIENT_SECRET), then paste the tokens here.
  </div>

  <h2>Option A — curl in your terminal</h2>
  {code_block}

  <h2>Option B — paste tokens</h2>
  <label>Access token</label>
  <input id="access_token" type="text" placeholder="oauth2v2_..." />
  <label>Refresh token (optional)</label>
  <input id="refresh_token" type="text" placeholder="oauth2v2_..." />
  <button type="button" onclick="saveTokens()">Save tokens</button>
  <p class="ok" id="ok">Saved! <a href="/">Go to dashboard</a></p>
  <p class="err" id="err"></p>

  <script>
    async function saveTokens() {{
      const access_token = document.getElementById('access_token').value.trim();
      const refresh_token = document.getElementById('refresh_token').value.trim();
      if (!access_token) {{ alert('Access token required'); return; }}
      const res = await fetch('/api/auth/token', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ access_token, refresh_token: refresh_token || null }})
      }});
      const data = await res.json().catch(() => ({{}}));
      if (res.ok) {{
        document.getElementById('ok').style.display = 'block';
        document.getElementById('err').style.display = 'none';
      }} else {{
        document.getElementById('err').textContent = data.detail || 'Failed';
        document.getElementById('err').style.display = 'block';
      }}
    }}
  </script>
  <p><a href="/">← Back to dashboard</a></p>
</body>
</html>"""


@router.post("/token")
def save_manual_token(payload: ManualTokenCreate, db: Session = Depends(get_db)):
    auth = UpworkAuth(db)
    auth.save_tokens_manual(payload.access_token, payload.refresh_token)
    return {"message": "Tokens saved", "authenticated": True}


@router.post("/exchange")
def exchange_code_manual(payload: ExchangeCodeRequest, db: Session = Depends(get_db)):
    """Try exchanging an auth code (may still hit Cloudflare from server)."""
    auth = UpworkAuth(db)
    try:
        auth.exchange_code(payload.code.strip())
    except UpworkCloudflareError as exc:
        raise HTTPException(
            status_code=403,
            detail={
                "message": str(exc),
                "manual_page": "/api/auth/manual",
                "curl": auth.get_manual_curl_command(payload.code.strip()),
            },
        ) from exc
    except UpworkAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"message": "Connected", "authenticated": True}
