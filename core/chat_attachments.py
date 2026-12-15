"""Temporary per-request document attachments.

Never writes attachments into shared knowledge bases.
"""

import base64
import hashlib
import tempfile
import zipfile

from pathlib import Path

from core.document_loader import load_documents
from core.privacy import attachment_root


EXTENSIONS = {
    ".txt", ".md", ".pdf",
    ".docx", ".xlsx", ".csv",
}

MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_TOTAL_SIZE = 12 * 1024 * 1024
MAX_TEXT = 24000
MAX_FILES = 3


def parse_attachments(items, knowledge_base):

    if len(items) > MAX_FILES:

        raise ValueError(
            "Maximum three attachments"
        )

    results = []
    total_size = 0
    total_text = 0
    filenames = set()

    with tempfile.TemporaryDirectory(
        prefix="ukp-chat-", dir=attachment_root()
    ) as folder:

        root = Path(folder)

        for index, item in enumerate(items):

            filename = item.filename

            if (
                not filename
                or filename in {".", ".."}
                or any(
                    c in filename
                    for c in '/\\:*?"<>|'
                )
                or any(ord(c) < 32 for c in filename)
                or filename.endswith((" ", "."))
                or Path(filename).is_reserved()
            ):

                raise ValueError(
                    "Invalid attachment filename"
                )

            if filename.casefold() in filenames:

                raise ValueError(
                    "Duplicate attachment filename"
                )

            filenames.add(filename.casefold())

            suffix = Path(filename).suffix.lower()

            if suffix not in EXTENSIONS:

                raise ValueError(
                    "Unsupported attachment format"
                )

            try:

                raw = base64.b64decode(
                    item.content_b64,
                    validate=True,
                )

            except (ValueError, TypeError):

                raise ValueError(
                    "Invalid attachment encoding"
                )

            if not raw or len(raw) > MAX_FILE_SIZE:

                raise ValueError(
                    "Each attachment must be under 5 MB"
                )

            total_size += len(raw)

            if total_size > MAX_TOTAL_SIZE:

                raise ValueError(
                    "Total attachment size exceeds 12 MB"
                )

            directory = root / str(index)
            directory.mkdir()

            path = directory / filename
            path.write_bytes(raw)

            if suffix == ".pdf" and not raw.startswith(b"%PDF-"):

                raise ValueError(
                    "Invalid PDF attachment"
                )

            # Office 文档是 ZIP 容器，限制展开大小。

            if suffix in {".docx", ".xlsx"}:

                try:

                    with zipfile.ZipFile(path) as archive:

                        entries = archive.infolist()

                        if (
                            len(entries) > 1500
                            or sum(
                                x.file_size for x in entries
                            ) > 30 * 1024 * 1024
                            or any(
                                x.flag_bits & 1
                                for x in entries
                            )
                        ):

                            raise ValueError(
                                "Unsafe or oversized Office document"
                            )

                except zipfile.BadZipFile:

                    raise ValueError(
                        "Invalid Office attachment"
                    )

            try:

                documents = load_documents(
                    directory=directory,
                    knowledge_base=knowledge_base,
                )

            except Exception:

                raise ValueError(
                    "Unable to parse attachment"
                )

            file_results = []

            for page_index, document in enumerate(documents):

                content = document.page_content.strip()

                if not content:
                    continue

                total_text += len(content)

                if total_text > MAX_TEXT:

                    raise ValueError(
                        "Attachment text exceeds 24000 characters; "
                        "split the document and retry"
                    )

                identifier = hashlib.sha256(
                    raw
                    + str(page_index).encode()
                ).hexdigest()

                file_results.append({
                    "content": content,
                    "metadata": {
                        "source": "Attachment: " + filename,
                        "page": document.metadata.get("page"),
                        "chunk_id": "attachment:" + identifier,
                        "knowledge_base": knowledge_base,
                        "origin": "temporary_attachment",
                    },
                    "distance": None,
                    "bm25_score": None,
                    "rrf_score": None,
                })

            if not file_results:

                raise ValueError(
                    "Attachment contains no readable text"
                )

            results.extend(file_results)

    return results
