# Chrome安全ルール準拠（_chrome_safe.py 参照）
# EPUB変換アプリ - FastAPIバックエンド

from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
import io
from converter import (
    extract_paragraphs_from_docx,
    extract_paragraphs_from_pdf,
    build_epub,
)

app = FastAPI(title="EPUB変換ツール - cortis出版")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://cortispublisher.com", "http://localhost"],
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


# ─── UI ───────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def index():
    return HTML_PAGE


# ─── 変換API ──────────────────────────────────────────────────────────
@app.post("/convert")
async def convert(
    manuscript: UploadFile = File(..., description="原稿ファイル（docx / pdf）"),
    cover: UploadFile = File(None, description="表紙画像（jpg / png）任意"),
    author: str = Form("著者名"),
):
    filename = manuscript.filename or ""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext not in ("docx", "pdf"):
        raise HTTPException(400, "docx または pdf ファイルを選択してください")

    file_bytes = await manuscript.read()

    # ─── テキスト抽出 ─────────────────────────────────────
    try:
        if ext == "docx":
            title, paragraphs = extract_paragraphs_from_docx(file_bytes)
        else:
            title, paragraphs = extract_paragraphs_from_pdf(file_bytes)
    except Exception as e:
        raise HTTPException(500, f"ファイル読み込みエラー: {e}")

    if not paragraphs:
        raise HTTPException(422, "テキストが抽出できませんでした。ファイルを確認してください。")

    # ─── 表紙画像 ─────────────────────────────────────────
    cover_bytes = None
    cover_filename = "cover.jpg"
    if cover and cover.filename:
        cover_bytes = await cover.read()
        cover_filename = cover.filename

    # ─── EPUB生成 ─────────────────────────────────────────
    try:
        epub_bytes = build_epub(
            title=title,
            author=author,
            paragraphs=paragraphs,
            cover_bytes=cover_bytes,
            cover_filename=cover_filename,
        )
    except Exception as e:
        raise HTTPException(500, f"EPUB生成エラー: {e}")

    safe_title = "".join(c for c in title[:30] if c.isalnum() or c in "ー・_")
    dl_filename = f"{safe_title or 'book'}.epub"

    return StreamingResponse(
        io.BytesIO(epub_bytes),
        media_type="application/epub+zip",
        headers={"Content-Disposition": f'attachment; filename="{dl_filename}"'},
    )


# ─── WordPress埋め込み用（サーバーレスJS版） ───────────────────────────
@app.get("/widget", response_class=HTMLResponse)
async def widget():
    from pathlib import Path
    wp = Path(__file__).parent / "wp_embed_v2.html"
    if wp.exists():
        return HTMLResponse(wp.read_text(encoding="utf-8"))
    return WIDGET_HTML


