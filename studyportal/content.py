"""Turns the question 'Table' text format into display blocks, and student table inputs into readable answers.

Table text format (one block per table, blocks separated by a line '---'):
  #Header 1 | Header 2       first line starting with # is the header row (optional)
  Row label | _              '_' is a box the student fills in
  img:picture.png | _        'img:name' shows a picture in that cell
  note: Some text            a text box shown above the question
  words: alpha, beta         a word bank
"""
import html, re

def md(text):
    """Very small markdown: **bold**, line breaks. Escapes everything else."""
    t = html.escape(text or "")
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(_{4,})", r'<span class="blank">\1</span>', t)
    return t.replace("\n", "<br>")

def parse_blocks(table_text):
    blocks = []
    if not table_text: return blocks
    for chunk in re.split(r"\n-{3,}\n", table_text.strip()):
        lines = [l for l in chunk.split("\n") if l.strip()]
        notes = [l[5:].strip() for l in lines if l.lower().startswith("note:")]
        words = [l for l in lines if l.lower().startswith("words:")]
        rest = [l for l in lines if not l.lower().startswith(("note:", "words:"))]
        if notes: blocks.append({"type": "note", "lines": notes})
        for w in words: blocks.append({"type": "words", "words": [x.strip() for x in w[6:].split(",") if x.strip()]})
        if rest:
            header = None
            if rest[0].startswith("#"): header = [c.strip() for c in rest[0][1:].split("|")]; rest = rest[1:]
            rows = [[c.strip() for c in r.split("|")] for r in rest]
            blocks.append({"type": "table", "header": header, "rows": rows, "pics": any(x.startswith("img:") for r in rows for x in r)})
    return blocks

def is_blank(c): return c == "_"

def answer_tables(blocks):
    """Index of tables that contain boxes for the student."""
    return [i for i, b in enumerate(blocks) if b["type"] == "table" and any(is_blank(c) for r in b["rows"] for c in r)]

def is_single_box(b):
    return b["type"] == "table" and not b["header"] and len(b["rows"]) == 1 and len(b["rows"][0]) == 1 and is_blank(b["rows"][0][0])

def clean(c): return re.sub(r"\*\*", "", c or "").strip()

def compose_table_answer(blocks, values, qid):
    """values: dict of input name -> text. Returns readable text: 'Row / Column: value' per box."""
    out = []
    for ti, b in enumerate(blocks):
        if b["type"] != "table": continue
        pics = {}; k = 0
        for ri, row in enumerate(b["rows"]):
            for ci, c in enumerate(row):
                if c.startswith("img:"): k += 1; pics[(ri, ci)] = k
        for ri, row in enumerate(b["rows"]):
            label = next((clean(c) for c in row if c and not is_blank(c) and not c.startswith("img:")), "") or f"Row {ri + 1}"
            for ci, c in enumerate(row):
                if not is_blank(c): continue
                v = (values.get(f"t{qid}_{ti}_{ri}_{ci}") or "").strip()
                if not v: continue
                if is_single_box(b): out.append(v); continue
                left_pic = next((pics[(ri, j)] for j in range(ci - 1, -1, -1) if (ri, j) in pics), None)
                col = clean(b["header"][ci]) if b["header"] and ci < len(b["header"]) else ""
                where = " / ".join(x for x in [f"Picture {left_pic}" if left_pic else label, col] if x)
                out.append(f"{where}: {v}")
    return "\n".join(out)

def image_size(data):
    """(width, height) for PNG, GIF and JPEG, without extra libraries."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n": return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        if data[:6] in (b"GIF87a", b"GIF89a"): return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
        if data[:2] == b"\xff\xd8":
            i = 2
            while i < len(data):
                if data[i] != 0xFF: i += 1; continue
                marker = data[i + 1]; length = int.from_bytes(data[i + 2:i + 4], "big")
                if marker in (0xC0, 0xC1, 0xC2): return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
                i += 2 + length
    except Exception: pass
    return None
