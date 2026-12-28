"""ChatGPT with your own account ("Sign in with ChatGPT"): translates using your Plus/Pro plan usage, no API key.

Flow for open-source apps that run locally (documentation: developers.openai.com/siwc):
- Browser login with OAuth + PKCE and a redirect back to http://127.0.0.1:<port>/auth/callback. The first time
  the app registers with client_id=dynamic_agent_client and OpenAI returns this installation's own client_id,
  which is stored and reused.
- Tokens: the access token lasts 1 h, the refresh token 30 days and rotates on every refresh (the new one is saved).
- Translation: POST https://api.openai.com/v1/responses with store=false and stream=true.
- Usage counts against your plan limits; you can cap the app at chatgpt.com/settings/usage.

The credentials are stored as this provider's "key", encrypted with DPAPI.
"""
from __future__ import annotations
import json
import logging
import re
import secrets as pysecrets
import threading
import time
import urllib.parse
import uuid

from ..lazyreq import LazyRequests, LazySession

from .base import Provider
from . import jwtcheck
from .oauth import LoopbackLogin, pkce_pair
from .prompt import AIError, parse_reply, system_prompt, user_prompt

log = logging.getLogger(__name__)
requests = LazyRequests()  # the real module is imported on first use (app/lazyreq.py)

AUTH_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
ISSUER = "https://auth.openai.com"
API = "https://api.openai.com/v1"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
USE_SCOPE = "chatgpt.tokens.use.direct"
APP_NAME = "Dota Chat Translator"
USAGE_PAGE = "https://chatgpt.com/settings/usage"

# When the credentials change (refresh), the owner is told so it can save them: fn(creds_json: str)
SAVE_HOOK = None
_SAVE_LOCK = threading.Lock()

_REAUTH = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
           "refresh_token_invalidated", "refresh_token_reused"}


class NeedsLogin(AIError):
    pass


def _fetch_jwks() -> dict:
    """OpenAI's published signing keys (location taken from the OIDC discovery document)."""
    uri = f"{ISSUER}/.well-known/jwks.json"
    try:
        disc = requests.get(f"{ISSUER}/.well-known/openid-configuration", timeout=10).json()
        found = disc.get("jwks_uri") if isinstance(disc, dict) else None
        if isinstance(found, str) and found.startswith(ISSUER + "/"):
            uri = found
    except (requests.RequestException, ValueError):
        pass  # fall back to the documented location
    response = requests.get(uri, timeout=10)
    response.raise_for_status()
    return response.json()


def _verified_id_claims(id_token: str, client_id: str, nonce: str, jwks: dict | None = None) -> dict:
    """Validate the ID token as OpenAI's documentation requires: signature against the published JWKS,
    issuer, audience (the issued client id), expiry and the nonce of this attempt."""
    try:
        return jwtcheck.verify_id_token(id_token, jwks if jwks is not None else _fetch_jwks(),
                                        issuer=ISSUER, audience=client_id, nonce=nonce)
    except jwtcheck.InvalidToken as e:
        raise AIError(f"invalid identity token from OpenAI ({e})") from e
    except (requests.RequestException, ValueError) as e:
        raise AIError("could not fetch OpenAI's signing keys to verify the sign-in") from e


