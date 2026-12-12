import json
import re
from datetime import datetime, timezone
from pathlib import Path

SOURCE_DIRS = [Path("raw_transcripts"), Path("transcripts"), Path("sources"), Path(".")]
OUT_BOOK_DIR = Path("built_books")
OUT_NOTES_DIR = Path("ملاحظات_المراجعة")
OUT_REPORTS_DIR = Path("تقارير")

COLLOQUIAL_WORDS = [
    "عشان", "كذا", "بس", "مرة", "يعني", "طيب", "الحين", "وش", "إيش",
    "ليش", "مو", "مافي", "أبغى", "يبغى", "تبي", "يبي", "صراحة", "شوي",
    "كده", "عادي", "تمام", "خلاص", "زينا", "زي", "حق", "حقت", "حقه",
]

QURAN_RE = re.compile(r"﴿[^﴾]+﴾|\[[^\]]+\]")
HADITH_RE = re.compile(r"(قال رسول الله|صلى الله عليه وسلم|رواه\s+\S+|متفق عليه|حديث\s+[^\n.]+)")


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def add_light_diacritics(text: str) -> str:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("-"):
            out.append(line)
            continue
        s = re.sub(r"\bالله\b", "اللَّهُ", s)
        s = re.sub(r"\bالرحمن\b", "الرَّحْمَنُ", s)
        s = re.sub(r"\bالرحيم\b", "الرَّحِيمُ", s)
        out.append(s)
    return "\n".join(out)


def find_files() -> list[Path]:
    skip_names = {"build_book.py", "fetch_and_prepare.py", "readme.md"}
    skip_dirs = {".git", ".github", "built_books", "ملاحظات_المراجعة", "تقارير", "review_notes"}
    found = []
    seen = set()
    for base in SOURCE_DIRS:
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.name.lower() in skip_names:
                continue
            if any(part in skip_dirs for part in p.parts):
                continue
            if p.suffix.lower() in {".txt", ".md", ".json"}:
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    found.append(p)
    return found


def read_one(path: Path) -> tuple[str, str, str]:
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return path.stem, "", "missing_or_empty"
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(raw)
        except Exception:
            return path.stem, "", "invalid_json"
        if isinstance(data, list):
            parts = []
            missing_seen = False
            for item in data:
                if isinstance(item, dict):
                    t = str(item.get("title") or item.get("medium_id") or path.stem).strip()
                    txt = str(item.get("transcript") or item.get("text") or item.get("content") or "").strip()
                    if txt:
                        parts.append(f"## {t}\n\n{txt}")
                    elif str(item.get("transcript_status", "")).lower() == "missing_transcript" or int(item.get("char_count", 0) or 0) == 0:
                        missing_seen = True
            joined = "\n\n".join(parts).strip()
            if joined and not missing_seen:
                return path.stem, joined, "present"
            if joined and missing_seen:
                return path.stem, joined, "partial_missing"
            return path.stem, "", "missing_or_empty"
        if isinstance(data, dict):
            t = str(data.get("title") or path.stem).strip()
            txt = str(data.get("transcript") or data.get("text") or data.get("content") or "").strip()
            return t, txt, ("present" if txt else "missing_or_empty")
    return path.stem, raw, "present"


def main() -> None:
    OUT_BOOK_DIR.mkdir(parents=True, exist_ok=True)
    OUT_NOTES_DIR.mkdir(parents=True, exist_ok=True)
    OUT_REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    files = find_files()

    book = ["# الكتاب المعدّ للنشر\n", f"_تاريخ التوليد: {now}_\n"]
    notes = ["# ملاحظات المراجعة والألفاظ العامية\n", f"_تاريخ الفحص: {now}_\n"]
    report_rows = []

    present_c = 0
    partial_c = 0
    missing_c = 0
    verses_total = 0
    hadiths_total = 0

    for f in files:
        title, content, status = read_one(f)
        cleaned = clean_text(content)
        if not cleaned:
            missing_c += 1
            notes.append(f"## {title} (`{f.name}`)\n- الحالة: مفقود أو فارغ\n")
            report_rows.append({"file": str(f), "title": title, "status": status, "chars": 0})
            continue

        if status == "partial_missing":
            partial_c += 1
        else:
            present_c += 1

        formatted = add_light_diacritics(cleaned)
        verses = [m.group(0).strip() for m in QURAN_RE.finditer(formatted)]
        hadiths = [m.group(0).strip() for m in HADITH_RE.finditer(formatted)]
        verses_total += len(verses)
        hadiths_total += len(hadiths)

        book.append(f"## {title}\n\n{formatted}\n")
        if verses:
            book.append("### الآيات المستخرجة\n" + "\n".join(f"- {v}" for v in verses) + "\n")
        if hadiths:
            book.append("### الأحاديث المستخرجة\n" + "\n".join(f"- {h}" for h in hadiths) + "\n")

        colloq = []
        for w in COLLOQUIAL_WORDS:
            cnt = len(re.findall(rf"(?<!\w){re.escape(w)}(?!\w)", cleaned))
            if cnt:
                colloq.append(f"- «{w}»: {cnt}")

        notes.append(f"## {title} (`{f.name}`)\n- الحالة: {status}\n- الأحرف: {len(cleaned)}\n")
        if colloq:
            notes.append("- ألفاظ عامية:\n" + "\n".join(f"  {c}" for c in colloq) + "\n")

        report_rows.append({
            "file": str(f),
            "title": title,
            "status": status,
            "chars": len(cleaned),
            "verses": len(verses),
            "hadiths": len(hadiths),
        })

    if present_c == 0 and partial_c == 0:
        book.append("## تنبيه\n\nلا توجد تفريغات مكتملة بعد. راجع التقرير الشامل.\n")

    (OUT_BOOK_DIR / "كتاب_النشر.md").write_text("\n".join(book), encoding="utf-8")
    (OUT_NOTES_DIR / "ملاحظات_والعامية.md").write_text("\n".join(notes), encoding="utf-8")

    summary = {
        "generated_at": now,
        "total_files": len(files),
        "present": present_c,
        "partial": partial_c,
        "missing": missing_c,
        "verses": verses_total,
        "hadiths": hadiths_total,
        "items": report_rows,
    }
    (OUT_REPORTS_DIR / "تقرير_شامل.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    md_report = [
        "# التقرير الشامل\n",
        f"- إجمالي الملفات: {len(files)}",
        f"- موجود ومكتمل: {present_c}",
        f"- ناقص جزئياً: {partial_c}",
        f"- مفقود أو فارغ: {missing_c}",
        f"- إجمالي الآيات المستخرجة: {verses_total}",
        f"- إجمالي الأحاديث المستخرجة: {hadiths_total}\n",
    ]
    for r in report_rows:
        md_report.append(f"- **{r['title']}** (`{r['file']}`): الحالة=`{r['status']}`، الأحرف=`{r['chars']}`")
    (OUT_REPORTS_DIR / "تقرير_شامل.md").write_text("\n".join(md_report), encoding="utf-8")
    print("Done.")


if __name__ == "__main__":
    main()
