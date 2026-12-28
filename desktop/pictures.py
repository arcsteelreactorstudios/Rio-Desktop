"""Pictures made from a description by Pollinations (gen.pollinations.ai), with the user's own key. Only the description is sent."""
from __future__ import annotations

import base64
from urllib.parse import quote

import keyring
import requests

from desktop import chats, config

API = "https://gen.pollinations.ai/image/"
MODEL = "black-forest-labs/flux.2-klein-4b"
MOST = 2_359_296                               # points in one picture
_NAME = "pictures"                             # in Windows Credential Manager
_key: str | None = None
SAYS = {401: "Pollinations doesn't accept the key. The user can enter another in Settings > Tools.", 402: "The user's Pollinations account has nothing left.",
        429: "Too many pictures at once. Try again in a minute."}


def key() -> str:
    global _key
    if _key is None:
        _key = keyring.get_password(config.KEYRING_SERVICE, _NAME) or ""
    return _key


def set_key(value: str):
    """An empty one removes it."""
    global _key
    value = str(value).strip()
    if value:
        keyring.set_password(config.KEYRING_SERVICE, _NAME, value)
    elif key():
        keyring.delete_password(config.KEYRING_SERVICE, _NAME)
    _key = value


def make(chat_id: str, description: str, title: str = "", width: int = 1024, height: int = 1024) -> dict:
    """Shown in the chat like any artifact."""
    if not key():
        raise ValueError("Making pictures isn't set up: the user has to enter a Pollinations key in Settings > Tools.")
    width, height = (max(256, min(int(n or 1024), 2048)) for n in (width, height))
    if width * height > MOST:
        less = (MOST / (width * height)) ** 0.5
        width, height = int(width * less), int(height * less)
    r = requests.get(API + quote(str(description)[:1500], safe=""), params={"model": MODEL, "width": width, "height": height, "seed": -1},
                     headers={"Authorization": f"Bearer {key()}"}, timeout=(10, 180))
    if r.status_code != 200:
        raise RuntimeError(SAYS.get(r.status_code, f"The picture service answered with error {r.status_code}."))
    kind = r.headers.get("content-type", "").split(";")[0]
    if kind not in ("image/png", "image/jpeg", "image/webp"):
        raise RuntimeError("The picture service sent no picture.")
    name = chats.save_picture(chat_id, f"data:{kind};base64," + base64.b64encode(r.content).decode())
    return {"artifact": name, "kind": "picture", "title": " ".join(str(title or description).split())[:80]}
