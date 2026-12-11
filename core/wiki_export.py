import argparse
import json
import re

from pathlib import Path

from core.wiki_engine import (
    WIKI_DIR,
    now,
    read_source,
    fingerprint,
)
from core.wiki_governance import list_claims
from core.wiki_version import list_versions


def yaml_string(value):

    return json.dumps(
        str(value),
        ensure_ascii=False,
    )


def fenced_text(value):

    value = str(value)

    runs = re.findall(r"`+", value)

    length = max(
        [3] + [len(run) + 1 for run in runs]
    )

    fence = "`" * length

    return f"{fence}\n{value}\n{fence}"


def render_claim(claim):

    frontmatter = [
        "---",
        "type: knowledge-claim",
        f"claim_id: {claim['id']}",
        "subject: " + yaml_string(claim["subject"]),
        "predicate: " + yaml_string(claim["predicate"]),
        "value: " + yaml_string(claim["value"]),
        "source: " + yaml_string(claim["source"]),
        "knowledge_base: " + yaml_string(
            claim["knowledge_base"]
        ),
        "chunk_id: " + yaml_string(claim["chunk_id"]),
        f"version: {claim['version']}",
        "review_status: " + yaml_string(
            claim["review_status"]
        ),
        "exported_at: " + yaml_string(now()),
        "---",
    ]

    statement = (
        f"{claim['subject']} "
        f"{claim['predicate']} "
        f"{claim['value']}"
    )

    body = [
        "# Knowledge Claim",
        "",
        "## Statement",
        "",
        fenced_text(statement),
        "",
        "## Original Evidence",
        "",
        fenced_text(claim["evidence"]),
        "",
        "## Source",
        "",
        fenced_text(claim["source"]),
        "",
        "## Knowledge Index",
        "",
        "[[Knowledge Index]]",
        "",
    ]

    return "\n".join(
        frontmatter + [""] + body
    )


def validate_sources(
    knowledge_base,
    claims,
):

    revisions = list_versions(knowledge_base)

    current = {
        row["source"]: row
        for row in revisions
        if row["state"] == "current"
    }

    for source in sorted({
        claim["source"]
        for claim in claims
    }):

        revision = current.get(source)

        chunks = read_source(
            knowledge_base,
            source,
        )

        if (
            not revision
            or not chunks
            or fingerprint(chunks)
            != revision["fingerprint"]
        ):
            raise RuntimeError(
                f"原始证据已变化或失效: {source}"
            )

        chunk_map = {
            chunk["chunk_id"]: chunk["content"]
            for chunk in chunks
        }

        for claim in claims:

            if claim["source"] != source:
                continue

            if claim["version"] != revision["version"]:
                raise RuntimeError(
                    "知识版本在导出期间发生变化"
                )

            content = chunk_map.get(
                claim["chunk_id"],
                "",
            )

            if claim["evidence"] not in content:
                raise RuntimeError(
                    f"知识证据失效: {claim['id']}"
                )


def render_index(
    knowledge_base,
    claims,
):

    lines = [
        "---",
        "type: knowledge-index",
        "knowledge_base: " + yaml_string(
            knowledge_base
        ),
        f"claim_count: {len(claims)}",
        "---",
        "",
        "# Knowledge Index",
        "",
        "## Knowledge Claims",
        "",
    ]

    for claim in claims:

        lines.append(
            f"- [[claim-{claim['id']}]]"
        )

    return "\n".join(lines) + "\n"


def export_markdown(
    knowledge_base="default",
    output_dir=None,
):

    claims = list_claims(
        knowledge_base=knowledge_base,
        status="approved",
        current_only=True,
    )

    if not claims:
        raise ValueError("没有可导出的已审核知识")

    validate_sources(
        knowledge_base,
        claims,
    )

    if output_dir is None:
        output_dir = WIKI_DIR / "exports" / (
            now().replace(":", "-")
        )

    output = Path(output_dir).resolve()

    # 禁止覆盖已有 Vault 或导出目录
    output.mkdir(
        parents=True,
        exist_ok=False,
    )

    exported = []

    for claim in claims:

        filename = f"claim-{claim['id']}.md"

        path = output / filename

        with path.open(
            "x",
            encoding="utf-8",
        ) as file:

            file.write(render_claim(claim))

        exported.append({
            "claim_id": claim["id"],
            "filename": filename,
            "source": claim["source"],
            "version": claim["version"],
        })

    with (
        output / "Knowledge Index.md"
    ).open("x", encoding="utf-8") as file:

        file.write(
            render_index(
                knowledge_base,
                claims,
            )
        )

    manifest = {
        "format": "universal-knowledge-markdown",
        "schema_version": 1,
        "knowledge_base": knowledge_base,
        "exported_at": now(),
        "claim_count": len(exported),
        "claims": exported,
    }

    with (
        output / "manifest.json"
    ).open("x", encoding="utf-8") as file:

        json.dump(
            manifest,
            file,
            ensure_ascii=False,
            indent=2,
        )

    return {
        "status": "success",
        "knowledge_base": knowledge_base,
        "output_directory": str(output),
        "exported_claims": len(exported),
        "files": len(exported) + 2,
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--knowledge-base",
        default="default",
    )

    parser.add_argument(
        "--output",
        default=None,
    )

    args = parser.parse_args()

    result = export_markdown(
        knowledge_base=args.knowledge_base,
        output_dir=args.output,
    )

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()