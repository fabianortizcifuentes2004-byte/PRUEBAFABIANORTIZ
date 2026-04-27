"""Dependency-free PDF writer used by the seed script.

Hand-rolled rather than pulling a PDF library because (a) seed data
only needs proof-of-concept documents and (b) keeping the seed script
dependency-free speeds up CI and reduces attack surface.

The output is a valid PDF 1.4 that opens in any viewer.
"""
from __future__ import annotations

from pathlib import Path


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_demo_pdf(path: Path, title: str, lines: list[str]) -> None:
    text_ops: list[str] = [
        f"BT /F1 18 Tf 72 760 Td ({_escape(title)}) Tj ET"
    ]
    y = 720
    for line in lines:
        text_ops.append(f"BT /F1 11 Tf 72 {y} Td ({_escape(line)}) Tj ET")
        y -= 18
        if y < 60:
            break
    stream = "\n".join(text_ops)

    objects: list[str] = [
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            "3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>\nendobj\n"
        ),
        f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n{stream}\nendstream\nendobj\n",
        "5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    body = "%PDF-1.4\n"
    offsets: list[int] = []
    for obj in objects:
        offsets.append(len(body.encode("latin-1")))
        body += obj

    xref_offset = len(body.encode("latin-1"))
    xref = f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    for off in offsets:
        xref += f"{off:010d} 00000 n \n"
    body += xref
    body += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body.encode("latin-1"))
