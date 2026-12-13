import glob
import importlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

RAW_DIR = "raw_transcripts"
BOOKS_DIR = "كتب_جاهزة"
REPORTS_DIR = "تقارير"
AUDIT_DIR = "reports"

LESSONS_PER_BOOK = 20
EXCLUDE_LIVE = True

COLLOQUIAL_PATTERNS = [
    r"\bديال[ه|ك|ي|نا|هم]?\b",
    r"\bهاد[ا|ي|و|شي]?\b",
    r"\bدابا\b",
    r"\bواش\b",
    r"\bملي\b",
    r"\bراه[و|ي]?\b",
    r"\bشنو\b",
    r"\bكاين[ة|ين]?\b",
    r"\bغادي\b",
    r"\bعلاش\b",
    r"\bكيفاش\b",
    r"\bبزاف\b",
    r"\bالحين\b",
    r"\bعشان\b",
    r"\bكذا\b",
    r"\bإيش\b",
    r"\bايش\b",
    r"\bزي\b",
    r"\bحق[ت|ي|ه|هم]?\b",
    r"\bأبغى\b",
    r"\bابغى\b",
    r"\bتبغى\b",
    r"\bيبغى\b",
    r"\bوش\b",
    r"\bليش\b",
    r"\bشلون\b",
    r"\bترا\b",
    r"\bترى\b",
    r"\bيعني\b",
]

ASR_NOISE_PATTERNS = [
    (r"\b(آآ+|أأ+|اه+|همم+|إمم+)\b", "تردد صوتي أثناء الإلقاء"),
    (r"\b(\w{2,})\s+\1\b", "تكرار لفظي متتابع (احتمال خطأ تفريغ آلي)"),
    (r"[A-Za-z]{3,}", "وجود أحرف لاتينية داخل النص العربي"),
]


def _run_cmd(cmd: list[str], timeout: int = 90) -> bool:
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def find_amiri_font_path() -> str | None:
    search_dirs = [
        "/usr/share/fonts",
        "/usr/local/share/fonts",
        os.path.expanduser("~/.local/share/fonts"),
    ]
    for base in search_dirs:
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for fn in files:
                low = fn.lower()
                if "amiri" in low and low.endswith((".ttf", ".otf")):
                    return os.path.join(root, fn)
    return None


def ensure_runtime_environment() -> tuple[object, object | None, dict]:
    """يضمن توفر python-docx وweasyprint والخطوط العربية ويوثق حالة كل عنصر."""
    docx_mod = None
    weasy_mod = None
    env_status = {
        "docx_ok": False,
        "weasyprint_ok": False,
        "amiri_font_path": None,
    }

    try:
        docx_mod = importlib.import_module("docx")
        env_status["docx_ok"] = True
    except ImportError:
        _run_cmd([sys.executable, "-m", "pip", "install", "--quiet", "python-docx"], timeout=90)
        try:
            docx_mod = importlib.import_module("docx")
            env_status["docx_ok"] = True
        except ImportError as exc:
            raise RuntimeError(f"تعذر توفير مكتبة python-docx: {exc}") from exc

    try:
        weasy_mod = importlib.import_module("weasyprint")
        env_status["weasyprint_ok"] = True
    except Exception:
        if os.name == "posix" and _run_cmd(["which", "apt-get"], timeout=15):
            _run_cmd(["sudo", "apt-get", "update", "-y"], timeout=75)
            if not _run_cmd(
                ["sudo", "apt-get", "install", "-y", "fonts-amiri", "fonts-noto-core"],
                timeout=90,
            ):
                _run_cmd(
                    ["sudo", "apt-get", "install", "-y", "fonts-amiri", "fonts-noto"],
                    timeout=90,
                )
        _run_cmd([sys.executable, "-m", "pip", "install", "--quiet", "weasyprint"], timeout=120)
        try:
            weasy_mod = importlib.import_module("weasyprint")
            env_status["weasyprint_ok"] = True
        except Exception:
            weasy_mod = None
            env_status["weasyprint_ok"] = False

    env_status["amiri_font_path"] = find_amiri_font_path()
    return docx_mod, weasy_mod, env_status


def safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|#]+', "_", name).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:80] or "كتاب"


def clean_xml_text(text: str) -> str:
    return re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", text or "")


def is_live_title(title: str) -> bool:
    t = title.lower()
    return ("بث مباشر" in title) or ("live" in t)


