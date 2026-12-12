from pathlib import Path
from datetime import datetime
import re


RAW_DIR = Path("raw_transcripts")
OUT_DIR = Path("built_books")
NOTES_DIR = Path("review_notes")


def clean_line(line: str) -> str:
    text = line.strip()
    text = re.sub(r"\s+", " ", text)
    return text


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    NOTES_DIR.mkdir(parents=True, exist_ok=True)

    source_files = sorted(RAW_DIR.glob("*.txt")) if RAW_DIR.exists() else []
    book_parts = ["# الكتاب المجمع\n"]
    notes_parts = [f"# ملاحظات المراجعة ({datetime.utcnow().isoformat()}Z)\n"]

    if not source_files:
        book_parts.append("لم يتم العثور على ملفات نصوص خام داخل مجلد raw_transcripts بعد.\n")
        notes_parts.append("- لا توجد ملفات .txt داخل raw_transcripts لمعالجتها.\n")
    else:
        for file_path in source_files:
            raw_text = file_path.read_text(encoding="utf-8", errors="replace")
            lines = [clean_line(ln) for ln in raw_text.splitlines() if clean_line(ln)]

            book_parts.append(f"## {file_path.stem}\n")
            book_parts.extend(f"{ln}\n\n" for ln in lines)

            notes_parts.append(f"- تمت معالجة الملف `{file_path.name}` ({len(lines)} سطر).\n")

    (OUT_DIR / "book.md").write_text("\n".join(book_parts), encoding="utf-8")
    (NOTES_DIR / "review.md").write_text("\n".join(notes_parts), encoding="utf-8")
    print("Build completed successfully.")


if __name__ == "__main__":
    main()
