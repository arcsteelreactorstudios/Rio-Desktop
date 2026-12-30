"use strict";
/* RioFlow's replies as HTML: escaped first, then formatted. */

// ------------------------------------------------------------------ markdown (escape first, then format)
function md(src) {
  const blocks = [];
  src = String(src || "").replace(/```([\w+-]*)[^\n]*\n([\s\S]*?)(```|$)/g, (_, lang, code) => {
    blocks.push(`<pre><button class="copy">Copy</button><code data-lang="${esc(lang)}">${esc(code.replace(/\n$/, ""))}</code></pre>`);
    return `\n\u0000${blocks.length - 1}\u0000\n`;             // on a line of its own, wherever the code started
  });
  const inline = s => esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/\[([^\]]+)\]\((?:file:\/*)?([A-Za-z]:[\\/][^)]+|\/workspace\/[^)]+)\)/g, '<code title="$2">$1</code>')      // a file: shown under the reply
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
  const out = []; const lines = src.split("\n"); let i = 0;
  while (i < lines.length) {
    const ln = lines[i];
    const blk = ln.match(/^\u0000(\d+)\u0000$/);
    if (blk) { out.push(blocks[+blk[1]]); i++; continue; }
    if (/^\s*$/.test(ln)) { i++; continue; }
    const h = ln.match(/^(#{1,4})\s+(.*)/);
    if (h) { out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); i++; continue; }
    if (/^(-{3,}|\*{3,})\s*$/.test(ln)) { out.push("<hr>"); i++; continue; }
    if (/^\s*>/.test(ln)) {
      const q = []; while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push(`<blockquote>${md(q.join("\n"))}</blockquote>`); continue;
    }
    if (/^\s*\|.*\|\s*$/.test(ln) && /^\s*\|?[\s:-]+\|/.test(lines[i + 1] || "")) {
      const row = r => r.trim().replace(/^\||\|$/g, "").split("|").map(c => c.trim());
      const head = row(ln); i += 2; const body = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) body.push(row(lines[i++]));
      out.push(`<table><tr>${head.map(c => `<th>${inline(c)}</th>`).join("")}</tr>${body.map(r => `<tr>${r.map(c => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</table>`);
      continue;
    }
    const li = ln.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/);
    if (li) {
      const ordered = /\d/.test(li[2]); const items = [];
      while (i < lines.length) {
        const m = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/);
        if (m) { items.push(inline(m[3])); i++; }
        else if (/^\s{2,}\S/.test(lines[i]) && items.length) { items[items.length - 1] += " " + inline(lines[i].trim()); i++; }
        else break;
      }
      out.push(`<${ordered ? "ol" : "ul"}>${items.map(t => `<li>${t}</li>`).join("")}</${ordered ? "ol" : "ul"}>`);
      continue;
    }
    const para = [];
    while (i < lines.length && !/^\s*$/.test(lines[i]) && !/^(#{1,4}\s|\u0000|\s*>|\s*([-*+]|\d+[.)])\s)/.test(lines[i])) para.push(lines[i++]);
    if (!para.length) para.push(lines[i++]);
    out.push(`<p>${para.map(inline).join("<br>")}</p>`);
  }
  return out.join("");
}
document.addEventListener("click", e => {
  const b = e.target.closest(".md pre .copy");
  if (b) { copyText(b.nextElementSibling.textContent); b.textContent = "Copied"; setTimeout(() => (b.textContent = "Copy"), 1200); }
});

/** Text that is still being written, drawn into `box`. Finished paragraphs are drawn once: only the last one changes. */
class LiveText {
  constructor(box) { this.box = box; this.text = ""; this.from = 0; this.tail = []; }
  draw() {
    const rest = this.text.slice(this.from), cut = LiveText.lastBreak(rest);
    for (const n of this.tail) n.remove();
    if (cut) { this.box.insertAdjacentHTML("beforeend", md(rest.slice(0, cut))); this.from += cut; }
    const done = this.box.childNodes.length;
    this.box.insertAdjacentHTML("beforeend", md(rest.slice(cut)));
    this.tail = [...this.box.childNodes].slice(done);
  }
  /** Where the last blank line outside a code block ends, or 0. Nothing before it can change any more. */
  static lastBreak(text) {
    let at = 0, pos = 0, code = false;
    for (const line of text.split("\n").slice(0, -1)) {
      pos += line.length + 1;
      if (line.includes("```")) code = (line.split("```").length % 2 === 0) !== code;
      else if (!code && !line.trim()) at = pos;
    }
    return at;
  }
}
