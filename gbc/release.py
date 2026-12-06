"""Deterministic archive from committed Git blobs. No worktree content enters the ZIP."""

import argparse
from pathlib import Path
import subprocess
import zipfile
from .design import ROOT, REPO, TAG, ZIP, pretty, sha


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def seal():
    names = (
        git("ls-files", "--cached", "--others", "--exclude-standard", "-z")
        .decode()
        .strip("\0")
        .split("\0")
    )
    files = {
        n: sha((ROOT / n).read_bytes())
        for n in sorted(set(names))
        if n not in ("RELEASE_MANIFEST.json", "SHA256SUMS")
    }
    if any((ROOT / n).is_symlink() for n in files):
        raise ValueError("Symlinks cannot enter the freeze.")
    manifest = pretty(
        {
            "tag": TAG,
            "repository": REPO,
            "schema": 1,
            "hash": "SHA-256",
            "files": files,
            "excluded_from_internal_hashes": ["RELEASE_MANIFEST.json", "SHA256SUMS"],
        }
    )
    (ROOT / "RELEASE_MANIFEST.json").write_bytes(manifest)
    sums = files | {"RELEASE_MANIFEST.json": sha(manifest)}
    (ROOT / "SHA256SUMS").write_text(
        "".join(h + "  " + n + "\n" for n, h in sorted(sums.items())), encoding="utf-8"
    )


def package(folder, ref):
    commit = git("rev-parse", "--verify", ref + "^{commit}").decode().strip()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ZIP
    # ZIP_STORED has identical bytes across zlib versions and platforms.
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as z:
        for item in sorted(
            git("ls-tree", "-rz", "--full-tree", commit).rstrip(b"\0").split(b"\0"),
            key=lambda v: v.split(b"\t", 1)[1],
        ):
            meta, name = item.split(b"\t", 1)
            mode, kind, oid = meta.split()
            if kind != b"blob" or mode not in (b"100644", b"100755"):
                raise ValueError("Unexpected tree mode.")
            entry = zipfile.ZipInfo("gbc-1-v1.0.0/" + name.decode(), (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = int(mode, 8) << 16
            z.writestr(entry, git("cat-file", "blob", oid.decode()))
    d = sha(path.read_bytes())
    (folder / "SHA256SUMS.txt").write_text(d + "  " + ZIP + "\n", encoding="utf-8")
    (folder / "PUBLICATION_RECEIPT.json").write_bytes(
        pretty(
            {
                "repository": REPO,
                "tag": TAG,
                "commit": commit,
                "archive": ZIP,
                "archive_bytes": path.stat().st_size,
                "archive_sha256": d,
                "internal_manifest_sha256": sha(git("show", commit + ":RELEASE_MANIFEST.json")),
                "scheduled_trials": 2520,
                "model_specific_cells": 84,
                "live_inference_requests_at_freeze": 0,
            }
        )
    )
    print(commit, d)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--seal", action="store_true")
    p.add_argument("--out", type=Path)
    p.add_argument("--ref", default="HEAD")
    a = p.parse_args()
    if a.seal:
        seal()
    elif a.out:
        package(a.out, a.ref)
    else:
        p.error("Use --seal or --out")
