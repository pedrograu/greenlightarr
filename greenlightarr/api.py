"""Calls to Telegram, Seerr, Radarr and Sonarr, and the log."""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request


def log(message):
    print(message, file=sys.stderr, flush=True)


class ApiError(Exception):
    """Its text is safe to log and show: it never holds a URL, which for Telegram has the token."""

    def __init__(self, service, status=None, detail=""):
        self.service, self.status, self.detail = service, status, detail
        super().__init__(f"{service}: {f'error {status}' if status else 'no answer'}")


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Following a redirect would send the API key to another address."""

    def redirect_request(self, *args):
        return None


class Api:
    opener = urllib.request.build_opener(NoRedirects, urllib.request.ProxyHandler({}))

    def __init__(self, service, base, headers=None):
        self.service, self.base, self.headers = service, base.rstrip("/"), headers or {}

    def call(self, method, path, query=None, body=None, timeout=20):
        # Every special character escaped, as Seerr's own pages send a search.
        encoded = urllib.parse.urlencode(query, quote_via=urllib.parse.quote) if query else ""
        url = self.base + path + ("?" + encoded if encoded else "")
        data = None if body is None else json.dumps(body).encode()
        try:
            request = urllib.request.Request(
                url, data, {**self.headers, "Content-Type": "application/json"}, method=method
            )
            with self.opener.open(request, timeout=timeout) as response:
                return json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            with error:
                detail = error.read(2000).decode(errors="replace")
            raise ApiError(self.service, error.code, detail) from None
        except Exception:
            raise ApiError(self.service) from None
