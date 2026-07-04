from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import OAuthToken


class UpworkAuthError(Exception):
    pass


class UpworkCloudflareError(UpworkAuthError):
    """Token endpoint blocked by Cloudflare — use manual token exchange."""


def _is_cloudflare_block(response_text: str, status_code: int) -> bool:
    if status_code == 403 and "cloudflare" in response_text.lower():
        return True
    return "you have been blocked" in response_text.lower()


def _token_headers() -> dict[str, str]:
    return {
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Origin": "https://www.upwork.com",
        "Referer": "https://www.upwork.com/",
    }


class UpworkAuth:
    def __init__(self, db: Session, settings: Settings | None = None):
        self.db = db
        self.settings = settings or get_settings()

    def get_authorization_url(self) -> str:
        params = {
            "client_id": self.settings.upwork_client_id,
            "redirect_uri": self.settings.effective_redirect_uri,
            "response_type": "code",
        }
        return f"{self.settings.upwork_auth_url}?{urlencode(params)}"

    def get_manual_curl_command(self, code: str) -> str:
        redirect = self.settings.effective_redirect_uri
        return (
            f"curl -s -X POST '{self.settings.upwork_token_url}' \\\n"
            f"  -H 'Content-Type: application/x-www-form-urlencoded' \\\n"
            f"  -d 'grant_type=authorization_code' \\\n"
            f"  -d 'client_id={self.settings.upwork_client_id}' \\\n"
            f"  -d 'client_secret=YOUR_CLIENT_SECRET' \\\n"
            f"  -d 'code={code}' \\\n"
            f"  -d 'redirect_uri={redirect}'"
        )

    def save_tokens_manual(self, access_token: str, refresh_token: str | None = None) -> OAuthToken:
        return self._save_token(
            {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
                "expires_in": 86400,
            }
        )

    def _save_token(self, data: dict) -> OAuthToken:
        expires_at = None
        if expires_in := data.get("expires_in"):
            expires_at = datetime.utcnow() + timedelta(seconds=int(expires_in))

        existing = self.db.query(OAuthToken).order_by(OAuthToken.id.desc()).first()
        if existing:
            existing.access_token = data["access_token"]
            existing.refresh_token = data.get("refresh_token") or existing.refresh_token
            existing.token_type = data.get("token_type", "Bearer")
            existing.expires_at = expires_at
            token = existing
        else:
            token = OAuthToken(
                access_token=data["access_token"],
                refresh_token=data.get("refresh_token"),
                token_type=data.get("token_type", "Bearer"),
                expires_at=expires_at,
            )
            self.db.add(token)
        self.db.commit()
        self.db.refresh(token)
        return token

    def exchange_code(self, code: str) -> OAuthToken:
        payload = {
            "grant_type": "authorization_code",
            "client_id": self.settings.upwork_client_id,
            "client_secret": self.settings.upwork_client_secret,
            "code": code,
            "redirect_uri": self.settings.effective_redirect_uri,
        }
        return self._request_token(payload)

    def refresh_access_token(self, refresh_token: str) -> OAuthToken:
        payload = {
            "grant_type": "refresh_token",
            "client_id": self.settings.upwork_client_id,
            "client_secret": self.settings.upwork_client_secret,
            "refresh_token": refresh_token,
        }
        return self._request_token(payload)

    def _request_token(self, payload: dict) -> OAuthToken:
        response = self._post_token(payload)
        if response.status_code != 200:
            body = response.text
            if _is_cloudflare_block(body, response.status_code):
                raise UpworkCloudflareError(
                    "Upwork token endpoint blocked by Cloudflare from this server. "
                    "Use the manual token page: /api/auth/manual"
                )
            raise UpworkAuthError(f"Token request failed ({response.status_code}): {body[:500]}")

        data = response.json()
        if "access_token" not in data:
            raise UpworkAuthError(f"No access_token in response: {data}")
        return self._save_token(data)

    def _post_token(self, payload: dict):
        headers = _token_headers()
        url = self.settings.upwork_token_url

        try:
            from curl_cffi import requests as curl_requests

            return curl_requests.post(
                url,
                data=payload,
                headers=headers,
                impersonate="chrome120",
                timeout=30,
            )
        except ImportError:
            pass

        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            return client.post(url, data=payload, headers=headers)

    def get_valid_token(self) -> str:
        """Return a user-authorized OAuth token only (no silent client-credentials fallback)."""
        if self.settings.upwork_access_token:
            return self.settings.upwork_access_token

        token = self.db.query(OAuthToken).order_by(OAuthToken.id.desc()).first()
        if token:
            if token.expires_at and token.expires_at <= datetime.utcnow() + timedelta(minutes=2):
                if not token.refresh_token:
                    raise UpworkAuthError(
                        "Access token expired. Re-connect via /api/auth/login "
                        "or paste new tokens at /api/auth/manual"
                    )
                try:
                    token = self.refresh_access_token(token.refresh_token)
                except UpworkCloudflareError:
                    raise UpworkAuthError(
                        "Token refresh blocked by Cloudflare. Paste a fresh access token at /api/auth/manual"
                    ) from None
            return token.access_token

        if self.settings.upwork_refresh_token:
            try:
                token = self.refresh_access_token(self.settings.upwork_refresh_token)
            except UpworkCloudflareError:
                raise UpworkAuthError(
                    "Token refresh blocked by Cloudflare. Paste tokens at /api/auth/manual"
                ) from None
            return token.access_token

        raise UpworkAuthError(
            "Not connected. Visit /api/auth/login or paste tokens at /api/auth/manual"
        )

    def is_authenticated(self) -> bool:
        try:
            self.get_valid_token()
            return True
        except UpworkAuthError:
            return False
