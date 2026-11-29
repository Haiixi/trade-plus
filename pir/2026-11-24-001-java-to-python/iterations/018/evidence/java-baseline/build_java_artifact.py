"""Build a traceable Java baseline artifact from the frozen source revision.

Run from the repository root:
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/build_java_artifact.py [--online]

Asserts that Java sources, POM files and main resources are identical between
the clean baseline revision, HEAD and the working tree, then builds the Spring
Boot jar from a ``git archive`` export of the baseline revision inside a fresh
temporary directory (never inside the working tree). The result is recorded in
``java-artifact.json`` together with the class-level digest used to compare
against the legacy ``tradepulse-bootstrap/target`` jar that earlier rounds
used, and the jar is cached under ``/tmp/pir18-java-baseline/``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/root/workspace/projects/trade-pulse")
BASELINE_REVISION = "8e84954aba4c6ad494aefc87c6c8448e21fc0dfb"
OUT_DIR = Path(__file__).resolve().parent
ARTIFACT_JSON = OUT_DIR / "java-artifact.json"
CACHE_ROOT = Path("/tmp/pir18-java-baseline")
LEGACY_JAR = ROOT / "tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
DIFF_PATHS = ["*.java", "pom.xml", "*/pom.xml", "tradepulse-bootstrap/src/main/resources"]
MIGRATION_DIR = ROOT / "tradepulse-bootstrap/src/main/resources/db/migration"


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
    ansi_re = __import__("re").compile(r"\x1b\[[0-9;]*m")
    return ansi_re.sub("", line)


def classes_digest(jar: Path) -> str:
    """SHA-256 over sorted BOOT-INF/classes/ entries as name + NUL + bytes."""
    digest = hashlib.sha256()
    with zipfile.ZipFile(jar) as archive:
        entries = sorted(
            (info for info in archive.infolist()
             if not info.is_dir() and info.filename.startswith("BOOT-INF/classes/")),
            key=lambda info: info.filename,
        )
        for info in entries:
            digest.update(info.filename.encode("utf-8"))
            digest.update(b"\x00")
            digest.update(archive.read(info))
    return digest.hexdigest()


def jar_migrations(jar: Path) -> dict[str, bytes]:
    prefix = "BOOT-INF/classes/db/migration/"
    with zipfile.ZipFile(jar) as archive:
        return {
            name[len(prefix):]: archive.read(name)
            for name in archive.namelist()
            if name.startswith(prefix) and name.endswith(".sql")
        }


def repo_migrations() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(MIGRATION_DIR.glob("*.sql"))}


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
    args = parser.parse_args()

    checks = {
        "baseline_vs_head_clean": git_diff_quiet(BASELINE_REVISION, "HEAD"),
        "baseline_vs_worktree_clean": git_diff_quiet(BASELINE_REVISION, None),
    }
    if not all(checks.values()):
        print(f"baseline consistency check failed: {checks}", file=sys.stderr)
        return 1

    build_dir = Path(tempfile.mkdtemp(prefix="pir18-build-"))
    try:
        jar, tree_digest = build_jar(args.online, build_dir)
        jar_sha = hashlib.sha256(jar.read_bytes()).hexdigest()
        jar_size = jar.stat().st_size
        digest = classes_digest(jar)
        migrations = jar_migrations(jar)
        repo_migration_bytes = repo_migrations()
        migrations_equal = (
            set(migrations) == set(repo_migration_bytes)
            and all(migrations[key] == repo_migration_bytes[key] for key in migrations)
        )
        cache_dir = CACHE_ROOT / tree_digest[:12]
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached_jar = cache_dir / "tradepulse-bootstrap-baseline.jar"
        if cached_jar.is_file() and hashlib.sha256(cached_jar.read_bytes()).hexdigest() == jar_sha:
            reuse = True
        else:
            shutil.copyfile(jar, cached_jar)
            cached_jar.chmod(0o644)
            reuse = False
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)

    legacy_digest = classes_digest(LEGACY_JAR)
    legacy_migrations = jar_migrations(LEGACY_JAR)
    legacy_equal = (
        set(legacy_migrations) == set(repo_migration_bytes)
        and all(legacy_migrations[key] == repo_migration_bytes[key] for key in legacy_migrations)
    )

    artifact = {
        "schema": "pir18-java-artifact/1",
        "source_revision": BASELINE_REVISION,
        "source_tree_digest": tree_digest,
        "java_version": first_line(capture(["java", "-version"])),
        "maven_version": first_line(capture(["mvn", "-v"])),
        "build_mode": "online" if args.online else "offline",
        "build_command": "mvn -q -f <git-archive-extract>/pom.xml -DskipTests package"
        + ("" if args.online else " (with -o)"),
        "jar_sha256": jar_sha,
        "jar_size": jar_size,
        "classes_digest": digest,
        "migrations_in_jar": len(migrations),
        "migrations_match_repo": migrations_equal,
        "legacy_target_jar": {
            "path": str(LEGACY_JAR.relative_to(ROOT)),
            "sha256": hashlib.sha256(LEGACY_JAR.read_bytes()).hexdigest(),
            "mtime": datetime.fromtimestamp(
                LEGACY_JAR.stat().st_mtime, tz=timezone.utc
            ).isoformat(),
            "classes_digest": legacy_digest,
            "classes_equal": legacy_digest == digest,
            "migrations_match_repo": legacy_equal,
        },
        "jar_path": str(cached_jar),
        "cache_reused": reuse,
        "baseline_checks": checks,
        "built_at": datetime.now(timezone.utc).isoformat(),
    }
    ARTIFACT_JSON.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(artifact, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
