"""Read selected local PDFs one page at a time; use OCR only for empty pages."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def command(args):
    return subprocess.run(args, capture_output=True, check=True, timeout=60).stdout.decode("utf-8", "replace")


def extract(pdf, source, folder, language="tur+eng", start=1, count=10):
    if urlsplit(source).scheme not in {"http", "https"} or not urlsplit(source).hostname:
        raise ValueError("An original source URL is required")
    if start < 1 or not 1 <= count <= 25:
        raise ValueError("Select 1 to 25 pages per run")
    pdf = Path(pdf).resolve(strict=True)
    if pdf.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Pilot file size limit is 32 MiB")
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, check=True,
                          env={**os.environ, "LC_ALL": "C"}, timeout=30).stdout
    total = int(re.search(r"^Pages:\s+(\d+)", info, re.M)[1])
    if start > total:
        raise ValueError("Start page exceeds document length")
    folder = Path(folder) / "document-pages"
    folder.mkdir(parents=True, exist_ok=True)
    with pdf.open("rb") as handle:
        revision = hashlib.file_digest(handle, "sha256").hexdigest()
    prefix = hashlib.sha256(source.encode()).hexdigest() + "-" + revision
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        image = Path(tmp) / "page"
        for page in range(start, min(total, start + count - 1) + 1):
            select = ["-f", str(page), "-l", str(page)]
            method, text = "native", ""
            try:
                text = command(["pdftotext", *select, "-layout", str(pdf), "-"]).strip()
                if not text:
                    method = "ocr"
                    command(["pdftoppm", *select, "-scale-to", "1800", "-gray", "-singlefile", "-png", str(pdf), str(image)])
                    text = command(["tesseract", str(image) + ".png", "stdout", "-l", language]).strip()
            except (OSError, subprocess.SubprocessError):
                method = "unread"
            row = {"source": source, "revision": revision, "page": page, "total_pages": total,
                   "method": method if text else "unread", "text": text[:16000], "truncated": len(text) > 16000}
            target = folder / f"{prefix}-{page}.json"
            staged = Path(tmp) / "row.json"
            staged.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
            os.replace(staged, target)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf")
    p.add_argument("source")
    p.add_argument("folder")
    p.add_argument("--language", default="tur+eng")
    p.add_argument("--start", type=int, default=1)
    p.add_argument("--count", type=int, default=10)
    args = p.parse_args()
    extract(args.pdf, args.source, args.folder, args.language, args.start, args.count)
