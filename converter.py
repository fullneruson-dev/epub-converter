# Chrome安全ルール準拠（_chrome_safe.py 参照）
# docx/PDF → KDP対応EPUB 変換エンジン

import re
import uuid
import zipfile
import io
from pathlib import Path
from typing import Optional


# ─── docx → HTML段落リスト ───────────────────────────────────────────
def extract_paragraphs_from_docx(file_bytes: bytes) -> tuple[str, list[dict]]:
    """
    docxからタイトルと段落リストを抽出する。
    戻り値: (title, [{"type": "h1"|"h2"|"h3"|"body", "text": str}])
    """
    from docx import Document

    doc = Document(io.BytesIO(file_bytes))
    title = ""
    paragraphs = []

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue

        style_name = para.style.name.lower()

        if "heading 1" in style_name or "見出し 1" in style_name:
            if not title:
                title = text
            paragraphs.append({"type": "h1", "text": text})
        elif "heading 2" in style_name or "見出し 2" in style_name:
            paragraphs.append({"type": "h2", "text": text})
        elif "heading 3" in style_name or "見出し 3" in style_name:
            paragraphs.append({"type": "h3", "text": text})
        else:
            paragraphs.append({"type": "body", "text": text})

    # タイトルが見つからなかった場合、最初のbody段落をタイトルに
    if not title and paragraphs:
        title = paragraphs[0]["text"][:40]

    return title, paragraphs


# ─── PDF → HTML段落リスト ────────────────────────────────────────────
def extract_paragraphs_from_pdf(file_bytes: bytes) -> tuple[str, list[dict]]:
    """
    PDFからタイトルと段落リストを抽出する。
    フォントサイズでh1/h2/bodyを判別。
    """
    import pdfplumber

    title = ""
    paragraphs = []

    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        all_words_by_size: dict[float, list[str]] = {}

        for page in pdf.pages:
            words = page.extract_words(extra_attrs=["size"])
            for word in words:
                size = round(float(word.get("size", 10)), 1)
                all_words_by_size.setdefault(size, []).append(word["text"])

        if not all_words_by_size:
            return "（タイトル不明）", []

        # サイズ分布から見出しサイズを推定
        sizes = sorted(all_words_by_size.keys(), reverse=True)
        largest = sizes[0] if sizes else 10
        second = sizes[1] if len(sizes) > 1 else largest - 2

        # ページ単位でテキストブロックを構築
        for page in pdf.pages:
            lines: list[tuple[float, float, str]] = []  # (top, size, text)

            words = page.extract_words(extra_attrs=["size", "top"])
            if not words:
                continue

            # 同じtop座標の単語を1行にまとめる
            line_map: dict[int, list] = {}
            for w in words:
                top_key = int(float(w.get("top", 0)) / 3) * 3  # 3px単位でグループ化
                size = round(float(w.get("size", 10)), 1)
                line_map.setdefault(top_key, []).append((size, w["text"]))

            for top_key in sorted(line_map.keys()):
                parts = line_map[top_key]
                avg_size = sum(s for s, _ in parts) / len(parts)
                text = " ".join(t for _, t in parts).strip()
                if not text:
                    continue

                if avg_size >= largest - 1:
                    ptype = "h1"
                    if not title:
                        title = text[:60]
                elif avg_size >= second - 1:
                    ptype = "h2"
                else:
                    ptype = "body"

                paragraphs.append({"type": ptype, "text": text})

    if not title and paragraphs:
        title = paragraphs[0]["text"][:40]

    return title, paragraphs


