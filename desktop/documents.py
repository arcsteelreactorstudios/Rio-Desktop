"""The text of documents, for the Read tool and the knowledge stacks. Word, Excel and PowerPoint files are zip files with XML
inside. The pages of a PDF are drawn and read by Windows itself, so scanned ones work too."""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import subprocess
import threading
import zipfile
from pathlib import Path
from posixpath import join, normpath
from xml.etree import ElementTree as ET

BIGGEST = 80_000_000                           # bytes of one part when unpacked: a small file can hold a huge one
MOST_ROWS = 20_000                             # of one Excel sheet
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CELL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _part(z: zipfile.ZipFile, name: str):
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > BIGGEST:
        raise ValueError("this document is too big to read")
    return ET.fromstring(z.read(info))


# ===================================================================== Word
def _words(p) -> str:
    out = []
    for e in p.iter():
        if e.tag == WORD + "t":
            out.append(e.text or "")
        elif e.tag == WORD + "tab":
            out.append("\t")
        elif e.tag in (WORD + "br", WORD + "cr"):
            out.append("\n")
    return "".join(out)


def _word(z) -> str:
    root = _part(z, "word/document.xml")
    body = root.find(WORD + "body") if root is not None else None
    if body is None:
        raise ValueError("this is not a Word document")
    in_tables = {id(p) for t in body.iter(WORD + "tbl") for p in t.iter(WORD + "p")}
    out = []
    for e in body.iter():
        if e.tag == WORD + "tbl":
            for row in e.findall(WORD + "tr"):
                out.append(" | ".join(" ".join(_words(p) for p in cell.iter(WORD + "p")).strip() for cell in row.findall(WORD + "tc")))
            out.append("")
        elif e.tag == WORD + "p" and id(e) not in in_tables:
            style = e.find(f"{WORD}pPr/{WORD}pStyle")
            level = re.fullmatch(r"(?i)heading\s*([1-6])", style.get(WORD + "val", "") if style is not None else "")
            out.append(("#" * int(level[1]) + " " if level else "") + _words(e))
    return "\n".join(out)


# ===================================================================== Excel
def _date_styles(z) -> set[int]:
    """The cell styles that show a number as a date or time."""
    root = _part(z, "xl/styles.xml")
    if root is None:
        return set()
    own = {int(f.get("numFmtId")): f.get("formatCode", "") for f in root.iter(CELL + "numFmt")}
    dates = {*range(14, 23), *range(45, 48)} | {
        i for i, code in own.items() if re.search(r"[ymdhs]", re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code), re.IGNORECASE)}
    cells = root.find(CELL + "cellXfs")
    return {n for n, xf in enumerate(cells if cells is not None else ()) if int(xf.get("numFmtId") or 0) in dates}


def _date(number: float, since: dt.datetime) -> str:
    try:
        d = since + dt.timedelta(seconds=round(number * 86400))
    except OverflowError:
        return f"{number:g}"
    return f"{d:%H:%M:%S}" if 0 <= number < 1 else f"{d:%Y-%m-%d}" if number == int(number) else f"{d:%Y-%m-%d %H:%M}"


def _column(ref: str) -> int:
    n = 0
    for letter in re.match(r"[A-Z]*", ref)[0]:
        n = n * 26 + ord(letter) - 64
    return n


def _excel(z) -> str:
    book = _part(z, "xl/workbook.xml")
    links = _part(z, "xl/_rels/workbook.xml.rels")
    if book is None or links is None:
        raise ValueError("this is not an Excel workbook")
    where = {r.get("Id"): normpath(r.get("Target").lstrip("/") if r.get("Target", "").startswith("/") else join("xl", r.get("Target", "")))
             for r in links}
    shared = _part(z, "xl/sharedStrings.xml")
    texts = [_shown(si) for si in shared.findall(CELL + "si")] if shared is not None else []
    dates = _date_styles(z)
    settings = book.find(CELL + "workbookPr")
    since = dt.datetime(1904, 1, 1) if settings is not None and settings.get("date1904") in ("1", "true") else dt.datetime(1899, 12, 30)
    out = []
    for sheet in book.iter(CELL + "sheet"):
        root = _part(z, where.get(sheet.get(REL), ""))
        if root is None:
            continue
        out.append(f"## Sheet: {sheet.get('name')}")
        rows = 0
        for row in root.iter(CELL + "row"):
            cells: dict[int, str] = {}
            for at, c in enumerate(row.findall(CELL + "c"), 1):
                value = _value(c, texts, dates, since)
                if value:
                    cells[_column(c.get("r") or "") or at] = value
            if not cells:
                continue
            rows += 1
            if rows > MOST_ROWS:
                out.append(f"...(more than {MOST_ROWS} rows: use run_python for the rest)")
                break
            last = min(max(cells), 200)
            out.append(f"{row.get('r') or rows}: " + " | ".join(cells.get(i, "") for i in range(1, last + 1)))
        out.append("")
    return "\n".join(out)


