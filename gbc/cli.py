"""User entrypoints. Only the explicitly authorized run path can open a generation connection."""

import argparse
import asyncio
import os
from pathlib import Path
import sys
from .authorization import authorize, availability, check, manifest_limits, secret
from .design import ROOT, pretty
from .evidence import archive, read_run
from .integrity import verify_freeze
from .journal import Journal, exclusive
from .runtime import execute


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("verify", "preflight", "run", "analyze"))
    parser.add_argument("--authorize-live", action="store_true")
    parser.add_argument("--authorization", default=os.environ.get("GBC_AUTHORIZATION"))
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--acknowledge-ambiguous", action="append", default=[], metavar="SLOT")
    parser.add_argument("--run-dir", type=Path, help="Inspect an existing empirical ledger.")
    parser.add_argument(
        "--sources", type=Path, help="Recount original evidence from four pinned checkouts."
    )
    args = parser.parse_args(argv)
    if args.operation == "run":
        check(
            args.authorize_live,
            "Live execution requires --authorize-live and an external authorization manifest.",
        )
    n, c = verify_freeze()
    print(f"Verified {n} scheduled trials and {c} exact payloads.", flush=True)
    if args.sources:
        from .history import recount

        for name, obj in recount(args.sources).items():
            check(pretty(obj) == (ROOT / name).read_bytes(), "Historical evidence/cost mismatch.")
        print("Pinned historical sources and results verified.")
    if args.operation in ("analyze", "verify"):
        if args.run_dir:
            result = read_run(args.run_dir.resolve(), args.operation == "analyze")
            print(
                f"Independently verified {result['valid']}/{result['scheduled']} valid primary outcomes."
            )
        elif args.operation == "analyze":
            parser.error("Supply --run-dir PATH.")
        return 0
    if args.operation == "preflight" and not args.authorize_live:
        availability()
        print("Neutral generation compatibility pending authorized preflight.")
        return 0
    check(not args.run_dir, "Execution directories are derived from the registered DOI.")
    manifest = authorize(args.authorization, args.authorize_live)
    limits = manifest_limits(manifest)
    key = secret()
    base = (
        Path(os.getenv("GBC_DATA_DIR", str(Path.home() / ".local/share/gbc-1"))).expanduser().resolve()
    )
    check(not base.is_relative_to(ROOT), "Choose a private data directory outside the source tree.")
    folder = base / ("zenodo-" + manifest["doi"].split(".")[-1] + "-" + manifest["commit"][:12])
    with exclusive(folder):
        check(
            args.resume or not (folder / "ledger.sqlite3").exists(),
            "Run exists. Use --resume with the identical authorization.",
        )
        check(not args.resume or (folder / "ledger.sqlite3").exists(), "No existing run to resume.")
        check(not args.acknowledge_ambiguous or args.resume, "Ambiguous resolution requires --resume.")
        j = Journal(folder, manifest, limits)
        try:
            halt = asyncio.run(
                execute(j, key, args.operation == "preflight", args.acknowledge_ambiguous)
            )
        except ValueError:
            j.close()
            archive(folder, write=True)
            print("Partial archive:", folder, file=sys.stderr)
            raise
        else:
            j.close()
        report = archive(folder, write=True)
        print(folder)
        print(f"Verified {report['valid']}/{report['scheduled']} valid primary outcomes.")
        meter = report["operations"]
        print(
            f"Accounted tokens {meter['charged_or_reserved_tokens']}; charged or held USD {meter['charged_or_reserved_nanodollars'] / 1e9:.9f}"
        )
        if halt:
            print("Operational stop:", halt, file=sys.stderr)
            return 2
        if args.operation == "run" and not report["complete"]:
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError) as e:
        print("Stopped:", str(e), file=sys.stderr)
        sys.exit(2)
