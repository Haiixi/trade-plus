"""Build a traceable Java baseline artifact from the frozen source revision.

Run from any checkout root (paths derive from this file's location):
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/build_java_artifact.py \
    [--online] [--no-reuse]

Asserts that Java sources, POM files and main resources are identical between
the clean baseline revision, HEAD and the working tree, then builds the Spring
Boot jar from a ``git archive`` export of the baseline revision inside a fresh
temporary directory (never inside the working tree). The archive stream digest
must equal the round 18 recorded digest and the jar's 28 migrations must match
the repository byte for byte; otherwise the build fails.

Round 19 changes versus the round 18 version:

- the workspace root is derived from this file's location, not hardcoded;
- the legacy ``tradepulse-bootstrap/target`` jar is OPTIONAL: present, it is
  compared and recorded as before; absent, the artifact records
  ``legacy_target_jar.status = "absent"``, prints a standalone limitation
  line ("cannot be compared with the historical artifact") and still succeeds;
- the built jar's ``classes_digest`` is recorded together with an honest
  equality flag against the round 18 digest (different machines or compilers
  may produce different class bytes - that is recorded, not failed);
- the jar cache lives under the user's temp directory
  (``<tempdir>/pir19-java-baseline-<user>/``), never inside the repository.
  When a valid cached jar exists it is re-verified (28 migrations byte-equal)
  and reused without re-running Maven; ``--no-reuse`` forces a fresh build.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent
ROOT = OUT_DIR.parents[5]
if str(OUT_DIR) not in sys.path:
    sys.path.insert(0, str(OUT_DIR))

# The fixed baseline identity lives in ONE place (baseline_common) shared
# with run_java_baseline.load_artifact, so the build and the replay can never
# disagree about what an accepted artifact is.
from baseline_common import (  # noqa: E402
    BASELINE_REVISION,
    EXPECTED_MIGRATIONS,
    EXPECTED_TREE_DIGEST,
    jar_classes_digest,
    jar_migrations,
    migrations_match_repo,
    repo_migrations,
)

ROUND18_CLASSES_DIGEST = "a01661ae70aa8b122428f30f458b278cca652508af11f09aa3250087a9f8efb9"
ARTIFACT_JSON = OUT_DIR / "java-artifact.json"
CACHE_ROOT = Path(tempfile.gettempdir()) / f"pir19-java-baseline-{getpass.getuser()}"
LEGACY_JAR = ROOT / "tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
DIFF_PATHS = ["*.java", "pom.xml", "*/pom.xml", "tradepulse-bootstrap/src/main/resources"]


def git_diff_quiet(from_rev: str, to_rev: str | None) -> bool:
    """True when the baseline-vs-target diff for the frozen paths is empty."""
    cmd = ["git", "-C", str(ROOT), "diff", "--quiet", from_rev]
    if to_rev is not None:
        cmd.append(to_rev)
    cmd.extend(["--", *DIFF_PATHS])
    return subprocess.run(cmd, capture_output=True).returncode == 0


def git_archive(revision: str, target_tar: Path) -> str:
    """Stream ``git archive`` into target_tar and return the stream digest."""
    digest = hashlib.sha256()
    with open(target_tar, "wb") as handle:
        proc = subprocess.Popen(
            ["git", "-C", str(ROOT), "archive", revision],
            stdout=subprocess.PIPE,
        )
        assert proc.stdout is not None
        while chunk := proc.stdout.read(1 << 20):
            digest.update(chunk)
            handle.write(chunk)
        if proc.wait() != 0:
            raise RuntimeError(f"git archive failed rc={proc.returncode}")
    return digest.hexdigest()


def capture(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"command failed rc={proc.returncode}: {' '.join(cmd)}\n{proc.stdout}")
    return proc.stdout.strip()


def first_line(text: str) -> str:
    line = text.splitlines()[0].strip() if text.strip() else ""
    ansi_re = re.compile(r"\x1b\[[0-9;]*m")
    return ansi_re.sub("", line)


# classes_digest / jar_migrations / repo_migrations / migrations_match_repo
# are imported from baseline_common (the shared identity definition).


def verify_cached_jar(cached_jar: Path, repo_migration_bytes: dict[str, bytes]) -> str | None:
    """Re-verify a cached jar cheaply; returns its classes digest when valid."""
    try:
        digest = jar_classes_digest(cached_jar)
        if not migrations_match_repo(jar_migrations(cached_jar), repo_migration_bytes):
            return None
        return digest
    except Exception:  # noqa: BLE001 - any unreadable cache falls back to a fresh build
        return None


def build_jar(online: bool, build_dir: Path) -> tuple[Path, str]:
    tar_path = build_dir / "source.tar"
    tree_digest = git_archive(BASELINE_REVISION, tar_path)
    extract_dir = build_dir / "src"
    extract_dir.mkdir()
    subprocess.run(["tar", "-xf", str(tar_path), "-C", str(extract_dir)], check=True)
    mode = "online" if online else "offline"
    cmd = ["mvn"]
    if not online:
        cmd.append("-o")
    cmd += ["-q", "-f", str(extract_dir / "pom.xml"), "-DskipTests", "package"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout)[-2000:]
        raise RuntimeError(f"mvn package rc={proc.returncode} mode={mode}\n{detail}")
    jar = extract_dir / "tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
    if not jar.is_file():
        raise RuntimeError("built jar not found under target/")
    return jar, tree_digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="run Maven without -o")
    parser.add_argument("--no-reuse", action="store_true",
                        help="always rebuild with Maven even when the cache holds a valid jar")
    args = parser.parse_args()

    checks = {
        "baseline_vs_head_clean": git_diff_quiet(BASELINE_REVISION, "HEAD"),
        "baseline_vs_worktree_clean": git_diff_quiet(BASELINE_REVISION, None),
    }
    if not all(checks.values()):
        print(f"baseline consistency check failed: {checks}", file=sys.stderr)
        return 1

    repo_migration_bytes = repo_migrations()
    if len(repo_migration_bytes) != EXPECTED_MIGRATIONS:
        print(f"repository holds {len(repo_migration_bytes)} migrations, expected "
              f"{EXPECTED_MIGRATIONS}", file=sys.stderr)
        return 1

    cache_dir = None
    cached_jar = None
    cached_digest = None
    if not args.no_reuse:
        tree_probe = Path(tempfile.mkdtemp(prefix="pir19-tree-probe-"))
        try:
            probe_tar = tree_probe / "source.tar"
            probe_digest = git_archive(BASELINE_REVISION, probe_tar)
            if probe_digest != EXPECTED_TREE_DIGEST:
                print(f"git archive stream digest {probe_digest} != expected "
                      f"{EXPECTED_TREE_DIGEST}", file=sys.stderr)
                return 1
            cache_dir = CACHE_ROOT / probe_digest[:12]
            cached_jar = cache_dir / "tradepulse-bootstrap-baseline.jar"
            if cached_jar.is_file():
                cached_digest = verify_cached_jar(cached_jar, repo_migration_bytes)
        finally:
            shutil.rmtree(tree_probe, ignore_errors=True)

    limitation: str | None = None
    if cached_digest is not None:
        assert cached_jar is not None and cache_dir is not None
        jar = cached_jar
        jar_sha = hashlib.sha256(jar.read_bytes()).hexdigest()
        jar_size = jar.stat().st_size
        digest = cached_digest
        reuse = True
        built_from_archive = False
    else:
        build_dir = Path(tempfile.mkdtemp(prefix="pir19-build-"))
        try:
            jar, tree_digest = build_jar(args.online, build_dir)
            if tree_digest != EXPECTED_TREE_DIGEST:
                print(f"git archive stream digest {tree_digest} != expected "
                      f"{EXPECTED_TREE_DIGEST}", file=sys.stderr)
                return 1
            jar_sha = hashlib.sha256(jar.read_bytes()).hexdigest()
            jar_size = jar.stat().st_size
            digest = jar_classes_digest(jar)
            migrations = jar_migrations(jar)
            migrations_equal = migrations_match_repo(migrations, repo_migration_bytes)
            if not migrations_equal:
                print("jar migrations do not match the repository byte for byte",
                      file=sys.stderr)
                return 1
            if cache_dir is None:
                # The cache key was not computed on the --no-reuse path; derive
                # it from the digest we just verified.
                cache_dir = CACHE_ROOT / tree_digest[:12]
            cache_dir.mkdir(parents=True, exist_ok=True)
            cached_target = cache_dir / "tradepulse-bootstrap-baseline.jar"
            if cached_target.is_file() and hashlib.sha256(
                    cached_target.read_bytes()).hexdigest() == jar_sha:
                reuse = True
            else:
                shutil.copyfile(jar, cached_target)
                cached_target.chmod(0o644)
                reuse = False
            jar = cached_target
            built_from_archive = True
        finally:
            shutil.rmtree(build_dir, ignore_errors=True)

    legacy_block: dict = {"status": "compared"}
    if LEGACY_JAR.is_file():
        legacy_digest = jar_classes_digest(LEGACY_JAR)
        legacy_migrations = jar_migrations(LEGACY_JAR)
        legacy_equal = migrations_match_repo(legacy_migrations, repo_migration_bytes)
        legacy_block = {
            "status": "compared",
            "path": str(LEGACY_JAR.relative_to(ROOT)),
            "sha256": hashlib.sha256(LEGACY_JAR.read_bytes()).hexdigest(),
            "mtime": datetime.fromtimestamp(
                LEGACY_JAR.stat().st_mtime, tz=timezone.utc
            ).isoformat(),
            "classes_digest": legacy_digest,
            "classes_equal": legacy_digest == digest,
            "migrations_match_repo": legacy_equal,
        }
    else:
        legacy_block = {
            "status": "absent",
            "path": str(LEGACY_JAR.relative_to(ROOT)),
        }
        limitation = (
            "LIMITATION: no legacy sender artifact at "
            f"{LEGACY_JAR.relative_to(ROOT)}; the built jar cannot be compared "
            "with the historical target artifact on this machine (identity "
            "rests on source_revision, the git archive stream digest, the "
            "byte-identical migrations and the recorded classes_digest)."
        )

    artifact = {
        "schema": "pir19-java-artifact/1",
        "workspace_root": str(ROOT),
        "source_revision": BASELINE_REVISION,
        "expected_source_tree_digest": EXPECTED_TREE_DIGEST,
        "source_tree_digest": EXPECTED_TREE_DIGEST,
        "java_version": first_line(capture(["java", "-version"])),
        "maven_version": first_line(capture(["mvn", "-v"])),
        "build_mode": "online" if args.online else "offline",
        "built_from_git_archive": built_from_archive,
        "build_command": (
            "mvn -q -f <git-archive-extract>/pom.xml -DskipTests package"
            + ("" if args.online else " (with -o)")
            if built_from_archive
            else "jar re-used from the local cache and re-verified "
                 "(28 migrations byte-equal; --no-reuse forces a fresh build)"),
        "jar_sha256": jar_sha,
        "jar_size": jar_size,
        "classes_digest": digest,
        "classes_digest_matches_round18": digest == ROUND18_CLASSES_DIGEST,
        "classes_digest_round18_reference": ROUND18_CLASSES_DIGEST,
        "migrations_in_jar": EXPECTED_MIGRATIONS,
        "migrations_match_repo": True,
        "legacy_target_jar": legacy_block,
        "jar_path": str(jar),
        "cache_reused": reuse,
        "baseline_checks": checks,
        "limitations": [limitation] if limitation else [],
        "built_at": datetime.now(timezone.utc).isoformat(),
    }
    ARTIFACT_JSON.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    if limitation:
        print(limitation)
    print(json.dumps(artifact, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