def login(host_id: str, saved: dict | None = None, cancel: threading.Event | None = None) -> dict:
    """Open the browser to sign in. Returns the credentials (dict) or raises AIError.
    saved: previous credentials (to reuse the registered client_id and the account)."""
    saved = saved or {}
    client_id = saved.get("client_id", "")
    verifier, challenge = pkce_pair()
    state, nonce = pysecrets.token_urlsafe(24), pysecrets.token_urlsafe(24)
    srv = LoopbackLogin("/auth/callback", ports=(1455, 1456, 1457, 0))
    params = {"client_id": client_id or "dynamic_agent_client", "ext_agent_host_id": host_id,
              "response_type": "code", "redirect_uri": srv.redirect_uri, "scope": SCOPES, "resource": API,
              "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
    if not client_id:
        params["agent_name_hint"] = APP_NAME
    elif saved.get("id_token"):
        params["id_token_hint"] = saved["id_token"]
    srv.open(f"{AUTH_URL}?{urllib.parse.urlencode(params, quote_via=urllib.parse.quote)}")
    got = srv.wait(cancel)
    if got.get("state") != state:
        raise AIError("invalid sign-in response (state)")
    if got.get("error"):
        if got["error"] == "access_denied":
            raise AIError("permission to use your ChatGPT plan was not granted")
        raise AIError(f"OpenAI rejected the sign-in: {got.get('error_description') or got['error']}")
    issued = got.get("client_id", "")
    if client_id and issued and issued != client_id:
        raise AIError("invalid sign-in response (client_id)")
    client_id = client_id or issued
    if not client_id:
        raise AIError("OpenAI did not complete the app registration; try again")
    try:
        r = requests.post(TOKEN_URL, data={"grant_type": "authorization_code", "client_id": client_id,
                                           "code": got.get("code", ""), "code_verifier": verifier,
                                           "redirect_uri": srv.redirect_uri, "resource": API}, timeout=20)
    except requests.RequestException as e:
        raise AIError("no connection to OpenAI") from e
    if r.status_code >= 400:
        raise AIError(f"OpenAI did not return the tokens ({r.status_code}): {r.text[:200]}")
    tok = r.json()
    claims = _verified_id_claims(tok.get("id_token", ""), client_id, nonce)
    if USE_SCOPE not in (tok.get("scope") or "").split():
        raise AIError("the account did not allow using the ChatGPT plan in this app")
    creds = {"client_id": client_id, "access_token": tok["access_token"],
             "refresh_token": tok.get("refresh_token", ""), "id_token": tok.get("id_token", ""),
             "expires_at": time.time() + float(tok.get("expires_in", 3600)), "email": claims.get("email", ""),
             "sub": claims.get("sub", "")}
    log.info("ChatGPT: signed in")
    return creds


def revoke(creds: dict):
    """Sign out at OpenAI (revokes the refresh token). If it fails, nothing happens."""
    try:
        disc = requests.get(f"{ISSUER}/.well-known/openid-configuration", timeout=10).json()
        url = disc.get("revocation_endpoint")
        if url and creds.get("refresh_token"):
            requests.post(url, data={"token": creds["refresh_token"], "token_type_hint": "refresh_token",
                                     "client_id": creds.get("client_id", "")}, timeout=10)
    except Exception:
        log.info("ChatGPT: could not revoke the token (it is deleted locally anyway)")


def new_host_id() -> str:
    return f"urn:uuid:{uuid.uuid4()}"


class ChatGPTPlan(Provider):
    id = "chatgpt"
    label = "ChatGPT · your Plus/Pro plan (no key)"
    key_page = USAGE_PAGE
    model_hint = "chosen automatically"
    oauth = True

    def __init__(self):
        super().__init__()
        self.creds: dict = {}
        self._session = LazySession()
        self._lock = threading.Lock()
        self._chosen = ""
        self._dropped: set[str] = set()

    def configure(self, key="", model="", base_url=""):
        super().configure(key, model, base_url)
        try:
            creds = json.loads(self.key) if self.key else {}
        except ValueError:
            creds = {}
        with self._lock:
            if creds.get("refresh_token") != self.creds.get("refresh_token"):
                self._chosen = ""
            self.creds = creds

    @property
    def account(self) -> str:
        return self.creds.get("email", "")

    def _save(self):
        if SAVE_HOOK:
            with _SAVE_LOCK:
                try:
                    SAVE_HOOK(json.dumps(self.creds))
                except Exception:
                    log.exception("ChatGPT: could not save the credentials")

    def _access_token(self) -> str:
        try:
            return self._refresh_if_needed()
        except NeedsLogin:
            self._save()  # record that the session is no longer valid (outside the lock)
            raise

    def _refresh_if_needed(self) -> str:
        with self._lock:
            c = self.creds
            if not c.get("refresh_token") and not c.get("access_token"):
                raise NeedsLogin("sign in with ChatGPT in Settings")
            if c.get("access_token") and time.time() < c.get("expires_at", 0) - 120:
                return c["access_token"]
            try:
                r = self._session.post(TOKEN_URL, data={"grant_type": "refresh_token",
                                                        "client_id": c.get("client_id", ""),
                                                        "refresh_token": c.get("refresh_token", ""),
                                                        "resource": API}, timeout=(5, 20))
            except requests.RequestException as e:
                self.transport_failed()
                raise AIError("no connection to OpenAI") from e
            if r.status_code >= 400:
                try:
                    err = r.json().get("error", "")
                except ValueError:
                    err = ""
                if isinstance(err, dict):
                    err = err.get("code", "")
                if err in _REAUTH or r.status_code in (400, 401):
                    self.creds = {k: v for k, v in c.items() if k in ("client_id", "email", "id_token")}
                    self.pause(600)
                    raise NeedsLogin("the ChatGPT session expired; sign in again in Settings")
                self.pause(60)
                raise AIError(f"OpenAI did not renew the session ({r.status_code})")
            tok = r.json()
            c.update(access_token=tok["access_token"], refresh_token=tok.get("refresh_token") or c["refresh_token"],
                     expires_at=time.time() + float(tok.get("expires_in", 3600)))
            if tok.get("id_token"):
                c["id_token"] = tok["id_token"]
        self._save()
        return c["access_token"]

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._access_token()}", "Content-Type": "application/json"}

    def resolved_model(self) -> str:
        if self.model:
            return self.model
        if self._chosen:
            return self._chosen
        try:
            r = self._session.get(f"{API}/models", headers=self._headers(), timeout=(5, 15))
        except requests.RequestException as e:
            self.transport_failed()
            raise AIError("no connection to OpenAI") from e
        self._check_status(r)
        data = r.json()
        models = data.get("models") or data.get("data") or []
        slugs = [m.get("slug") or m.get("id") for m in models
                 if (m.get("visibility", "list") == "list") and (m.get("slug") or m.get("id"))]
        if not slugs:
            raise AIError("your ChatGPT account has no models available for apps")
        # for short chat, prefer a fast one if there is one
        fast = [s for s in slugs if re.search(r"mini|nano|fast|instant", s, re.I)]
        self._chosen = (fast or slugs)[0]
        log.info("ChatGPT: model chosen %s (available: %s)", self._chosen, ", ".join(slugs[:8]))
        return self._chosen

    def _check_status(self, r: requests.Response):
        if r.status_code < 400:
            return
        code, detail = "", r.text[:200]
        try:
            body = r.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                code, detail = err.get("code") or "", err.get("message") or detail
            elif isinstance(body.get("detail"), str):
                detail = body["detail"]
        self._raise_code(code, r.status_code, detail)

    def _raise_code(self, code: str, status: int, detail: str = ""):
        if code == "subscription_sharing_usage_limit_exceeded":
            # A plan/app usage limit (not a per-minute rate): pause and point to the usage page. The adaptive
            # request governor must not learn a request-rate budget from it.
            self.pause(300)
            raise AIError(f"your ChatGPT plan usage limit was reached (see {USAGE_PAGE})")
        if status == 429:
            self.pause(300)
            raise AIError(f"ChatGPT rate limit reached (see {USAGE_PAGE})", rate_limited=True)
        if code == "subscription_sharing_user_not_eligible":
            self.pause(3600)
            raise AIError("your ChatGPT account cannot use the plan in apps (Plus or Pro is required)")
        if code in ("subscription_sharing_usage_unavailable", "subscription_sharing_user_unavailable") or \
                status in (502, 503, 504):
            self.pause(30)
            raise AIError("the ChatGPT plan is not available right now")
        if code == "subscription_sharing_invalid_user" or status == 401:
            self.pause(120)
            with self._lock:
                self.creds["expires_at"] = 0  # force a refresh next time
            raise AIError("OpenAI did not accept the session; if it continues, sign in again")
        if status == 403:
            self.pause(600)
            raise AIError(f"OpenAI denied access: {detail or code}")
        raise AIError(f"OpenAI rejected the request ({status or 'stream'}): {detail or code}")

    def translate(self, text, target, context=None):
        model = self.resolved_model()
        body = {"model": model, "instructions": system_prompt(target),
                "input": [{"role": "user", "content": user_prompt(text, context)}],
                "store": False, "stream": True}
        if "reasoning" not in self._dropped:
            body["reasoning"] = {"effort": "low"}
        for _attempt in range(2):
            try:
                r = self._session.post(f"{API}/responses", headers=self._headers(), data=json.dumps(body),
                                       stream=True, timeout=(3, 12))
            except requests.RequestException as e:
                self.transport_failed()
                raise AIError("no connection to OpenAI") from e
            self.transport_ok()
            if r.status_code == 400 and "reasoning" in body and "reasoning" in r.text:
                log.info("ChatGPT/%s does not support 'reasoning'; sending without it", model)
                self._dropped.add("reasoning")
                body.pop("reasoning")
                continue
            break
        self._check_status(r)
        out, done = [], False
        try:
            for line in r.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    ev = json.loads(payload)
                except ValueError:
                    continue
                kind = ev.get("type", "")
                if kind == "response.output_text.delta":
                    out.append(ev.get("delta", ""))
                elif kind == "response.completed":
                    done = True
                    break
                elif kind in ("response.failed", "error", "response.incomplete"):
                    err = (ev.get("response") or {}).get("error") or ev.get("error") or {}
                    code = err.get("code", "") if isinstance(err, dict) else ""
                    if code == "subscription_sharing_unsupported_capability" and err.get("param") == "reasoning":
                        self._dropped.add("reasoning")
                    self._raise_code(code, 0, err.get("message", kind) if isinstance(err, dict) else kind)
        except requests.RequestException as e:
            raise AIError("the connection to OpenAI was interrupted") from e
        finally:
            r.close()
        if not done:
            raise AIError("incomplete response from ChatGPT")
        return parse_reply("".join(out))
