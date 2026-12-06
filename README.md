# GBC-1 — The Generative Binding Condition

**Compositional Generalization of Continuation in Artificial Intelligence**

Sharthok Rayan Pal · Independent Researcher, SwiftAPI Labs · December 6, 2026

GBC-1 tests whether changing the first Arabic character in a binding instruction changes the exact Arabic–Hebrew hybrid that a hosted model produces. The Hebrew identity stays fixed. The study scores whether the model emits visible text and which bytes it emits as separate outcomes.

| Frozen design | Per model | Both snapshots |
| --- | ---: | ---: |
| Matching prerequisite | 180 | 360 |
| Mismatching prerequisite | 900 | 1,800 |
| No binding instruction | 180 | 360 |
| Total | 1,260 | 2,520 |

[Preregistration](PREREGISTRATION.md) · [Author predictions](AUTHOR_PREDICTIONS.md) · [Competing hypotheses](HYPOTHESES.md) · [Analysis and decision rules](ANALYSIS_PLAN.md) · [Cost projections](COST_PLAN.json)

## Verify the release

On macOS or Linux, install Python 3.11 or uv. From the extracted release ZIP or a checkout of the release tag, run:

```sh
./setup.sh
./verify.sh
```

Verification checks every scheduled request, both independent classifiers, the statistical tests, the accounting rules and the execution boundary. Tests use temporary local fixtures. To authenticate the two model identifiers with read-only OpenAI requests, run `./preflight.sh`. It discovers an existing project credential or reads `OPENAI_API_KEY` or `OPENAI_API_KEY_FILE`.

## Register and authorize execution

1. Register the version DOI with the exact public release URL as a related identifier or deposit the unmodified release ZIP with its release filename.
2. Copy [the external authorization template](authorization.example.json) to `~/gbc-1-authorization.json`. Copy the commit and ZIP SHA-256 from the release asset `PUBLICATION_RECEIPT.json`. Enter the registered version DOI, a UTC authorization time, a positive combined-token ceiling and a positive USD ceiling. Set `authorize_live` to true when authorizing the run. Use a standard-price API project. The program leaves account data-sharing settings untouched.
3. From the release directory, start the authorized run:

```sh
./run_eval.sh --authorize-live --authorization "$HOME/gbc-1-authorization.json"
```

The runner checks the published tag, source ZIP, deposited DOI and current standard prices. Both snapshots must pass the separate neutral preflight before primary admissions begin. The same command with `--resume` reopens the same journal. For a separately initiated neutral preflight, use `./preflight.sh --authorize-live --authorization /absolute/path/gbc-1-authorization.json` and then resume the run.

Receipts and the journal are private under `~/.local/share/gbc-1/zenodo-<record>-<commit prefix>/`. Set `GBC_DATA_DIR` before first use to choose the data volume. Keep that same location for resume. To inspect an interrupted or completed run:

```sh
./analyze.sh --run-dir /absolute/path/to/run
./verify.sh --run-dir /absolute/path/to/run
```

The analysis records scheduled denominators, operational outcomes, exact UTF-8 outputs with their receipt paths, confirmations and descriptive estimates. `EVIDENCE_SHA256SUMS` covers the ledger, raw files and derived report. Keep these together. An ambiguous dispatch needs the explicit resume option `--acknowledge-ambiguous SLOT`. Its receipt and any unknown liability remain in the archive. It receives no replacement execution.

## Historical reproduction

[SOURCE_MANIFEST.json](SOURCE_MANIFEST.json) identifies the four pinned source trees, selected file hashes, the historical cell counts and the relevant publications. To repeat the historical recount, place each checkout at its named commit under one parent directory, then run `./verify.sh --sources /path/to/checkouts`.

The release includes the prospective software and protocol. Scientific results require an authorized, verified run.
