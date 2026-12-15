# Evidence annotation guide (V1.2 pilot schema)

## Purpose and boundary

This guide supports the future claim-level evidence evaluation (P1-04). The current 10 records in `pilot.json` are a **single-author synthetic schema pilot** based on the fictional Markdown corpus already shipped with UKP. They only test whether the fields can represent the cases. They are not real customer data, MIRACL judgments, blind review, double annotation, or an IAA measurement.

## Unit of annotation

- A case is one user question and one frozen corpus version.
- `claims[]` contains atomic factual propositions needed to answer the question or propositions explicitly tested as false/unsupported. Each claim has a stable `claim_id`, text, type and adjudicated `gold_label`.
- `evidence[]` contains exact source spans. `docid` is the stable source identifier/path, `span` is a verbatim substring, `relation` is support/refute/insufficient, and `claim_id` links it to one atomic claim. Multiple evidence rows may support one claim; multi-hop answers may require evidence from multiple documents.
- `answerable_in_corpus=false` means the frozen corpus does not contain enough authoritative evidence to answer the requested fact. It does not mean the answer is false.
- `conflict_pair` is populated only when two propositions conflict for the same entity, scope and validity interval. Similar-looking model variants with different specifications are not a conflict.
- `temporal_validity` records source dates and validity interval when stated. Do not infer dates from file modification time.

## Label definitions

- `supported`: the cited span(s) directly support the claim within its stated entity, scope and time.
- `refuted`: authoritative evidence contradicts the claim.
- `insufficient`: the source is related but does not establish or refute the claim, or required evidence is absent.
- `mixed`: case-level annotation summary when a response contains supported and unsupported/refuted claims. This is an annotation summary, not a claim label.

Use exact source spans. Do not paraphrase the span field. If several spans are required, create several evidence rows. A source may be insufficient for one claim and supportive for another.

## Double annotation and adjudication

For the production enterprise dataset, two annotators independently annotate every case before seeing model output or each other's labels. They record `annotator_id`, `round`, label, confidence and notes. Annotators must not see retrieval rankings, generated answers or model confidence during the first pass.

1. Freeze the corpus version, question and source inventory before annotation.
2. Annotator A and B independently label answerability, atomic claims, claim labels, evidence spans, conflict pairs and temporal validity.
3. Compare claim alignment and labels. Report raw agreement and Cohen's kappa for supported/refuted/insufficient labels on aligned claim units.
4. Unmatched claims or evidence, label disagreements, answerability disagreements and conflict/temporal disagreements are adjudicated by a third reviewer. Preserve both original annotations and the adjudication record.
5. Do not delete difficult cases to improve agreement. Record exclusions with reason before model evaluation.

Cohen's kappa is `κ = (p_o - p_e) / (1 - p_e)`, where `p_o` is observed agreement and `p_e` is chance agreement from annotator label marginals. Report `N`, raw agreement, each annotator's label distribution and κ. If `p_e=1`, report κ as undefined. For very small pilot samples, do not interpret κ as a stable reliability estimate.

## Future metric denominators

- Gold supported-claim denominator: number of adjudicated claims whose `gold_label` is `supported`.
- Claim Precision: generated factual claims supported by adjudicated evidence divided by all generated factual claims.
- Claim Recall: gold supported claims correctly expressed and supported in the generated answer divided by all gold supported claims.
- Unsupported Claim Rate: generated factual claims labelled refuted/insufficient or with no supporting evidence divided by all generated factual claims.
- Correct Refusal: correct refusal on unanswerable cases divided by all adjudicated unanswerable cases.
- False Refusal: refusal on answerable cases divided by all adjudicated answerable cases.

P1-04 must freeze semantic claim matching and evidence-entailment criteria, calibrate any model judge against human adjudication, and report human audit results. Citation-ID validity alone is not claim support.