def polish_arabic_prose(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+(ثم|ولكن|فإن|لذلك|وبناء على ذلك|والحاصل)\s+", r"، \1 ", text)
    text = re.sub(r"\s+([،.؛:؟!])", r"\1", text)
    return text


def extract_json_payload(raw_text: str) -> tuple[str | None, bool, int]:
    """يستخرج النص المنقح من JSON ويعيد (النص، هل كان JSON، عدد المقاطع)."""
    try:
        obj = json.loads(raw_text)
    except Exception:
        return None, False, 0

    if not isinstance(obj, dict):
        return None, True, 0

    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    segments = data.get("segments") if isinstance(data, dict) else None
    if not isinstance(segments, list) or not segments:
        return None, True, 0

    chunks = []
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        content = polish_arabic_prose(str(seg.get("content") or ""))
        if content:
            chunks.append(content)

    if not chunks:
        return None, True, len(segments)

    paragraphs = []
    para_size = 6
    for i in range(0, len(chunks), para_size):
        para = polish_arabic_prose(" ".join(chunks[i : i + para_size]))
        if para and para[-1] not in (".", "،", "؛", "؟", "!"):
            para += "."
        paragraphs.append(para)

    return "\n\n".join(paragraphs).strip(), True, len(segments)


def extract_title_from_json(raw_text: str) -> str | None:
    try:
        obj = json.loads(raw_text)
    except Exception:
        return None
    if isinstance(obj, dict):
        for container in (obj, obj.get("data")):
            if isinstance(container, dict):
                t = container.get("title")
                if isinstance(t, str) and t.strip():
                    return t.strip()
    return None


def analyze_quality(text: str) -> dict:
    colloquial_hits: dict[str, int] = {}
    for pat in COLLOQUIAL_PATTERNS:
        for m in re.finditer(pat, text):
            word = m.group(0).strip()
            colloquial_hits[word] = colloquial_hits.get(word, 0) + 1

    noise_notes: list[dict] = []
    for pat, label in ASR_NOISE_PATTERNS:
        matches = [m.group(0).strip() for m in re.finditer(pat, text)]
        if matches:
            unique_samples = list(dict.fromkeys(matches))[:6]
            noise_notes.append({
                "issue": label,
                "count": len(matches),
                "samples": unique_samples,
            })

    long_unpunctuated = 0
    for para in text.split("\n\n"):
        if len(para) > 500 and not any(p in para for p in ("،", ".", "؟", "!", "؛", ":")):
            long_unpunctuated += 1

    if long_unpunctuated:
        noise_notes.append({
            "issue": "فقرات طويلة تفتقر إلى علامات الترقيم (تحتاج تقسيماً تحريرياً)",
            "count": long_unpunctuated,
            "samples": [],
        })

    sorted_colloquial = sorted(colloquial_hits.items(), key=lambda x: x[1], reverse=True)
    return {
        "colloquial_total": sum(colloquial_hits.values()),
        "colloquial_words": sorted_colloquial[:25],
        "technical_notes": noise_notes,
    }


def parse_transcript_file(path: str) -> dict:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        raw = clean_xml_text(f.read().strip())

    lines = raw.splitlines()
    fallback_title = os.path.splitext(os.path.basename(path))[0]
    title = fallback_title
    body = raw

    if lines and lines[0].startswith("#"):
        title = lines[0].lstrip("#").strip() or fallback_title
        body = "\n".join(lines[1:]).strip()
    else:
        json_title = extract_title_from_json(body)
        if json_title:
            title = json_title

    extracted, was_json, seg_count = extract_json_payload(body)
    if extracted:
        body = extracted
    else:
        body = polish_arabic_prose(body)

    quality = analyze_quality(body)

    return {
        "file": os.path.basename(path),
        "title": title,
        "body": body,
        "chars": len(body),
        "was_json": was_json,
        "segments_count": seg_count,
        "quality": quality,
    }


def build_docx_book(docx_mod, book_title_display: str, chunk: list[dict], out_path: str) -> bool:
    try:
        Document = docx_mod.Document
        WD_ALIGN_PARAGRAPH = importlib.import_module("docx.enum.text").WD_ALIGN_PARAGRAPH
        OxmlElement = importlib.import_module("docx.oxml").OxmlElement
        qn = importlib.import_module("docx.oxml.ns").qn
        Pt = importlib.import_module("docx.shared").Pt
        RGBColor = importlib.import_module("docx.shared").RGBColor

        def apply_arabic_font(run, font_name: str = "Amiri") -> None:
            run.font.name = font_name
            rPr = run._r.get_or_add_rPr()
            rFonts = rPr.find(qn("w:rFonts"))
            if rFonts is None:
                rFonts = OxmlElement("w:rFonts")
                rPr.insert(0, rFonts)
            rFonts.set(qn("w:ascii"), font_name)
            rFonts.set(qn("w:hAnsi"), font_name)
            rFonts.set(qn("w:cs"), font_name)

        def set_rtl(p, align=WD_ALIGN_PARAGRAPH.RIGHT):
            p.alignment = align
            p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))

        doc = Document()
        doc.sections[0]._sectPr.append(OxmlElement("w:bidi"))

        normal_style = doc.styles["Normal"]
        normal_style.font.name = "Amiri"
        normal_style.font.size = Pt(13)

        p_title = doc.add_paragraph()
        set_rtl(p_title, WD_ALIGN_PARAGRAPH.CENTER)
        r_title = p_title.add_run(clean_xml_text(book_title_display))
        apply_arabic_font(r_title)
        r_title.bold = True
        r_title.font.size = Pt(22)
        r_title.font.color.rgb = RGBColor(0x1B, 0x43, 0x32)

        p_sub = doc.add_paragraph()
        set_rtl(p_sub, WD_ALIGN_PARAGRAPH.CENTER)
        r_sub = p_sub.add_run(
            f"عدد الدروس: {len(chunk)} | إجمالي الأحرف: {sum(x['chars'] for x in chunk):,}"
        )
        apply_arabic_font(r_sub)
        r_sub.font.size = Pt(12)
        r_sub.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

        doc.add_page_break()

        p_toc_h = doc.add_paragraph()
        set_rtl(p_toc_h)
        r_toc_h = p_toc_h.add_run("فهرس دروس الكتاب")
        apply_arabic_font(r_toc_h)
        r_toc_h.bold = True
        r_toc_h.font.size = Pt(16)

        for idx, les in enumerate(chunk, start=1):
            p_item = doc.add_paragraph()
            set_rtl(p_item)
            r_item = p_item.add_run(clean_xml_text(f"{idx}. {les['title']} ({les['chars']:,} حرف)"))
            apply_arabic_font(r_item)
            r_item.font.size = Pt(12)

        doc.add_page_break()

        for idx, les in enumerate(chunk, start=1):
            p_h = doc.add_paragraph()
            set_rtl(p_h)
            r_h = p_h.add_run(clean_xml_text(f"الدرس {idx}: {les['title']}"))
            apply_arabic_font(r_h)
            r_h.bold = True
            r_h.font.size = Pt(16)
            r_h.font.color.rgb = RGBColor(0x1B, 0x43, 0x32)

            p_meta = doc.add_paragraph()
            set_rtl(p_meta)
            r_meta = p_meta.add_run(
                clean_xml_text(f"المصدر: {les['file']} — عدد الأحرف: {les['chars']:,}")
            )
            apply_arabic_font(r_meta)
            r_meta.italic = True
            r_meta.font.size = Pt(10)
            r_meta.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

            for para in les["body"].split("\n\n"):
                clean_p = clean_xml_text(para.strip())
                if not clean_p:
                    continue
                p_body = doc.add_paragraph()
                set_rtl(p_body)
                p_body.paragraph_format.line_spacing = 1.45
                p_body.paragraph_format.space_after = Pt(8)
                r_body = p_body.add_run(clean_p)
                apply_arabic_font(r_body)
                r_body.font.size = Pt(13)

            doc.add_page_break()

        p_notes_h = doc.add_paragraph()
        set_rtl(p_notes_h)
        r_notes_h = p_notes_h.add_run("ملحق الملاحظات والتدقيق اللغوي للكتاب")
        apply_arabic_font(r_notes_h)
        r_notes_h.bold = True
        r_notes_h.font.size = Pt(16)
        r_notes_h.font.color.rgb = RGBColor(0x8B, 0x00, 0x00)

        for idx, les in enumerate(chunk, start=1):
            q = les["quality"]
            p_lh = doc.add_paragraph()
            set_rtl(p_lh)
            r_lh = p_lh.add_run(clean_xml_text(f"ملاحظات الدرس {idx}: {les['title']}"))
            apply_arabic_font(r_lh)
            r_lh.bold = True
            r_lh.font.size = Pt(13)

            p_c = doc.add_paragraph()
            set_rtl(p_c)
            if q["colloquial_words"]:
                words_str = "، ".join(f"{w} ({c})" for w, c in q["colloquial_words"])
                r_c = p_c.add_run(
                    clean_xml_text(f"• ألفاظ عامية/دارجة مرصودة ({q['colloquial_total']} موضع): {words_str}")
                )
            else:
                r_c = p_c.add_run("• ألفاظ عامية/دارجة: لم يُرصد شيء بارز.")
            apply_arabic_font(r_c)

            for note in q["technical_notes"]:
                p_n = doc.add_paragraph()
                set_rtl(p_n)
                samples_txt = f" — أمثلة: {', '.join(note['samples'])}" if note["samples"] else ""
                r_n = p_n.add_run(clean_xml_text(f"• {note['issue']} (العدد: {note['count']}){samples_txt}"))
                apply_arabic_font(r_n)

        doc.save(out_path)
        return os.path.exists(out_path) and os.path.getsize(out_path) > 0
    except Exception as exc:
        print(f"   [تنبيه !] فشل بناء DOCX لـ {out_path}: {str(exc)[:100]}")
        return False