def _shown(si) -> str:
    """The text of a string, without the reading help Japanese files carry."""
    return "".join(t.text or "" for part in [si, *si.findall(CELL + "r")] for t in part.findall(CELL + "t"))


def _value(c, texts: list[str], dates: set[int], since: dt.datetime) -> str:
    kind, v = c.get("t", "n"), c.find(CELL + "v")
    if kind == "inlineStr":
        part = c.find(CELL + "is")
        return _shown(part) if part is not None else ""
    if v is None or v.text is None:
        f = c.find(CELL + "f")
        return f"={f.text}" if f is not None and f.text else ""
    if kind == "s":
        i = int(v.text)
        return " ".join(texts[i].split()) if i < len(texts) else ""
    if kind == "b":
        return "TRUE" if v.text == "1" else "FALSE"
    if kind == "n" and int(c.get("s") or 0) in dates:
        return _date(float(v.text), since)
    return v.text


# ===================================================================== PowerPoint
def _slides(z) -> str:
    names = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
    if not names:
        raise ValueError("this is not a PowerPoint file")
    out = []
    for i, name in enumerate(names, 1):
        out.append(f"## Slide {i}")
        for p in _part(z, name).iter(DRAW + "p"):
            line = "".join(t.text or "" for t in p.iter(DRAW + "t"))
            if line.strip():
                out.append(line)
        out.append("")
    return "\n".join(out)


KINDS = {".docx": _word, ".docm": _word, ".xlsx": _excel, ".xlsm": _excel, ".pptx": _slides}


def read(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            return KINDS[path.suffix.lower()](z).strip()
    except (zipfile.BadZipFile, ET.ParseError):
        raise ValueError(f"{path.name} is damaged, protected with a password, or not really a {path.suffix} file") from None


# ===================================================================== PDF
PDF_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$all = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$as = $all | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$do = $all | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Wait-For($op, $type) { $t = $as.MakeGenericMethod($type).Invoke($null, @($op)); $null = $t.Wait(-1); $t.Result }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { throw 'Windows has no text recognition for your languages' }
$file = Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:RIO_PDF)) ([Windows.Storage.StorageFile])
$pdf = Wait-For ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
$most = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
for ($i = 0; $i -lt $pdf.PageCount; $i++) {
  $page = $pdf.GetPage($i)
  $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  $how = New-Object Windows.Data.Pdf.PdfPageRenderOptions
  $zoom = [Math]::Min(2.6, ($most - 10) / [Math]::Max($page.Size.Width, $page.Size.Height))
  $how.DestinationWidth = [uint32]($page.Size.Width * $zoom)
  $null = $do.Invoke($null, @($page.RenderToStreamAsync($stream, $how))).Wait(-1)
  $decoder = Wait-For ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap = Wait-For ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $result = Wait-For ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  ConvertTo-Json -Compress @{ page = $i + 1; of = $pdf.PageCount; text = (@($result.Lines | ForEach-Object { $_.Text }) -join "`n") }
  $bitmap.Dispose(); $stream.Dispose(); $page.Dispose()
}
"""


def pdf(path: Path, cancel: threading.Event | None = None, progress=lambda done, total: None) -> str:
    p = subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(PDF_PS.encode("utf-16-le")).decode()],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                         env={**os.environ, "RIO_PDF": str(path.resolve())})
    out = []
    try:
        for line in p.stdout:
            if not line.startswith(b"{"):
                continue
            page = json.loads(line.decode("utf-8", "replace"))
            out.append(f"## Page {page['page']}\n{page['text']}")
            progress(page["page"], page["of"])
            if cancel and cancel.is_set():
                return ""
        if p.wait(20):
            raise ValueError(f"{path.name} couldn't be opened. It may be damaged or protected with a password")
    finally:
        p.kill()
        p.stdout.close()
    return "\n\n".join(out)


def text_of(path: Path, cancel: threading.Event | None = None, progress=lambda done, total: None) -> str:
    """The text of any file that has some."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        return pdf(path, cancel, progress)
    if kind in KINDS:
        return read(path)
    if kind in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
        from desktop import research
        return "\n".join(x["text"] for x in research.picture_lines(path))
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", "replace")
    elif b"\0" in data[:4096]:
        raise ValueError(f"{path.name} has no text that RioFlow can read")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")
    if kind in (".html", ".htm", ".xhtml"):
        from desktop import site_reader
        return site_reader.content(text)["text"]
    return text
