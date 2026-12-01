"""Minimal Kroger public API client (stdlib only).

Docs: https://developer.kroger.com/documentation/public/
- Products / Locations use an app token (client_credentials).
- Cart add uses a *user* token (authorization_code flow, scope cart.basic:write).
"""
import base64
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import config

BASE = "https://api.kroger.com/v1"
TOKEN_URL = f"{BASE}/connect/oauth2/token"
AUTHORIZE_URL = f"{BASE}/connect/oauth2/authorize"
USER_SCOPES = "cart.basic:write product.compact"  # no profile/account scope needed


class KrogerError(RuntimeError):
    pass


def _request(method, url, *, headers=None, data=None, params=None):
    if params:
        url = f"{url}?{urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})}"
    body = None
    if data is not None:
        body = data if isinstance(data, bytes) else data.encode()
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw.strip() else None)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        raise KrogerError(f"{method} {url} -> HTTP {e.code}: {detail}") from None


class Kroger:
    def __init__(self):
        self.env = config.load_env()
        self.cfg = config.load_config()
        if not self.env.get("KROGER_CLIENT_ID") or not self.env.get("KROGER_CLIENT_SECRET"):
            raise KrogerError(
                "Missing KROGER_CLIENT_ID / KROGER_CLIENT_SECRET. Copy .env.example to .env "
                "and fill it in (see README > Setup)."
            )

    # ---------- tokens ----------
    def _basic(self):
        raw = f"{self.env['KROGER_CLIENT_ID']}:{self.env['KROGER_CLIENT_SECRET']}".encode()
        return "Basic " + base64.b64encode(raw).decode()

    def _token_request(self, form):
        _, tok = _request(
            "POST", TOKEN_URL,
            headers={"Authorization": self._basic(),
                     "Content-Type": "application/x-www-form-urlencoded"},
            data=urllib.parse.urlencode(form),
        )
        tok["expires_at"] = time.time() + int(tok.get("expires_in", 1800)) - 60
        return tok

    def _tokens(self):
        return config.read_json(config.TOKENS_FILE, {}) or {}

    def _save_tokens(self, toks):
        config.write_private_json(config.TOKENS_FILE, toks)

    def app_token(self):
        toks = self._tokens()
        app = toks.get("app")
        if not app or app["expires_at"] < time.time():
            app = self._token_request({"grant_type": "client_credentials", "scope": "product.compact"})
            toks["app"] = app
            self._save_tokens(toks)
        return app["access_token"]

    def user_token(self):
        toks = self._tokens()
        user = toks.get("user")
        if not user:
            raise KrogerError("Not signed in to Kroger. Run: ./km auth")
        if user["expires_at"] < time.time():
            if not user.get("refresh_token"):
                raise KrogerError("Kroger session expired. Run: ./km auth")
            refreshed = self._token_request(
                {"grant_type": "refresh_token", "refresh_token": user["refresh_token"]})
            refreshed.setdefault("refresh_token", user["refresh_token"])
            toks["user"] = user = refreshed
            self._save_tokens(toks)
        return user["access_token"]

    def auth_url(self):
        """Build the Kroger sign-in URL and remember its state for the callback."""
        state = secrets.token_urlsafe(16)
        config.write_private_json(config.DATA / "auth_state.json", {"state": state})
        return state, AUTHORIZE_URL + "?" + urllib.parse.urlencode({
            "scope": USER_SCOPES, "response_type": "code",
            "client_id": self.env["KROGER_CLIENT_ID"],
            "redirect_uri": self.env["KROGER_REDIRECT_URI"], "state": state,
        })

    def finish_login(self, params):
        """Exchange the ?code= from Kroger's redirect for a user token."""
        pending = config.read_json(config.DATA / "auth_state.json", {}) or {}
        if params.get("error"):
            raise KrogerError(f"Kroger sign-in error: {params.get('error')} "
                              f"{params.get('error_description', '')}".strip())
        if "code" not in params:
            raise KrogerError(f"No ?code= in the redirect: {params}")
        if params.get("state") != pending.get("state"):
            raise KrogerError("Sign-in state mismatch (stale link?). Run ./km auth again.")
        tok = self._token_request({"grant_type": "authorization_code", "code": params["code"],
                                   "redirect_uri": self.env["KROGER_REDIRECT_URI"]})
        toks = self._tokens()
        toks["user"] = tok
        self._save_tokens(toks)
        (config.DATA / "auth_state.json").unlink(missing_ok=True)
        return tok

    def login_from_redirect(self, redirect_url):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(redirect_url.strip()).query)
        return self.finish_login({k: v[0] for k, v in q.items()})

    def login(self, open_browser=True, timeout=300):
        """Authorization-code flow with a localhost callback server."""
        redirect = self.env["KROGER_REDIRECT_URI"]
        parsed = urllib.parse.urlparse(redirect)
        if parsed.hostname not in ("localhost", "127.0.0.1"):
            raise KrogerError("KROGER_REDIRECT_URI must point at localhost for ./km auth")
        result = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                if u.path != parsed.path:      # favicon etc.
                    self.send_response(404); self.end_headers(); return
                result.update({k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<h2>Kroger-Maxxing: got it. You can close this tab.</h2>"
                                 if "code" in result else
                                 b"<h2>Sign-in failed. Check the terminal.</h2>")

            def log_message(self, *a):
                pass

        try:
            server = HTTPServer((parsed.hostname, parsed.port or 80), Handler)
        except OSError as e:
            raise KrogerError(
                f"Can't listen on {parsed.hostname}:{parsed.port} ({e.strerror}). Another "
                f"./km auth may still be running — stop it, or use: ./km auth --manual") from None
        _, url = self.auth_url()
        print(f"Sign in to Kroger in your browser. If it didn't open, visit:\n  {url}\n"
              f"Waiting up to {timeout // 60} min for the redirect to {redirect} ...", flush=True)
        if open_browser:
            threading.Timer(0.5, webbrowser.open, args=(url,)).start()
        server.timeout = 5
        deadline = time.time() + timeout
        while not result and time.time() < deadline:
            server.handle_request()
        server.server_close()
        if not result:
            raise KrogerError("Timed out waiting for Kroger sign-in. Run ./km auth again "
                              "(or ./km auth --manual).")
        return self.finish_login(result)

    # ---------- endpoints ----------
    def _get(self, path, params, user=False):
        token = self.user_token() if user else self.app_token()
        _, body = _request("GET", f"{BASE}{path}", params=params,
                           headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        return body

    def locations(self, zip_code, limit=10, chain="KROGER"):
        return self._get("/locations", {"filter.zipCode.near": zip_code,
                                        "filter.limit": limit, "filter.chain": chain})["data"]

    def search_products(self, term, location_id=None, limit=25, brand=None, start=None):
        location_id = location_id or self.cfg.get("location_id")
        if not location_id:
            raise KrogerError("No store set. Run: ./km stores <zip> --set <locationId>")
        # API constraints: term >= 3 chars, <= 8 words; limit <= 50
        term = " ".join(term.split()[:8])
        return self._get("/products", {
            "filter.term": term, "filter.locationId": location_id,
            "filter.limit": min(int(limit), 50), "filter.brand": brand, "filter.start": start,
        }).get("data", [])

    def product(self, product_id, location_id=None):
        location_id = location_id or self.cfg.get("location_id")
        return self._get(f"/products/{product_id}", {"filter.locationId": location_id})["data"]

    def profile(self):
        return self._get("/identity/profile", {}, user=True)["data"]

    def add_to_cart(self, items, modality=None):
        """items: [{"upc": "...", "quantity": n}]. Kroger ADDS to existing quantities
        and the public API cannot read or remove cart items."""
        modality = modality or self.cfg.get("modality", "PICKUP")
        payload = {"items": [{"upc": i["upc"], "quantity": int(i["quantity"]),
                              "modality": modality} for i in items]}
        status, _ = _request(
            "PUT", f"{BASE}/cart/add", data=json.dumps(payload),
            headers={"Authorization": f"Bearer {self.user_token()}",
                     "Content-Type": "application/json", "Accept": "application/json"})
        return status
