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

QURAN_BRACKET_RE = re.compile(r"﴿[^﴾]+﴾|\[[^\]]+\]")
HADITH_HINT_RE = re.compile(r"(قال رسول الله|صلى الله عليه وسلم|رواه\s+\S+|متفق عليه|حديث\s+[^\n.]+)", re.MULTILINE)


def normalize_spaces(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def add_arabic_diacritics_careful(text: str) -> str:
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("-") or s.startswith("*"):
            lines.append(line)
            continue
        s = re.sub(r"\bالله\b", "اللَّهُ", s)
        s = re.sub(r"\bالرحمن\b", "الرَّحْمَنُ", s)
        s = re.sub(r"\bالرحيم\b", "الرَّحِيمُ", s)
        s = re.sub(r"\bالحمد لله\b", "الْحَمْدُ لِلَّهِ", s)
        lines.append(s)
    return "\n".join(lines)


def extract_verses_and_hadiths(text: str) -> tuple[list[str], list[str]]:
    verses = [m.group(0).strip() for m in QURAN_BRACKET_RE.finditer(text)]
    hadiths = [m.group(0).strip() for m in HADITH_HINT_RE.finditer(text)]
    return verses, hadiths


def find_colloquial_notes(text: str) -> list[str]:
    found = []
    for word in COLLOQUIAL_WORDS:
        pattern = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)")
        matches = pattern.findall(text)
        if matches:
            found.append(f"لفظ «{word}» (تكرر {len(matches)} مرة)")
    return found


def collect_candidate_files() -> list[Path]:
    ignored_names = {"build_book.py", "fetch_and_prepare.py", "readme.md"}
    candidates: list[Path] = []
    seen: set[Path] = set()

    for base in SOURCE_DIRS:
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            if any(part in {".git", ".github", "built_books", "ملاحظات_المراجعة", "تقارير", "review_notes"} for part in p.parts):
                continue
            if p.name.lower() in ignored_names:
                continue
            if p.suffix.lower() in {".txt", ".md", ".json"}:
                resolved = p.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    candidates.append(p)
    return candidates


def parse_file_content(path: Path) -> tuple[str, str, str]:
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return path.stem, "", "missing_or_empty"

    if path.suffix.lower() == ".json":
        try:
            data = json.loads(raw)
        except Exception:
            return path.stem, "", "invalid_json"

        if isinstance(data, list):
            texts = []
            titles = []
            has_missing_flag = False
            for item in data:
                if isinstance(item, dict):
                    t = str(item.get("title") or item.get("medium_id") or path.stem).strip()
                    titles.append(t)
                    content = (
                        item.get("transcript")
                        or item.get("text")
                        or item.get("content")
                        or ""
                    )
                    content_str = str(content).strip()
                    if content_str:
                        texts.append(f"## {t}\n\n{content_str}")
                    elif str(item.get("transcript_status", "")).lower() == "missing_transcript" or int(item.get("char_count", 0) or 0) == 0:
                        has_missing_flag = True

            combined = "\n\n".join(texts).strip()
            if combined and not has_missing_flag:
                return titles[0] if len(titles) == 1 else path.stem, combined, "present"
            if combined and has_missing_flag:
                return titles[0] if len(titles) == 1 else path.stem, combined, "partial_missing"
            return titles[0] if len(titles) == 1 else path.stem, "", "missing_or_empty"

        if isinstance(data, dict):
            title = str(data.get("title") or path.stem).strip()
            content = str(data.get("transcript") or data.get("text") or data.get("content") or "").strip()
            return title, content, ("present" if content
