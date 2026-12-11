"""Bounded, dependency-free readers for common office and text formats."""
import csv
import html
import json
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

class TextHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0
    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "nav"}:
            self.hidden += 1
        if tag in {"p", "div", "section", "article", "h1", "h2", "h3", "li", "tr", "br"}:
            self.parts.append("\n")
    def handle_endtag(self, tag):
        if tag in {"script", "style", "nav"} and self.hidden:
            self.hidden -= 1
        if tag in {"p", "h1", "h2", "h3", "li", "tr"}:
            self.parts.append("\n")
    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)
    def text(self):
        return re.sub(r"\n{3,}", "\n\n", html.unescape("".join(self.parts))).strip()

def parse(path: Path):
    """Yield (text, structural metadata) without loading unbounded archive members."""
    extension = path.suffix.lower()
    if extension == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = csv.reader(f)
            header = next(rows, [])
            for number, row in enumerate(rows, 2):
                yield " | ".join(f"{header[i] if i < len(header) else i}: {value}" for i, value in enumerate(row)), {"row": number}
    elif extension == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        for index, item in enumerate(data if isinstance(data, list) else [data]):
            yield json.dumps(item, ensure_ascii=False), {"item_index": index}
    elif extension in {".html", ".htm"}:
        parser = TextHTML()
        parser.feed(path.read_text(encoding="utf-8-sig"))
        yield parser.text(), {}
    elif extension == ".docx":
        with zipfile.ZipFile(path) as archive:
            if archive.getinfo("word/document.xml").file_size > 30_000_000:
                raise ValueError("DOCX content too large")
            root = ET.fromstring(archive.read("word/document.xml"))
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            for number, paragraph in enumerate(root.findall(".//w:p", ns), 1):
                text = "".join(n.text or "" for n in paragraph.findall(".//w:t", ns)).strip()
                if text:
                    yield text, {"paragraph": number}
    elif extension == ".xlsx":
        with zipfile.ZipFile(path) as archive:
            shared = []
            if "xl/sharedStrings.xml" in archive.namelist():
                if archive.getinfo("xl/sharedStrings.xml").file_size > 30_000_000:
                    raise ValueError("XLSX content too large")
                root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                shared = ["".join(x.itertext()) for x in root]
            ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            for sheet in sorted(x for x in archive.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", x)):
                if archive.getinfo(sheet).file_size > 30_000_000:
                    raise ValueError("XLSX sheet too large")
                root = ET.fromstring(archive.read(sheet))
                for row in root.findall(".//m:sheetData/m:row", ns):
                    values = []
                    for cell in row.findall("m:c", ns):
                        value = cell.find("m:v", ns)
                        inline = cell.find("m:is", ns)
                        content = value.text if value is not None else "".join(inline.itertext()) if inline is not None else ""
                        if cell.get("t") == "s" and content:
                            content = shared[int(content)]
                        if content:
                            values.append(f"{cell.get('r')}: {content}")
                    if values:
                        yield " | ".join(values), {"sheet": Path(sheet).stem, "row": int(row.get("r", "0"))}
