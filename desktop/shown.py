"""Files that a reply names, shown under it: pictures, videos and audio play in the chat, documents and code can be read there.

Nothing here depends on the model calling a tool: the finished reply is searched for files that exist on this PC. Only those
files can be fetched, and only by the admin (desktop/people.py lets nobody else ask).
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

from desktop import chats, documents

MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
         ".avif": "image/avif", ".ico": "image/x-icon", ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/mp4",
         ".mkv": "video/x-matroska", ".ogv": "video/ogg", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".oga": "audio/ogg",
         ".opus": "audio/ogg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac"}
DRAWN = {".html": "html", ".htm": "html", ".svg": "svg", ".md": "markdown", ".pdf": "pdf", **{k: "document" for k in documents.KINDS}}
OPENS = ("image", "video", "audio", "html", "svg", "markdown", "pdf", "document")     # "Open" on anything else could run it
MOST, BIGGEST, PAGES = 12, 2_000_000, 8
_END = re.compile(r"\.\w{1,8}(?![\w\\/]|[.-]\w)")
_known: dict[tuple[str, str], Path] = {}                                     # (chat, id) -> the file


def _on_this_pc(path: Path) -> bool:
    """A local drive. Looking at a network path would sign in to whatever computer a web page made the model name."""
    drive = path.drive
    return len(drive) == 2 and drive[1] == ":" and ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") in (2, 3, 5, 6)


def _named(text: str) -> list[str]:
    """What looks like a file name, in the order of the reply."""
    found = [(m.start(), m[1]) for m in re.finditer(r"`([^`\n]{3,400})`", text)]
    found += [(m.start(), unquote(m[1])) for m in re.finditer(r"\]\(<?([^)\n>]{3,600})>?\)", text)]
    found += [(m.start(), m[1]) for m in re.finditer(r"\*\*([^*\n]{3,200})\*\*", text)]
    for m in re.finditer(r"(?<![\w/])(?:[A-Za-z]:[\\/]|/workspace/|/[a-z]/|~/)[^\n\"<>|*?`]{1,400}", text):      # may hold spaces: try every ending
        found += [(m.start(), m[0][:e.end()]) for e in _END.finditer(m[0])]
    return [name.strip().strip("\"'") for _, name in sorted(found, key=lambda f: f[0])]


def _path(name: str, cwd: str, made: dict[str, str]) -> Path | None:
    name = re.sub(r"^file:/*(?=[A-Za-z]:)", "", name)
    name = re.sub(r"^/([a-z])/", r"\1:/", name)                             # as Git Bash writes it
    if name.startswith("/workspace/"):                                      # inside Kali: the folder it shares with this PC
        from desktop.kalibridge import KALI
        folder = KALI._known()[1]
        if not folder:
            return None
        name = str(folder / "workspace" / name[11:])
    if "://" in name or name.startswith(("\\\\", "//")) or not re.search(r"\.\w{1,8}$", name):
        return None
    path = Path(os.path.expandvars(os.path.expanduser(name)))
    if not path.is_absolute():
        path = Path(cwd) / path
        if not (_on_this_pc(path) and path.is_file()):
            path = Path(made.get(name.lower(), path))
    path = Path(os.path.normpath(path))
    return path if _on_this_pc(path) and path.is_file() else None


def _public(cid: str, path: Path) -> dict:
    ext, info = path.suffix.lower(), path.stat()
    key = hashlib.sha256(str(path).lower().encode()).hexdigest()[:16]
    _known[cid, key] = path
    return {"id": key, "v": int(info.st_mtime), "name": path.name, "path": str(path), "size": info.st_size,
            "kind": MEDIA[ext].split("/")[0] if ext in MEDIA else DRAWN.get(ext, "file")}


def in_reply(chat: dict, turn: list[dict]) -> list[dict]:
    """The files that the last text of a turn names. What show_artifact showed already is left out."""
    if chats.owner(chat["id"]) or chat.get("computer"):
        return []                                                           # an account without access to files, or files of a laptop
    text = next((m["content"] for m in reversed(turn) if m["role"] == "assistant" and (m.get("content") or "").strip()), "")
    names = _named(text)
    if not names:
        return []
    made = {Path(p).name.lower(): p for p in chats.outputs(chat)}
    seen = set()
    for m in turn:
        for c in m.get("tool_calls") or []:
            if c["function"]["name"] == "show_artifact":
                p = _path(str(chats.parse_args(c["function"]["arguments"])[0].get("file_path") or ""), chat["cwd"], made)
                seen.add(str(p).lower())
    out = []
    for name in names:
        try:
            path = _path(name, chat["cwd"], made)
            if path and str(path).lower() not in seen:
                seen.add(str(path).lower())
                out.append(_public(chat["id"], path))
        except (OSError, ValueError):                                       # no such drive, a name Windows doesn't allow…
            continue
        if len(out) == MOST:
            break
    return out


def turns(messages: list[dict]):
    """(its last assistant message, its messages) of every reply."""
    turn: list[dict] = []
    for m in [*messages, {"role": "user"}]:
        if m["role"] in ("user", "compact"):
            last = next((t for t in reversed(turn) if t["role"] == "assistant"), None)
            if last:
                yield last, turn
            turn = []
        else:
            turn.append(m)


def at_the_end(chat: dict, base: int) -> list[dict]:
    """For the reply that just ended. Whatever goes wrong here must not keep the reply from ending."""
    try:
        return next((in_reply(chat, turn) for _, turn in reversed(list(turns(chat["messages"][base:])))), [])
    except Exception:                                                       # noqa: BLE001
        return []


def file(cid: str, key: str) -> Path:
    if (cid, key) not in _known:                                            # RioFlow was started again since
        chat = chats.load_chat(cid)
        for _, turn in turns(chat["messages"]):
            in_reply(chat, turn)
    path = _known[cid, key]
    if not path.is_file():
        raise KeyError(path.name)
    return path


def look(path: Path, start: int = 0) -> dict:
    """What the screen draws of a file that isn't a picture, video or audio: {"kind", "text"} or {"kind", "pages", "of"}."""
    ext = path.suffix.lower()
    kind = DRAWN.get(ext, "code")
    if kind == "pdf":
        return {"kind": kind, **_pages(path, start)}
    if kind == "document":
        return {"kind": "markdown", "text": documents.read(path)[:BIGGEST]}
    if path.stat().st_size > BIGGEST:
        raise ValueError(f"{path.name} is too big to show here (over 2 MB)")
    if b"\0" in path.read_bytes()[:4096] and path.read_bytes()[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        raise ValueError("This kind of file can't be shown here")
    data = path.read_bytes()
    text = data.decode("utf-16", "replace") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else data.decode("utf-8-sig", "replace")
    return {"kind": kind, "text": text, "language": re.sub(r"\W", "", ext)}


PAGES_PS = documents.PDF_PS.split("$engine =")[0] + r"""
$file = Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:RIO_PDF)) ([Windows.Storage.StorageFile])
$pdf = Wait-For ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
for ($i = [int]$env:RIO_FROM; $i -lt [Math]::Min($pdf.PageCount, [int]$env:RIO_FROM + [int]$env:RIO_COUNT); $i++) {
  $page = $pdf.GetPage($i)
  $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  $how = New-Object Windows.Data.Pdf.PdfPageRenderOptions
  $how.DestinationWidth = [uint32]1100
  $null = $do.Invoke($null, @($page.RenderToStreamAsync($stream, $how))).Wait(-1)
  $in = [IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream.GetInputStreamAt(0))
  $mem = New-Object IO.MemoryStream
  $in.CopyTo($mem)
  ConvertTo-Json -Compress @{ of = $pdf.PageCount; png = [Convert]::ToBase64String($mem.ToArray()) }
  $mem.Dispose(); $in.Dispose(); $stream.Dispose(); $page.Dispose()
}
"""


def _pages(path: Path, start: int) -> dict:
    """Pages of a PDF as pictures, drawn by Windows."""
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(PAGES_PS.encode("utf-16-le")).decode()],
                           capture_output=True, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, timeout=60,
                           env={**os.environ, "RIO_PDF": str(path.resolve()), "RIO_FROM": str(max(0, start)), "RIO_COUNT": str(PAGES)})
    except subprocess.TimeoutExpired:
        raise ValueError(f"{path.name} took too long to draw") from None
    pages = [json.loads(line) for line in r.stdout.splitlines() if line.startswith(b"{")]
    if not pages:
        raise ValueError(f"{path.name} couldn't be drawn. It may be damaged or protected with a password")
    return {"pages": ["data:image/png;base64," + p["png"] for p in pages], "of": pages[0]["of"]}
