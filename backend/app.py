"""Relay website + API: landing page, sign-in, downloads and token checks.

Runs on Render (see render.yaml). The backend never receives Gemini keys,
screenshots or audio: those stay on the user's computer.
"""

import os
import re
import time
from pathlib import Path

import httpx
import jwt
from cryptography.x509 import load_pem_x509_certificate
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
REPO = os.getenv("RELAY_REPO", "TinevimboMusingadi/Skydive-clone-")
FIREBASE = {
    "apiKey": os.getenv("FIREBASE_API_KEY", ""),
    "authDomain": os.getenv("FIREBASE_AUTH_DOMAIN", ""),
    "projectId": os.getenv("FIREBASE_PROJECT_ID", ""),
    "appId": os.getenv("FIREBASE_APP_ID", ""),
}
CERTS = "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
LOOPBACK = re.compile(r"^http://127\.0\.0\.1:\d{2,5}/cb$")
PATTERNS = {
    "windows": re.compile(r"\.exe$", re.I),
    "mac": re.compile(r"\.dmg$", re.I),
    "linux": re.compile(r"\.AppImage$", re.I),
}

app = FastAPI(title="Relay", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
_cache = {}


def cached(key, ttl, fetch):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    value = fetch()
    _cache[key] = (time.time(), value)
    return value


def latest_release():
    def fetch():
        try:
            r = httpx.get(f"https://api.github.com/repos/{REPO}/releases/latest",
                          headers={"Accept": "application/vnd.github+json"}, timeout=10)
            return r.json() if r.status_code == 200 else {}
        except httpx.HTTPError:
            return {}
    return cached("release", 600, fetch)


def page(name):
    html = (ROOT / "static" / name).read_text()
    for key, value in FIREBASE.items():
        html = html.replace("{{" + key + "}}", value)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/", response_class=HTMLResponse)
def landing():
    return page("index.html")


@app.get("/login", response_class=HTMLResponse)
def login(redirect: str = "", state: str = ""):
    # Desktop sign-in may only hand tokens to the local app on this machine.
    if redirect and (not LOOPBACK.match(redirect) or not re.fullmatch(r"[0-9a-f]{16,64}", state)):
        raise HTTPException(400, "Invalid sign-in request")
    return page("login.html")


@app.get("/download/{platform}")
def download(platform: str):
    pattern = PATTERNS.get(platform)
    if not pattern:
        raise HTTPException(404, "Unknown platform")
    release = latest_release()
    for asset in release.get("assets", []):
        if pattern.search(asset["name"]) and "portable" not in asset["name"].lower():
            return RedirectResponse(asset["browser_download_url"], 302)
    for asset in release.get("assets", []):
        if pattern.search(asset["name"]):
            return RedirectResponse(asset["browser_download_url"], 302)
    return RedirectResponse(f"https://github.com/{REPO}/releases", 302)


@app.get("/api/version")
def version():
    release = latest_release()
    return {"version": (release.get("tag_name") or "").lstrip("v") or None,
            "url": release.get("html_url"),
            "assets": [a["name"] for a in release.get("assets", [])]}


def verify(token):
    """Check a Firebase ID token against Google's public signing certificates."""
    certs = cached("certs", 3600, lambda: httpx.get(CERTS, timeout=10).json())
    kid = jwt.get_unverified_header(token).get("kid")
    if kid not in certs:
        _cache.pop("certs", None)
        raise HTTPException(401, "Unknown signing key")
    key = load_pem_x509_certificate(certs[kid].encode()).public_key()
    project = FIREBASE["projectId"]
    return jwt.decode(token, key, algorithms=["RS256"], audience=project,
                      issuer=f"https://securetoken.google.com/{project}",
                      options={"require": ["exp", "iat", "sub"]})


@app.get("/api/me")
def me(authorization: str = Header("")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing token")
    try:
        claims = verify(authorization[7:])
    except HTTPException:
        raise
    except Exception as error:  # noqa: BLE001 - any decode failure is a 401
        raise HTTPException(401, f"Invalid token: {type(error).__name__}") from None
    return {"uid": claims["sub"], "email": claims.get("email"), "name": claims.get("name"),
            "verified": claims.get("email_verified", False)}


@app.get("/healthz")
def health():
    return {"ok": True}


@app.get("/favicon.ico")
def favicon():
    return FileResponse(ROOT / "static" / "icon.svg", media_type="image/svg+xml")


@app.exception_handler(404)
def not_found(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Not found"}, 404)
    return RedirectResponse("/", 302)
