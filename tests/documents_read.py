"""Reading Word, Excel, PowerPoint and picture files, finding memories and chats, and RioFlow's own skills."""
import os
import sys
import zipfile
from pathlib import Path

H = Path(sys.argv[1])
os.environ["RIO_HOME"] = str(H)
os.environ["USERPROFILE"] = os.environ["APPDATA"] = str(H / "nohome")
sys.path.insert(0, ".")

import json

from PIL import Image

from desktop import chats, config, documents, memory, providers, skills, tools

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra, flush=True)


W = H / "work"
W.mkdir()
config.update(introduction="done")
sees = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Eyes", ["m"])["id"]
chat = chats.new_chat(str(W), sees, "m", None, "code")
ctx = tools.ToolContext(chat["id"], str(W), lambda e: None)
read = lambda name: tools.run(ctx, "Read", {"file_path": name})[0]



def files(name, parts):
    with zipfile.ZipFile(W / name, "w") as z:
        for path, text in parts.items():
            z.writestr(path, text)


w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
para = lambda t, s="": f'<w:p>{f"<w:pPr><w:pStyle w:val=%s/></w:pPr>" % chr(34).join(["", s, ""]) if s else ""}<w:r><w:t>{t}</w:t></w:r></w:p>'
files("a.docx", {"word/document.xml": f'<w:document {w}><w:body>{para("Goat plan", "Heading1")}{para("Feed &amp; water")}<w:tbl><w:tr><w:tc>{para("Name")}'
                 f'</w:tc><w:tc>{para("Age")}</w:tc></w:tr><w:tr><w:tc>{para("Zed")}</w:tc><w:tc>{para("4")}</w:tc></w:tr></w:tbl>{para("End")}</w:body></w:document>'})
t = read("a.docx")
ok("Word: headings, text and tables", all(x in t for x in ("# Goat plan", "Feed & water", "Name | Age", "Zed | 4", "End")) and t.count("Zed") == 1, t)

m = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
r = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
files("b.xlsx", {
    "xl/workbook.xml": f'<workbook {m} {r}><sheets><sheet name="Goats" sheetId="1" r:id="rId7"/><sheet name="Second" sheetId="2" r:id="rId8"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels": '<Relationships xmlns="x"><Relationship Id="rId7" Target="worksheets/sheet9.xml"/><Relationship Id="rId8" Target="/xl/worksheets/s2.xml"/></Relationships>',
    "xl/sharedStrings.xml": f'<sst {m}><si><t>Name</t></si><si><r><t>Big </t></r><r><t>Zed</t></r></si></sst>',
    "xl/styles.xml": f'<styleSheet {m}><numFmts><numFmt numFmtId="170" formatCode="dd/mm/yyyy"/></numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="170"/></cellXfs></styleSheet>',
    "xl/worksheets/sheet9.xml": f'<worksheet {m}><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>Born</t></is></c></row>'
                                '<row r="3"><c r="A3" t="s"><v>1</v></c><c r="B3"><v>4.5</v></c><c r="C3" s="1"><v>46382</v></c><c r="D3" t="b"><v>1</v></c></row></sheetData></worksheet>',
    "xl/worksheets/s2.xml": f'<worksheet {m}><sheetData><row r="1"><c r="A1"><v>7</v></c></row></sheetData></worksheet>'})
t = read("b.xlsx")
ok("Excel: sheets, gaps, dates", all(x in t for x in ("## Sheet: Goats", "1: Name |  | Born", "3: Big Zed | 4.5 | 2026-12-26 | TRUE", "## Sheet: Second", "1: 7")), t)

a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
files("c.pptx", {f"ppt/slides/slide{n}.xml": f"<x {a}><a:p><a:r><a:t>Slide text {n}</a:t></a:r></a:p></x>" for n in (10, 2, 1)})
t = read("c.pptx")
ok("PowerPoint: slides in order", 0 < t.index("text 1") < t.index("text 2") < t.index("text 10"), t)
(W / "bad.docx").write_bytes(b"nope")
ok("a damaged file is explained", "damaged" in read("bad.docx"), read("bad.docx"))
(W / "d.pdf").write_bytes(b"%PDF-1.4 text only")
ok("a damaged PDF is explained", "damaged" in read("d.pdf"), read("d.pdf"))
page = b"BT /F1 40 Tf 60 600 Td (Goats eat hay) Tj ET"
parts, pdf, at = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                  b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
                  b"<</Length %d>>stream\n" % len(page) + page + b"\nendstream", b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"], b"%PDF-1.4\n", []