def escape_html(text: str) -> str:
    return (
        clean_xml_text(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def build_pdf_book(weasy_mod, book_title_display: str, chunk: list[dict], out_path: str) -> tuple[str, bool]:
    toc_html = "".join(
        f"<li><strong>الدرس {i}:</strong> {escape_html(les['title'])} <span>({les['chars']:,} حرف)</span></li>"
        for i, les in enumerate(chunk, start=1)
    )

    lessons_html = []
    for i, les in enumerate(chunk, start=1):
        paras_html = "".join(
            f"<p>{escape_html(p.strip())}</p>"
            for p in les["body"].split("\n\n")
            if p.strip()
        )
        lessons_html.append(
            f"""
            <section class="lesson">
                <h2>الدرس {i}: {escape_html(les['title'])}</h2>
                <div class="meta">المصدر: {escape_html(les['file'])} — عدد الأحرف: {les['chars']:,}</div>
                {paras_html}
            </section>
            """
        )

    notes_html = []
    for i, les in enumerate(chunk, start=1):
        q = les["quality"]
        if q["colloquial_words"]:
            w_str = "، ".join(f"{escape_html(w)} ({c})" for w, c in q["colloquial_words"])
            col_li = f"<li><strong>ألفاظ عامية/دارجة ({q['colloquial_total']} موضع):</strong> {w_str}</li>"
        else:
            col_li = "<li><strong>ألفاظ عامية/دارجة:</strong> لم يُرصد شيء بارز.</li>"

        tech_lis = "".join(
            f"<li><strong>{escape_html(n['issue'])}:</strong> {n['count']}"
            + (f" (أمثلة: {escape_html('، '.join(n['samples']))})" if n["samples"] else "")
            + "</li>"
            for n in q["technical_notes"]
        )
        notes_html.append(
            f"""
            <div class="note-card">
                <h3>الدرس {i}: {escape_html(les['title'])}</h3>
                <ul>{col_li}{tech_lis}</ul>
            </div>
            """
        )

    amiri_path = find_amiri_font_path()
    font_face_css = ""
    if amiri_path:
        font_face_css = f"""
        @font-face {{
            font-family: 'AmiriLocal';
            src: url('file://{amiri_path}');
        }}
        """

    full_html = f"""
    <!DOCTYPE html>
    <html lang="ar" dir="rtl">
    <head>
        <meta charset="utf-8">
        <style>
            {font_face_css}
            @page {{
                size: A4;
                margin: 2.2cm 2cm;
                @bottom-center {{
                    content: "صفحة " counter(page) " من " counter(pages);
                    font-family: 'AmiriLocal', 'Amiri', 'Noto Naskh Arabic', sans-serif;
                    font-size: 10pt;
                    color: #666;
                }}
            }}
            body {{
                font-family: 'AmiriLocal', 'Amiri', 'Noto Naskh Arabic', 'DejaVu Sans', serif;
                direction: rtl;
                text-align: right;
                line-height: 1.85;
                font-size: 13pt;
                color: #1a1a1a;
            }}
            .cover {{
                text-align: center;
                padding-top: 35%;
                page-break-after: always;
            }}
            .cover h1 {{
                font-size: 26pt;
                color: #1b4332;
                margin-bottom: 12pt;
            }}
            .cover p {{
                font-size: 13pt;
                color: #555;
            }}
            .toc {{
                page-break-after: always;
            }}
            .toc h2 {{
                color: #1b4332;
                border-bottom: 1.5pt solid #1b4332;
                padding-bottom: 6pt;
            }}
            .toc li {{
                margin-bottom: 6pt;
                font-size: 11.5pt;
            }}
            .lesson {{
                page-break-after: always;
            }}
            .lesson h2 {{
                color: #1b4332;
                font-size: 17pt;
                border-bottom: 1pt solid #ccc;
                padding-bottom: 5pt;
            }}
            .meta {{
                font-size: 10pt;
                color: #666;
                margin-bottom: 14pt;
            }}
            p {{
                margin: 0 0 10pt 0;
                text-align: justify;
            }}
            .appendix h2 {{
                color: #8b0000;
                border-bottom: 1.5pt solid #8b0000;
                padding-bottom: 6pt;
            }}
            .note-card {{
                background: #f9f9f9;
                border-right: 3pt solid #8b0000;
                padding: 8pt 12pt;
                margin-bottom: 10pt;
                page-break-inside: avoid;
            }}
            .note-card h3 {{
                margin: 0 0 4pt 0;
                font-size: 12pt;
                color: #222;
            }}
            .note-card ul {{
                margin: 0;
                padding-right: 18pt;
                font-size: 11pt;
            }}
        </style>
    </head>
    <body>
        <div class="cover">
            <h1>{escape_html(book_title_display)}</h1>
            <p>عدد الدروس: {len(chunk)} &nbsp;|&nbsp; إجمالي الأحرف: {sum(x['chars'] for x in chunk):,}</p>
        </div>
        <div class="toc">
            <h2>فهرس دروس الكتاب</h2>
            <ol>{toc_html}</ol>
        </div>
        {''.join(lessons_html)}
        <div class="appendix">
            <h2>ملحق الملاحظات والتدقيق اللغوي</h2>
            {''.join(notes_html)}
        </div>
    </body>
    </html>
    """

    if weasy_mod is not None:
        try:
            weasy_mod.HTML(string=full_html).write_pdf(out_path)
            if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                return out_path, True
        except Exception as e:
            print(f"   [تنبيه !] تعذر توليد PDF عبر weasyprint ({str(e)[:90]}); تم حفظ بديل HTML.")

    fallback_html = os.path.splitext(out_path)[0] + ".html"
    with open(fallback_html, "w", encoding="utf-8") as hf:
        hf.write(full_html)
    return fallback_html, False


def build_notes_markdown(book_title_display: str, chunk: list[dict], out_path: str) -> bool:
    try:
        lines = [
            f"# تقرير الملاحظات والتدقيق اللغوي: {book_title_display}\n",
            f"- عدد الدروس المفحوصة: **{len(chunk)}**",
            f"- إجمالي الكلمات العامية/الدارجة المرصودة: **{sum(x['quality']['colloquial_total'] for x in chunk)}**\n",
            "---\n",
        ]
        for i, les in enumerate(chunk, start=1):
            q = les["quality"]
            lines.append(f"## الدرس {i}: {les['title']}")
            lines.append(f"- **الملف المصدر:** `{les['file']}` | **عدد الأحرف:** {les['chars']:,}")
            if q["colloquial_words"]:
                w_str = "، ".join(f"`{w}` ({c})" for w, c in q["colloquial_words"])
                lines.append(f"- **الألفاظ العامية/الدارجة ({q['colloquial_total']}):** {w_str}")
            else:
                lines.append("- **الألفاظ العامية/دارجة:** نظيف (لم يُرصد شيء بارز).")

            if q["technical_notes"]:
                for n in q["technical_notes"]:
                    samples_txt = f" — أمثلة: {', '.join(f'`{s}`' for s in n['samples'])}" if n["samples"] else ""
                    lines.append(f"- **{n['issue']}:** {n['count']}{samples_txt}")
            else:
                lines.append("- **ملاحظات التفريغ والترقيم:** لا توجد ملاحظات تقنية بارزة.")
            lines.append("")

        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return os.path.exists(out_path) and os.path.getsize(out_path) > 0
    except Exception as exc:
        print(f"   [تنبيه !] فشل حفظ تقرير الملاحظات لـ {out_path}: {str(exc)[:100]}")
        return False


def main():
    print("=" * 60)
    print("بدء تشغيل بناء الكتب والتدقيق الشامل (build_book.py)")
    print("=" * 60)

    docx_mod, weasy_mod, env_status = ensure_runtime_environment()
    print(f"1) مكتبة Word (python-docx): {'[مضبوط ✓]' if env_status['docx_ok'] else '[تنبيه !]'}")
    print(f"2) مكتبة PDF (weasyprint): {'[مضبوط ✓]' if env_status['weasyprint_ok'] else '[تنبيه ! — سيتم إخراج بديل HTML]'}")
    print(
        f"3) خط Amiri العربي: {'[مضبوط ✓] ' + env_status['amiri_font_path'] if env_status['amiri_font_path'] else '[تنبيه ! — لم يُعثر على مسار Amiri محلي وسيُعتمد على خطوط النظام]'}"
    )

    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(BOOKS_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)
    os.makedirs(AUDIT_DIR, exist_ok=True)

    files = sorted(
        glob.glob(os.path.join(RAW_DIR, "*.txt")) + glob.glob(os.path.join(RAW_DIR, "*.md"))
    )

    lessons = []
    skipped_live = 0
    skipped_empty = 0
    json_converted = 0

    for fp in files:
        item = parse_transcript_file(fp)
        if not item["body"]:
            skipped_empty += 1
            continue
        if EXCLUDE_LIVE and is_live_title(item["title"]):
            skipped_live += 1
            continue
        if item["was_json"] and item["segments_count"] > 0:
            json_converted += 1
        lessons.append(item)

    print(
        f"4) قراءة التفريغات: إجمالي الملفات={len(files)} | الدروس المعتمدة={len(lessons)} | "
        f"تم فك JSON بنجاح لـ {json_converted} ملف | مستبعد بث مباشر={skipped_live} | فارغ={skipped_empty} -> "
        f"{'[مضبوط ✓]' if lessons else '[تنبيه ! — لا توجد دروس صالحة للبناء]'}"
    )

    books_created = []
    for idx in range(0, len(lessons), LESSONS_PER_BOOK):
        chunk = lessons[idx : idx + LESSONS_PER_BOOK]
        book_num = (idx // LESSONS_PER_BOOK) + 1
        base_name = safe_filename(f"الكتاب_{book_num:02d}_من_تفريغات_فقيه")
        display_title = f"الكتاب {book_num:02d} من تفريغات فقيه"

        docx_path = os.path.join(BOOKS_DIR, f"{base_name}.docx")
        pdf_target = os.path.join(BOOKS_DIR, f"{base_name}.pdf")
        notes_path = os.path.join(BOOKS_DIR, f"{base_name}_ملاحظات_وتدقيق.md")

        docx_ok = build_docx_book(docx_mod, display_title, chunk, docx_path)
        pdf_actual, pdf_ok = build_pdf_book(weasy_mod, display_title, chunk, pdf_target)
        notes_ok = build_notes_markdown(display_title, chunk, notes_path)

        colloquial_sum = sum(x["quality"]["colloquial_total"] for x in chunk)
        chars_sum = sum(x["chars"] for x in chunk)

        print(
            f"   • {display_title} ({len(chunk)} دروس، {chars_sum:,} حرف): "
            f"DOCX={'[مضبوط ✓]' if docx_ok else '[تنبيه !]'} | "
            f"PDF={'[مضبوط ✓]' if pdf_ok else '[بديل HTML !]'} | "
            f"الملاحظات={'[مضبوط ✓]' if notes_ok else '[تنبيه !]'} | "
            f"عامية مرصودة={colloquial_sum}"
        )

        books_created.append({
            "book_number": book_num,
            "docx_file": docx_path,
            "docx_ok": docx_ok,
            "pdf_file": pdf_actual,
            "pdf_ok": pdf_ok,
            "notes_file": notes_path,
            "notes_ok": notes_ok,
            "lessons_count": len(chunk),
            "total_chars": chars_sum,
            "colloquial_hits_total": colloquial_sum,
        })

    audit = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "environment_status": env_status,
        "raw_files_found": len(files),
        "lessons_included": len(lessons),
        "json_transcripts_converted": json_converted,
        "skipped_live": skipped_live,
        "skipped_empty": skipped_empty,
        "books_created_count": len(books_created),
        "books": books_created,
    }

    with open(os.path.join(AUDIT_DIR, "sync_audit.json"), "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)

    with open(os.path.join(REPORTS_DIR, "تقرير_البناء.json"), "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)

    print("5) حفظ تقارير التدقيق (sync_audit.json و تقرير_البناء.json): [مضبوط ✓]")
    print("=" * 60)
    print(f"النتيجة النهائية: تم بناء {len(books_created)} كتاب(اً) من {len(lessons)} درس(اً).")
    print("=" * 60)


if __name__ == "__main__":
    main()
