import httpx

from app.config import Settings, get_settings
from app.upwork.queries import JOB_HIRE_STATUS_QUERY, JOB_SEARCH_QUERY


class UpworkAPIError(Exception):
    pass


class UpworkRateLimitError(UpworkAPIError):
    pass


class UpworkCloudflareError(UpworkAPIError):
    pass


def _is_cloudflare_block(text: str, status_code: int) -> bool:
    if status_code == 403 and "cloudflare" in text.lower():
        return True
    return "you have been blocked" in text.lower()


class UpworkClient:
    def __init__(self, access_token: str, settings: Settings | None = None):
        self.access_token = access_token
        self.settings = settings or get_settings()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        }

    def _post_graphql(self, payload: dict):
        headers = self._headers()
        url = self.settings.upwork_graphql_url

        try:
            from curl_cffi import requests as curl_requests

            return curl_requests.post(
                url,
                json=payload,
                headers=headers,
                impersonate="chrome120",
                timeout=60,
            )
        except ImportError:
            pass

        with httpx.Client(timeout=60.0, follow_redirects=True) as client:
            return client.post(url, json=payload, headers=headers)

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        payload = {"query": query}
        if variables:
            payload["variables"] = variables

        response = self._post_graphql(payload)
        body = response.text

        if response.status_code == 429:
            raise UpworkRateLimitError(
                "Upwork rate limit reached. Stopping to protect your account. Try again later."
            )

        if response.status_code == 401:
            raise UpworkAPIError("Unauthorized — token expired or invalid. Re-authenticate or update tokens.")

        if _is_cloudflare_block(body, response.status_code):
            raise UpworkCloudflareError(
                "Upwork API blocked by Cloudflare. Try again later or from a different network."
            )

        if response.status_code != 200:
            raise UpworkAPIError(f"Upwork API HTTP {response.status_code}: {body[:300]}")

        try:
            data = response.json()
        except ValueError as exc:
            raise UpworkAPIError(f"Upwork returned non-JSON response: {body[:300]}") from exc

        payload_data = data.get("data")
        errors = data.get("errors") or []
        if errors and not payload_data:
            messages = [e.get("message", str(e)) for e in errors]
            raise UpworkAPIError("; ".join(messages))

        return payload_data or {}

    def search_jobs(self, keyword: str, after: str = "0", page_size: int | None = None) -> dict:
        page_size = page_size or self.settings.jobs_per_page
        variables = {
            "filter": {
                "searchExpression_eq": keyword,
                "pagination_eq": {"after": after, "first": page_size},
            }
        }
        return self.graphql(JOB_SEARCH_QUERY, variables)

    def get_job_activity(self, job_id: str) -> dict | None:
        """Fetch hire + invite activity counts. None if job is missing/unavailable."""
        data = self.graphql(JOB_HIRE_STATUS_QUERY, {"id": job_id})
        posting = data.get("marketplaceJobPosting")
        if not posting:
            return None
        return (posting.get("activityStat") or {}).get("jobActivity") or {}

    def get_job_hire_count(self, job_id: str) -> int | None:
        """Fetch only totalHired for a job. Returns None if job is missing/unavailable."""
        activity = self.get_job_activity(job_id)
        if activity is None:
            return None
        hired = activity.get("totalHired")
        if hired is None:
            return None
        try:
            return int(hired)
        except (TypeError, ValueError):
            return None