for i, part in enumerate(parts, 1):
    at.append(len(pdf))
    pdf += b"%d 0 obj" % i + part + b"endobj\n"
(W / "e.pdf").write_bytes(pdf + b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % x for x in at) + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(pdf))
ok("a PDF is read", "Goats eat hay" in read("e.pdf"), read("e.pdf"))
ok("Write doesn't make a broken Word file", "would not open" in tools.run(ctx, "Write", {"file_path": "new.docx", "content": "x"})[0] and not (W / "new.docx").exists())
documents.BIGGEST = 50
ok("a file that unpacks to too much is refused", "too big" in read("a.docx"))

# pictures
Image.new("RGB", (3000, 2000), "red").save(W / "p.png")
t = json.loads(read("p.png"))
ok("a picture is kept for the model", t["size"] == "3000 x 2000" and t["picture"], t)
msgs = [{"role": "user", "content": "look"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": i, "type": "function", "function": {"name": "Read", "arguments": "{}"}} for i in "12"]},
        {"role": "tool", "tool_call_id": "1", "name": "Read", "content": "one", "images": [t["picture"]]},
        {"role": "tool", "tool_call_id": "2", "name": "Read", "content": "two"}, {"role": "assistant", "content": "red"}]
out = providers._openai_messages("s", msgs, pictures=True)
ok("OpenAI form: pictures follow the last result", [m["role"] for m in out] == ["system", "user", "assistant", "tool", "tool", "user", "assistant"]
   and out[5]["content"][1]["type"] == "image_url", [m["role"] for m in out])
ok("without eyes: only text", all(isinstance(m["content"], str) for m in providers._openai_messages("s", msgs)))
rio = tools.ToolContext(chats.new_chat(str(W), "downloads", "Small-4B", None, "code")["id"], str(W), lambda e: None)
ok("RioFlow's own model says it can't see", "can't see" in tools.run(rio, "Read", {"file_path": "p.png"})[0])

# memory and chats
for f in ("The user keeps three goats", "The user likes tea", "The user is training for a marathon", "The user lives in Leeds"):
    memory.add(f)
ok("the rarer word decides", memory.search("what does the user do with a goat")[0] == "The user keeps three goats", memory.search("what does the user do with a goat"))
ok("other forms of a word", memory.search("train")[0].endswith("marathon"), memory.search("train"))
old = chats.new_chat(str(W), "downloads", "Small-4B", None, "chat")
old["title"] = "Fence"
old["messages"] = [{"role": "user", "content": "The goats need a fence made of larch wood"}]
chats.save_chat(old)
found = json.loads(tools.run(ctx, "recall_memory", {"query": "larch fence"})[0])
ok("an older chat is found by its words", [c["title"] for c in found["chats"]] == ["Fence"], found)

# RioFlow's own skills
tools.run(ctx, "save_skill", {"name": "Weekly Report!", "description": "For the weekly\nreport", "instructions": "1. Open the file"})
ok("skill saved and listed", skills.own()["weekly-report"]["about"] == "For the weekly report" and "weekly-report" in skills.every())
ok("skill can be read", "1. Open the file" in tools.run(ctx, "Skill", {"name": "weekly-report"})[0])
names = {x["function"]["name"]: x["function"]["description"] for x in tools.schemas_for("x", False, "code")}
ok("skill is offered to the model", "weekly-report" in names["Skill"])
try:
    skills.delete("../work")
    ok("only own skills can be deleted", False)
except KeyError:
    ok("only own skills can be deleted", W.exists())
skills.delete("weekly-report")
ok("skill deleted", not skills.own())
print("FAILED" if bad else "ALL PASS", flush=True)
os._exit(bool(bad))