# ─── HTML ─────────────────────────────────────────────────────────────
HTML_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EPUB無料変換ツール | cortis出版</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: "Hiragino Sans", "Yu Gothic", sans-serif; background: #f7f7f7; color: #333; }
  .container { max-width: 640px; margin: 40px auto; padding: 0 16px; }
  h1 { font-size: 1.5rem; color: #1a1a2e; margin-bottom: 8px; }
  .sub { color: #666; font-size: 0.9rem; margin-bottom: 32px; }
  .card { background: #fff; border-radius: 12px; padding: 32px; box-shadow: 0 2px 16px rgba(0,0,0,.08); }
  label { display: block; font-weight: 600; margin: 16px 0 6px; font-size: 0.9rem; }
  .badge { font-size: 0.7rem; background: #e8f5e9; color: #2e7d32; border-radius: 4px; padding: 2px 6px; margin-left: 6px; }
  .badge.opt { background: #fff3e0; color: #e65100; }
  input[type="text"], input[type="file"] {
    width: 100%; padding: 10px 12px; border: 1.5px solid #ddd; border-radius: 8px;
    font-size: 0.95rem; transition: border .2s;
  }
  input:focus { outline: none; border-color: #5c6bc0; }
  .drop-area {
    border: 2px dashed #bbb; border-radius: 10px; padding: 28px 16px; text-align: center;
    cursor: pointer; transition: all .2s; background: #fafafa;
  }
  .drop-area.hover { border-color: #5c6bc0; background: #eef0fb; }
  .drop-area p { color: #888; font-size: 0.9rem; margin-top: 8px; }
  .drop-area strong { color: #5c6bc0; }
  button {
    width: 100%; margin-top: 24px; padding: 14px; background: #5c6bc0; color: #fff;
    border: none; border-radius: 10px; font-size: 1rem; font-weight: 700; cursor: pointer;
    transition: background .2s;
  }
  button:hover { background: #3949ab; }
  button:disabled { background: #aaa; cursor: not-allowed; }
  .progress { display: none; text-align: center; margin-top: 20px; color: #5c6bc0; }
  .progress.show { display: block; }
  .spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid #ddd;
    border-top-color: #5c6bc0; border-radius: 50%; animation: spin .8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .result { display: none; margin-top: 20px; padding: 16px; background: #e8f5e9; border-radius: 8px; text-align: center; }
  .result.show { display: block; }
  .result a { color: #2e7d32; font-weight: 700; text-decoration: none; }
  .error { display: none; margin-top: 16px; padding: 12px; background: #ffebee; border-radius: 8px; color: #c62828; font-size: 0.9rem; }
  .error.show { display: block; }
  .cta { margin-top: 32px; padding: 20px; background: #1a1a2e; border-radius: 10px; text-align: center; color: #fff; }
  .cta p { font-size: 0.85rem; opacity: .8; }
  .cta a { color: #90caf9; font-weight: 700; text-decoration: none; }
</style>
</head>
<body>
<div class="container">
  <h1>📘 EPUB無料変換ツール</h1>
  <p class="sub">docx / PDF を KDP対応EPUBに自動変換 — 無料・登録不要</p>

  <div class="card">
    <form id="form" enctype="multipart/form-data">

      <label>原稿ファイル <span class="badge">無料</span></label>
      <div class="drop-area" id="drop" onclick="document.getElementById('manuscript').click()">
        <div style="font-size:2rem">📄</div>
        <strong id="drop-label">クリックまたはドラッグ＆ドロップ</strong>
        <p>Word(.docx) または PDF に対応</p>
        <input type="file" id="manuscript" name="manuscript" accept=".docx,.pdf" style="display:none" required>
      </div>

      <label>著者名 <span class="badge">無料</span></label>
      <input type="text" name="author" placeholder="例：日原裕太" value="">

      <label>表紙画像 <span class="badge opt">任意</span></label>
      <input type="file" name="cover" accept=".jpg,.jpeg,.png">
      <p style="font-size:0.8rem;color:#999;margin-top:4px">
        ※表紙なしでも変換できます。KDP推奨サイズ: 2560×1600px
      </p>

      <button type="submit" id="btn">✨ EPUBに変換する（無料）</button>
    </form>

    <div class="progress" id="progress">
      <div class="spinner"></div>
      <p style="margin-top:8px">変換中…しばらくお待ちください</p>
    </div>
    <div class="result" id="result">
      ✅ 変換完了！ <a id="dl-link" href="#">EPUBをダウンロード</a>
    </div>
    <div class="error" id="err"></div>
  </div>

  <div class="cta">
    <p>表紙デザイン・レイアウト調整・KDP出版代行もお任せください</p>
    <a href="https://cortispublisher.com/" target="_blank">👉 cortis出版に相談する（無料）</a>
  </div>
</div>

<script>
const drop = document.getElementById('drop');
const input = document.getElementById('manuscript');
const label = document.getElementById('drop-label');

input.addEventListener('change', () => {
  if (input.files[0]) label.textContent = '✅ ' + input.files[0].name;
});
drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('hover'); });
drop.addEventListener('dragleave', () => drop.classList.remove('hover'));
drop.addEventListener('drop', e => {
  e.preventDefault(); drop.classList.remove('hover');
  if (e.dataTransfer.files[0]) {
    input.files = e.dataTransfer.files;
    label.textContent = '✅ ' + e.dataTransfer.files[0].name;
  }
});

document.getElementById('form').addEventListener('submit', async e => {
  e.preventDefault();
  const btn = document.getElementById('btn');
  const prog = document.getElementById('progress');
  const res = document.getElementById('result');
  const err = document.getElementById('err');

  btn.disabled = true;
  prog.classList.add('show');
  res.classList.remove('show');
  err.classList.remove('show');

  try {
    const fd = new FormData(e.target);
    const resp = await fetch('/convert', { method: 'POST', body: fd });
    if (!resp.ok) {
      const j = await resp.json().catch(() => ({}));
      throw new Error(j.detail || 'エラーが発生しました');
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const dl = document.getElementById('dl-link');
    const cd = resp.headers.get('content-disposition') || '';
    const m = cd.match(/filename="?([^"]+)"?/);
    dl.href = url;
    dl.download = m ? m[1] : 'book.epub';
    dl.click();
    res.classList.add('show');
  } catch(ex) {
    err.textContent = '⚠️ ' + ex.message;
    err.classList.add('show');
  } finally {
    btn.disabled = false;
    prog.classList.remove('show');
  }
});
</script>
</body>
</html>"""

WIDGET_HTML = HTML_PAGE.replace("max-width: 640px", "max-width: 100%").replace(
    "margin: 40px auto", "margin: 0 auto"
)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8765, reload=True)
