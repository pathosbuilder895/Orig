"""pdf_text.py: a small writer for PDFs that hold nothing but text.

Only what ``marking_pdf`` needs: pages, one gray at a time, and lines of text
in TrueType fonts that ship with the app. Each font is cut down to the letters
used and embedded, with a table that lets a reader (and ``marking_pdf`` itself)
get the text back out. No pictures, so no image library is needed.
"""

from __future__ import annotations

import io
import zlib
from pathlib import Path


class Font:
    """A TrueType font: which letters it has and how wide they are."""

    def __init__(self, name: str, path: Path):
        from fontTools.ttLib import TTFont

        self.name, self.path = name, path
        with TTFont(path, lazy=True) as f:
            self.em = f["head"].unitsPerEm
            self.glyphs: dict[int, int] = {ch: f.getGlyphID(g) for ch, g in f.getBestCmap().items()}
            hmtx, order = f["hmtx"], f.getGlyphOrder()
            self._advance = [hmtx[g][0] for g in order]
            h, hhea = f["head"], f["hhea"]
            self.box = [self.em1000(v) for v in (h.xMin, h.yMin, h.xMax, h.yMax)]
            self.ascent, self.descent = self.em1000(hhea.ascent), self.em1000(hhea.descent)
            self.angle = f["post"].italicAngle

    def em1000(self, units: float) -> int:
        return round(units * 1000 / self.em)

    def advance(self, glyph: int) -> int:
        return self.em1000(self._advance[glyph])

    def width(self, text: str, size: float) -> float:
        return sum(self.advance(self.glyphs[ord(c)]) for c in text) * size / 1000

    def subset(self, glyphs: set[int]) -> bytes:
        """The font file with only these glyphs drawn; their numbers stay."""
        from fontTools import subset

        options = subset.Options(
            retain_gids=True, hinting=False, layout_features=[], notdef_outline=True,
            drop_tables=["GSUB", "GPOS", "GDEF", "kern", "name", "FFTM"],
        )  # fmt: skip
        font = subset.load_font(str(self.path), options)
        cutter = subset.Subsetter(options)
        cutter.populate(gids=sorted(glyphs))
        cutter.subset(font)
        out = io.BytesIO()
        font.save(out)
        font.close()
        return out.getvalue()


class TextPdf:
    def __init__(self, width: float, height: float, title: str):
        self.width, self.height, self.title = width, height, title
        self._pages: list[bytes] = []
        self._ops: list[str] = []
        self._fonts: dict[str, Font] = {}
        self._used: dict[str, dict[int, str]] = {}  # font name -> glyph -> letter

    def gray(self, level: float) -> None:
        self._ops.append(f"{level:g} g")

    def text(self, font: Font, size: float, x: float, y: float, text: str) -> None:
        self._fonts[font.name] = font
        used = self._used.setdefault(font.name, {})
        codes = []
        for ch in text:
            glyph = font.glyphs[ord(ch)]
            # Two letters can share a glyph (space and no-break space).
            used[glyph] = min(ch, used.get(glyph, ch))
            codes.append(f"{glyph:04X}")
        self._ops.append(f"BT /{font.name} {size:g} Tf {x:.2f} {y:.2f} Td <{''.join(codes)}> Tj ET")

    def text_right(self, font: Font, size: float, right: float, y: float, text: str) -> None:
        self.text(font, size, right - font.width(text, size), y, text)

    def end_page(self) -> None:
        self._pages.append("\n".join(self._ops).encode("ascii"))
        self._ops = []

    def save(self) -> bytes:
        objects: list[bytes] = []

        def add(body: str | bytes) -> int:
            objects.append(body.encode("ascii") if isinstance(body, str) else body)
            return len(objects)

        def stream(data: bytes, extra: str = "") -> int:
            packed = zlib.compress(data)
            head = f"<< /Length {len(packed)} /Filter /FlateDecode {extra}>>\nstream\n"
            return add(head.encode("ascii") + packed + b"\nendstream")

        fonts = "".join(
            f"/{name} {self._font(font, self._used[name], add, stream)} 0 R "
            for name, font in self._fonts.items()
        )
        tree = len(objects) + 2 * len(self._pages) + 1
        kids = []
        for page in self._pages:
            content = stream(page)
            kids.append(
                add(
                    f"<< /Type /Page /Parent {tree} 0 R "
                    f"/MediaBox [0 0 {self.width:g} {self.height:g}] "
                    f"/Resources << /Font << {fonts}>> >> /Contents {content} 0 R >>"
                )
            )
        refs = " ".join(f"{k} 0 R" for k in kids)
        add(f"<< /Type /Pages /Kids [{refs}] /Count {len(kids)} >>")
        root = add(f"<< /Type /Catalog /Pages {tree} 0 R >>")
        title = ("\ufeff" + self.title).encode("utf-16-be", "replace").hex()
        info = add(f"<< /Title <{title}> >>")

        out = io.BytesIO()
        out.write(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        at = []
        for n, body in enumerate(objects, 1):
            at.append(out.tell())
            out.write(b"%d 0 obj\n%s\nendobj\n" % (n, body))
        start = out.tell()
        out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
        out.write(b"".join(b"%010d 00000 n \n" % a for a in at))
        out.write(
            b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, root, info, start)
        )
        return out.getvalue()

    @staticmethod
    def _font(font: Font, used: dict[int, str], add, stream) -> int:
        data = font.subset(set(used))
        name = f"ORIGPD+{font.name}"
        file = stream(data, f"/Length1 {len(data)} ")
        box = " ".join(map(str, font.box))
        about = add(
            f"<< /Type /FontDescriptor /FontName /{name} /Flags 4 /FontBBox [{box}] "
            f"/ItalicAngle {font.angle:g} /Ascent {font.ascent} /Descent {font.descent} "
            f"/CapHeight {font.ascent} /StemV 80 /FontFile2 {file} 0 R >>"
        )
        widths = " ".join(f"{g} [{font.advance(g)}]" for g in sorted(used))
        inner = add(
            f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{name} "
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            f"/FontDescriptor {about} 0 R /CIDToGIDMap /Identity /W [{widths}] >>"
        )
        letters = stream(_to_unicode(used))
        return add(
            f"<< /Type /Font /Subtype /Type0 /BaseFont /{name} /Encoding /Identity-H "
            f"/DescendantFonts [{inner} 0 R] /ToUnicode {letters} 0 R >>"
        )


def _to_unicode(used: dict[int, str]) -> bytes:
    """The table that turns glyph numbers back into letters."""
    rows = [f"<{g:04X}> <{ch.encode('utf-16-be').hex().upper()}>" for g, ch in sorted(used.items())]
    out = [
        "/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
        "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange",
    ]  # fmt: skip
    for i in range(0, len(rows), 100):
        part = rows[i : i + 100]
        out += [f"{len(part)} beginbfchar", *part, "endbfchar"]
    out += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join(out).encode("ascii")
