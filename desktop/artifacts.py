"""Things RioFlow shows in the chat: a small web page, a drawing, a diagram, a chart, a picture or code.

Each is one file in RIO_HOME/artifacts/<chat>. The app runs pages in a sealed frame (desktop/web/js/artifacts.js): they
can't reach RioFlow, its key or the user's files.
"""
from __future__ import annotations

import base64
import re
import uuid
from pathlib import Path

from desktop import chats, config, scene3d

DIR = config.HOME / "artifacts"
KINDS = {"html": "html", "svg": "svg", "mermaid": "mmd", "react": "jsx", "markdown": "md", "code": "txt", "3d": "json"}
BY_FILE = {".html": "html", ".htm": "html", ".svg": "svg", ".mmd": "mermaid", ".jsx": "react", ".md": "markdown"}
PICTURES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}
BIGGEST = 2_000_000


def show(chat_id: str, title: str, kind: str = "", content: str = "", language: str = "", file: Path | None = None) -> dict:
    """Keep it, and say what the app should draw."""
    title = " ".join(str(title or "").split())[:80] or "Untitled"
    if file:
        ext = file.suffix.lower()
        if ext in PICTURES:
            name = chats.save_picture(chat_id, f"data:image/{PICTURES[ext]};base64," + base64.b64encode(file.read_bytes()).decode())
            return {"artifact": name, "kind": "picture", "title": title}
        if file.stat().st_size > BIGGEST:
            raise ValueError(f"{file.name} is too big to show (over 2 MB)")
        content = file.read_text(encoding="utf-8", errors="replace")
        kind, language = kind or BY_FILE.get(ext, "code"), language or ext[1:]
    kind = kind or "html"
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if not str(content).strip():
        raise ValueError("give content, or the file_path of a file to show")
    if len(content) > BIGGEST:
        raise ValueError("this is too big to show (over 2 MB)")
    chats._file(chat_id)                       # refuses a bad id
    name = f"{uuid.uuid4().hex[:12]}.{KINDS[kind]}"
    (DIR / chat_id).mkdir(parents=True, exist_ok=True)
    (DIR / chat_id / name).write_text(content, encoding="utf-8")
    return {"artifact": f"{chat_id}/{name}", "kind": kind, "title": title, **({"language": re.sub(r"[^\w+#-]", "", language)[:20]} if language else {})}


def show_3d(chat_id: str, title: str, objects, links=None, surface=None) -> dict:
    return show(chat_id, title, "3d", scene3d.checked(objects, links, surface))


def path(chat_id: str, name: str) -> Path:
    file = (config.IMAGES if re.fullmatch(r"[0-9a-f]{12}\.(jpg|png|webp)", name) else DIR) / chat_id / name
    if not chat_id.isalnum() or not re.fullmatch(r"[0-9a-f]{12}\.\w{2,4}", name) or not file.is_file():
        raise KeyError(name)
    return file


def save(chat_id: str, name: str, title: str, language: str = "") -> Path:
    """A copy in the user's Downloads folder; never over a file that is there."""
    source = path(chat_id, name)
    ext = source.suffix if source.suffix != ".txt" else "." + ({"python": "py", "javascript": "js", "typescript": "ts"}.get(language, "") or (
        language if re.fullmatch(r"[a-z0-9]{1,5}", language) else "txt"))
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip(" .")[:60] or "RioFlow"
    folder = Path.home() / "Downloads"
    folder.mkdir(exist_ok=True)
    target, n = folder / (stem + ext), 2
    while target.exists():
        target, n = folder / f"{stem} ({n}){ext}", n + 1
    target.write_bytes(source.read_bytes())
    return target