# ─── 段落リスト → EPUB ───────────────────────────────────────────────
def build_epub(
    title: str,
    author: str,
    paragraphs: list[dict],
    cover_bytes: Optional[bytes] = None,
    cover_filename: str = "cover.jpg",
) -> bytes:
    """
    段落リストからKDP対応EPUBを生成してbytesで返す。
    ebooklibを使わずにzipで直接組み立てる（依存を最小化）。
    """
    book_id = str(uuid.uuid4())

    # ─── HTML本文を構築 ─────────────────────────────────
    body_html_parts = []
    for p in paragraphs:
        t = _escape_html(p["text"])
        if p["type"] == "h1":
            body_html_parts.append(f"<h1>{t}</h1>")
        elif p["type"] == "h2":
            body_html_parts.append(f"<h2>{t}</h2>")
        elif p["type"] == "h3":
            body_html_parts.append(f"<h3>{t}</h3>")
        else:
            body_html_parts.append(f"<p>{t}</p>")

    body_html = "\n".join(body_html_parts)

    content_xhtml = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="ja">
<head>
  <meta charset="utf-8"/>
  <title>{_escape_html(title)}</title>
  <link rel="stylesheet" type="text/css" href="../css/style.css"/>
</head>
<body>
{body_html}
</body>
</html>"""

    # ─── CSS ──────────────────────────────────────────────
    css = """body {
  font-family: "Hiragino Mincho ProN", "Yu Mincho", serif;
  font-size: 1em;
  line-height: 1.8;
  margin: 1em;
}
h1 { font-size: 1.6em; margin: 1.2em 0 0.6em; }
h2 { font-size: 1.3em; margin: 1em 0 0.5em; border-bottom: 1px solid #ccc; }
h3 { font-size: 1.1em; margin: 0.8em 0 0.4em; }
p  { margin: 0.4em 0; text-indent: 1em; }
"""

    # ─── 目次 (NCX) ───────────────────────────────────────
    toc_items = []
    nav_points = []
    play_order = 1
    for i, p in enumerate(paragraphs):
        if p["type"] == "h1":
            nav_points.append(
                f'<navPoint id="np{i}" playOrder="{play_order}">'
                f'<navLabel><text>{_escape_html(p["text"][:40])}</text></navLabel>'
                f'<content src="xhtml/content.xhtml"/>'
                f"</navPoint>"
            )
            play_order += 1

    ncx = f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<head>
  <meta name="dtb:uid" content="{book_id}"/>
  <meta name="dtb:depth" content="1"/>
  <meta name="dtb:totalPageCount" content="0"/>
  <meta name="dtb:maxPageNumber" content="0"/>
</head>
<docTitle><text>{_escape_html(title)}</text></docTitle>
<navMap>
  <navPoint id="np0" playOrder="1">
    <navLabel><text>はじめに</text></navLabel>
    <content src="xhtml/content.xhtml"/>
  </navPoint>
  {"".join(nav_points)}
</navMap>
</ncx>"""

    # ─── OPF (manifest + spine) ───────────────────────────
    cover_item = ""
    cover_meta = ""
    if cover_bytes:
        ext = Path(cover_filename).suffix.lower()
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        cover_item = f'<item id="cover-img" href="images/{cover_filename}" media-type="{mime}"/>'
        cover_meta = '<meta name="cover" content="cover-img"/>'

    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="2.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
  <dc:title>{_escape_html(title)}</dc:title>
  <dc:creator opf:role="aut">{_escape_html(author)}</dc:creator>
  <dc:language>ja</dc:language>
  <dc:identifier id="bookid">{book_id}</dc:identifier>
  {cover_meta}
</metadata>
<manifest>
  <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
  <item id="css" href="css/style.css" media-type="text/css"/>
  <item id="content" href="xhtml/content.xhtml" media-type="application/xhtml+xml"/>
  {cover_item}
</manifest>
<spine toc="ncx">
  <itemref idref="content"/>
</spine>
</package>"""

    # ─── container.xml ────────────────────────────────────
    container_xml = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""

    # ─── ZIP組み立て ─────────────────────────────────────
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # mimetype は圧縮なし・先頭に置く
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip",
                    compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/toc.ncx", ncx)
        zf.writestr("OEBPS/css/style.css", css)
        zf.writestr("OEBPS/xhtml/content.xhtml", content_xhtml)
        if cover_bytes:
            zf.writestr(f"OEBPS/images/{cover_filename}", cover_bytes)

    return buf.getvalue()


# ─── ユーティリティ ───────────────────────────────────────────────────
def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
    )
