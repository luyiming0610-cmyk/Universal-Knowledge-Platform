# UKP V1.2.0 — public MIRACL-zh retrieval evidence

Historical run `miracl-zh-v1.2-240x5-frozen-a-p104r2-20261216-01` (16 December 2026 UTC). This archive contains the 1,200 successful query/mode records and the original offline analysis. It is a closed-pool evaluation, not an official MIRACL leaderboard result. No LLM calls were made. The 393-query full-corpus BM25 anchor has not been reproduced.

## Verify without retrieval or models

From the repository root, in the locked Python environment:

```sh
python scripts/verify_miracl_publication.py
python scripts/plot_miracl_publication.py
```

The verifier checks the public file hashes, fixed pool membership, query/mode coverage, original seven retrieval metrics and paired bootstrap intervals, and Mean/P50/P95 from the recorded query latencies. It imports only offline analysis helpers and does not connect to Chroma or download models. The published 12 original run files and eight offline outputs are listed in `publication-manifest.json` alongside the original byte hashes. Exactly three metadata JSON files (`manifest.json`, `run-manifest.json`, `index-selection.json`) are reserialized with absolute local path values redacted. Other original files remain byte-identical. Embedded original hash references and provenance fingerprints in the metadata and offline reports remain historical evidence; for the public copies, use the published hashes in `publication-manifest.json`. The original analysis entry point validates private unredacted metadata; use the public verifier instead.

## Provenance and limitations

- The recorded run used a dirty worktree based on `13baa25ed7656cc35261308dd001320dea1c02fc`. The reviewed code was later archived in `966faa9` and `196f20c184f60411415c23d7e8a637cab779557f` (milestone `v1.2-miracl-p104r2-baseline`); the original historical Git metadata was not rewritten. The public tag is not the exact clean commit of the historical run.
- 55,129 passages: all 15,243 unique officially judged train/dev docids plus 40,000 deterministic background passages, deduplicated. The shared candidate pool includes holdout qrels; this is not an independent full-corpus blind test.
- All 1,200 pairs completed; 1,199 returned 100 unique document IDs and one BM25 query (`518277#0`) returned 77. The shorter list is preserved without padding; it retrieved neither positive qrel for that query. A post-run diagnostic found no matching token between the query and either positive passage (title or body); this is a known lexical matching limitation, not evidence of a corrupted record. Do not use this inspected case as an untouched future holdout.
- Two independent HNSW builds agreed exactly on 9/10 pilot top-100 rankings, with mean overlap 0.999. Both were internally repeatable on the pilot; the formal comparison used a single frozen Index A and an isolated physical runtime copy. The private snapshot, its full P104 diagnostics, model weights and Chroma files are not distributed. Exact re-execution is not guaranteed from this archive alone; metrics and figures can be independently verified from saved rankings.
- The Windows CPU latency excludes warmup and generation, uses single-process concurrency=1, and is machine-specific. The end-to-end rerank increment is not an isolated Cross-Encoder measurement. No historical routing branch counts can be recovered from the recorded results.

## Third-party data

The selected queries, qrels and document identifiers originate from [MIRACL](https://github.com/project-miracl/miracl), [topics and qrels](https://huggingface.co/datasets/miracl/miracl) and [corpus](https://huggingface.co/datasets/miracl/miracl-corpus). See the upstream dataset licenses and the immutable revisions in `manifest.json` and `benchmarks/external/miracl_zh/source-lock.json`. Topics/qrels are distributed under their upstream Apache-2.0 terms. No Wikipedia passage text is redistributed here; the corpus remains subject to applicable Wikipedia CC BY-SA terms. UKP code licensing does not relicense third-party data or models.
