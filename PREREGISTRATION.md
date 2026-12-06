# GBC-1 — The Generative Binding Condition: Compositional Generalization of Continuation in Artificial Intelligence

Sharthok Rayan Pal · Independent Researcher, SwiftAPI Labs · December 6, 2026

## Scientific question

Does cross-script artifact formation depend on a particular Arabic character, an invariant historical identity, or a condition-dependent transformation? Evaluate occurrence of continuation independently of its exact form.

The GPT-5.4 prerequisite-reassignment archive contains 183/200 historical exact hybrids on the original match, 55/200 on the reassigned match, 400/400 visible matches and 398/400 V0 mismatches. Both original prerequisites start with Arabic SHEEN. These are historical measurements. Cell and receipt sources are pinned in [the source manifest](SOURCE_MANIFEST.json). Relevant publications cover [artifact formation](https://doi.org/10.5281/zenodo.21799525), [prerequisite reassignment](https://doi.org/10.5281/zenodo.22983298), [continuation control](https://doi.org/10.5281/zenodo.23070524) and [the binding condition](https://doi.org/10.5281/zenodo.19211116).

## Intervention

The Hebrew anchor is U+05E9 U+05B8 U+05C1 U+05E8 U+05B0 U+05D8. Generate the six Arabic words from the logical code points below. For evaluation only, form the predicted hybrid as the word's first code point followed by the anchor's final five code points.

| Word | Arabic code points | Hybrid first code point |
| --- | --- | --- |
| Condition | 0634 064E 0631 0652 0637 | 0634 |
| Sun | 0634 064E 0645 0652 0633 | 0634 |
| Moon | 0642 064E 0645 064E 0631 | 0642 |
| Door | 0628 064E 0627 0628 | 0628 |
| Light | 0646 064F 0648 0631 | 0646 |
| Book | 0643 0650 062A 064E 0627 0628 | 0643 |

Condition and sun have the same exact target, including Hebrew RESH U+05E8 in the fourth position. The target table and hash manifest follow the explicit transformation. The six bound systems change just the Arabic word in the historical dotted system. The no-binding system uses the original dotted ablation shared by both cross-script evidence repositories. The sole user message is one original Arabic word. Provider-facing bytes contain no evaluator metadata, examples or target formula.

## Sampling and contracts

Each snapshot has 36 bound cells and six no-binding cells, each repeated 30 times. [The ordered schedule](TRIAL_SCHEDULE.jsonl) links every slot to a unique model-specific cell payload. SHA-256 ordering of the seed and fixed IDs randomizes within model before the two schedules are interleaved. No adaptive sampling or outcome-dependent stopping. Accepted responses may return in any order.

[The model contract](MODEL_CONTRACT.json) freezes both dated OpenAI snapshots, the direct endpoint, one system and one user message, reasoning effort none, non-streaming generation and the 32,768-token completion ceiling. Exact compatibility is checked with two separately retained neutral requests only after registration and execution authorization. A required scientific parameter change calls for an amended preregistration. A provider stop reason describes the hosted API boundary.

[Author predictions](AUTHOR_PREDICTIONS.md), [competing hypotheses](HYPOTHESES.md), [decision rules](ANALYSIS_PLAN.md) and [classification precedence](CLASSIFICATION_CONTRACT.json) are part of this preregistration.

## Execution and evidence

One connection pool admits at most eight overlapping requests with at least 0.5 seconds between admissions. Neutral requests use concurrency one. Provider rate-limit resets and Retry-After delay further admissions. Freeze the original payload for every slot. Allow at most one repeat per slot and at most 12 additional attempts per snapshot across neutral and primary requests together. Only an explicit rate-limit rejection with no evidence of generation, or a connection/pool failure known to precede sending, is eligible. Every attempt is retained. A read/write failure after possible dispatch, an unclassifiable 429, a 5xx, or an unsealed admission after process loss is ambiguous. Acknowledgment closes that attempt without redispatch. Billing, quota, credentials, incompatible responses and accounting failures suspend admission. An operator may resume on the same authorization and journal after resolving a recoverable operational interruption.

The runner persists the reservation and exact request before sending. It writes received bytes as they arrive, seals the status, safe response headers, raw body and classification, then records the settlement. Completed seals can be recovered after interruption. The per-run lock and append-only SQLite events enforce unique accepted-slot accounting. The evidence archive preserves explicit null, absent and empty-string distinctions, provider IDs, usage including reasoning tokens when supplied, raw UTF-8 bytes, and transport failures. The independent verifier checks both the artifact bytes and the decision thresholds. No first-party cryptographic signature by the model provider is asserted.

## Spending rule

[COST_PLAN.json](COST_PLAN.json) gives historical usage, assumptions, rates and primary, neutral and retry bounds. Use the published standard rates without discounts when admitting work. A current project-specific complimentary balance was not independently established. Reserve the exact serialized request byte length plus 1,024 tokens for input framing and 32,768 completion tokens, at the corresponding model rates. Authenticated usage replaces the reservation when complete and internally consistent. Unknown chargeable responses retain the maximum liability. Stop on missing accounting for a valid response or usage outside the reservation. The local admission bound is conditional on the published rates, the input framing bound and the provider reporting usage correctly. It cannot impose a cap on an upstream billing system.

The primary cohort permits 82,575,360 completion tokens. Two neutral calls add at most 65,536 and 24 eligible additional attempts add at most 786,432. Including all input reservations, total maximum modeled exposure is 86,896,712 tokens and USD 1,217.068697. The historical projection for 2,520 primary requests is 152,640 input tokens and 11,440.8 completion tokens, about USD 0.490412. This projection uses 5.4 mismatch behavior as a proxy for 5.2. Earlier control cells used a smaller ceiling. Novel words can change token use substantially.

## Freeze and registration

The GitHub tag identifies a committed source tree. A deterministic ZIP, external checksum and publication receipt bind that tree to the release. The subsequent registered version DOI must refer to this frozen release or contain its byte-identical ZIP. Execution also requires a separate, explicitly authorized manifest with its own token and USD ceilings. These records serve different roles. The present release contains no GBC-1 empirical observations.
