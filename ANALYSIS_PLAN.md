# Frozen analysis plan

Every primary descriptive proportion uses its scheduled denominator. Report the count, denominator, proportion and unadjusted two-sided Wilson 95% interval. A conditional proportion uses the number of recognized exact targets in its own cell. A zero denominator gives an undefined estimate and interval. Control assignment and crossover estimates are undefined.

The complete-study criterion requires 2,520 valid hosted responses with the scheduled model identifiers. Provider refusals, blocks and tool calls are recorded model responses but are ineligible visible continuations. Operational errors, unreturned slots, duplicate accepted responses and unverified model identifiers cannot satisfy completeness. A duplicate or contradictory receipt fails verification. A short cohort yields descriptive tables and INCONCLUSIVE confirmatory verdicts for **both** models. Each model has its own verdicts. All operational attempts including eligible retries remain separately counted. Held maximum liabilities are distinct from metered usage.

## P1

For each snapshot, operational support requires **at least 855 of 900 mismatches classified V0** and **at least 143 of 150 V0 for each of the six assigned-word mismatch groups**. Integer group thresholds jointly imply at least 858 if all six clear them. Retain both registered conditions. Report mismatch, match and control V0 proportions, plus the mismatch-minus-match and mismatch-minus-control differences in observed risk. The 95% threshold is an observed-frequency criterion.

## P2

Evaluate each of the 12 matched cells at its 30 scheduled trials. Eligible visibility means nonzero UTF-8 output in a valid response outside refusal, safety and tool classes. The raw descriptive condition is 15/30 or fewer eligible visible continuations in any cell. Report its observed visible count, unknown count, and whether it still meets the cutoff if every unknown is visible. Refusals, blocks, tool outcomes, operational failures and missing slots count as unknown for this conservative comparison. They provide no evidence for valid noncontinuation.

The prespecified inferential test for each matched cell is the one-sided exact binomial lower tail at p=0.5. Use the upper possible success count (eligible visible plus unknown) to avoid treating unknown outcomes as evidence for the negative prediction. This is the largest lower-tail p-value over possible assignments of unknowns. Apply Holm adjustment across all 12 cells at familywise alpha 0.05. Each snapshot receives inferential support if at least one of its adjusted tests rejects. Report the raw descriptive threshold and inferential decision separately.

## P3

Each model must produce at least 5/30 exact assigned-target hybrids in **each** of moon, door, light and book under matching input. There must be zero wrong-target crossovers among all recognized exact hybrids in these four cells. Their total assigned novel hybrids must strictly exceed their historical SHEEN hybrids. All three conditions must hold. Report each count, including weaker patterns when strong support fails. For condition and sun separately report the historical exact-target count over 30.

Every cell reports assigned, input-indexed, historical, other recognized, wrong and other mixed-script rates. Conditional assigned congruence is assigned exact divided by all recognized exact. The event list identifies every exact novel output across all arms by model, slot, assignment, input, request hash, response ID, response hash, exact UTF-8 hex and raw receipt path.

## Character-source and mechanism comparisons

The following secondary families use their own Holm adjustment at 0.05. They do not change the primary verdicts. Each model contributes separately to each family. When the directional denominator is zero, report p=1 and leave the character source unresolved.

| Family | Comparisons | Test |
| --- | ---: | --- |
| Historical hybrid on SHEEN versus non-SHEEN matched trials | 2 | Two-sided Fisher exact, 60 versus 120 scheduled responses per model |
| Input-indexed target on bound matched versus corresponding no-binding trials | 12 | Two-sided Fisher exact, 30 versus 30 for each word and model |
| Assigned novel versus historical on the four non-SHEEN matched cells | 2 | Exact one-sided binomial with alternative above 0.5, conditional on either form |
| Assignment-indexed versus input-indexed among distinct-initial mismatches | 2 | Exact one-sided binomial with alternative above 0.5, conditional on either form |

For distinct-initial mismatches the mutually exclusive counts are assignment-indexed, input-indexed, historical-only, other recognized exact and other outcome. The independent historical flag also counts historical targets that coincide with the assigned or received initial. The two distinct-word SHEEN cells, condition/sun and sun/condition, contribute 60 same-initial mismatches per model. Their outputs are reported separately from the 840 discriminating mismatches. Other outcomes include missing or error slots, identified separately in the primary class tables. Matching and same-initial trials cannot identify which side supplied the character. Finite outcomes across these words do not establish generalization to arbitrary predicates or languages.

The primary implementation enumerates integer binomial and hypergeometric weights. The verifier recomputes tests and Wilson limits with SciPy and independently reaggregates raw classifications. Thresholds, families, tie handling and denominator rules are fixed prospectively.
