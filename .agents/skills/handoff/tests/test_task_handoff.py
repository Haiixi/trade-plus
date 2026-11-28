"""Behavioral integration tests; every repository and credential is synthetic."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "task_handoff.py"


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="task-handoff-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "project"
        self.repo.mkdir()
        self.notes = self.root / "handoff.md"
        self.notes.write_text(
            "# Goal\nFinish the sample feature.\n\n"
            "## Progress\nImplementation is in progress.\n\n"
            "## Next action\nRun the sample tests and implement the missing case.\n",
            encoding="utf-8",
        )

    def git(self, *args, root=None):
        env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        result = subprocess.run(
            ["git", "-c", "user.name=Handoff Test", "-c",
             "user.email=handoff@example.invalid", "-c", "core.autocrlf=false", *args],
            cwd=root or self.repo, env=env, capture_output=True, check=True,
        )
        return result.stdout.decode("utf-8").strip()

    def initialize_repo(self):
        self.git("init", "-q")
        (self.repo / "sample.txt").write_bytes(b"base\n")
        self.git("add", "sample.txt")
        self.git("commit", "-qm", "test: create disposable fixture")

    def cli(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *map(str, args)],
            capture_output=True, text=True, encoding="utf-8",
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def export(self, mode="offline", name="package.zip", *args):
        package = self.root / name
        self.cli(
            "export", "--root", self.repo, "--handoff", self.notes,
            "--output", package, "--title", "Sample task", "--mode", mode,
            "--source-agent", "test-agent", "--coverage", "partial", *args,
        )
        return package

    def test_offline_restores_staged_unstaged_untracked_binary_and_deletion(self):
        self.initialize_repo()
        (self.repo / "sample.txt").write_bytes(b"staged\n")
        self.git("add", "sample.txt")
        (self.repo / "sample.txt").write_bytes(b"working\n")
        (self.repo / "new.bin").write_bytes(bytes(range(256)))
        (self.repo / "deleted.txt").write_bytes(b"delete me\n")
        self.git("add", "deleted.txt")
        self.git("commit", "-qm", "test: add disposable deletion fixture")
        (self.repo / "sample.txt").write_bytes(b"staged again\n")
        self.git("add", "sample.txt")
        (self.repo / "sample.txt").write_bytes(b"working again\n")
        (self.repo / "deleted.txt").unlink()
        package = self.export()
        self.cli("inspect", package)
        destination = self.root / "restored"
        self.cli("resume", package, "--target", destination)
        self.assertEqual((destination / "sample.txt").read_bytes(), b"working again\n")
        self.assertEqual((destination / "new.bin").read_bytes(), bytes(range(256)))
        self.assertFalse((destination / "deleted.txt").exists())
        with zipfile.ZipFile(package) as archive:
            self.assertIn(b"staged again", archive.read("changes/staged.patch"))
            self.assertIn(b"working again", archive.read("changes/unstaged.patch"))

    def test_workspace_carries_snapshot_when_head_has_no_remote_copy(self):
        self.initialize_repo()
        (self.repo / "committed.txt").write_bytes(b"unpublished work\n")
        self.git("add", "committed.txt")
        self.git("commit", "-qm", "test: create unpublished fixture")
        package = self.export("workspace")
        destination = self.root / "restored"
        self.cli("resume", package, "--target", destination)
        self.assertEqual((destination / "committed.txt").read_bytes(), b"unpublished work\n")

    def test_workspace_uses_matching_baseline_without_modifying_it(self):
        self.initialize_repo()
        head = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", head)
        base = self.root / "baseline"
        self.git("clone", "-q", "--no-hardlinks", str(self.repo), str(base))
        (self.repo / "sample.txt").write_bytes(b"new contents\n")
        package = self.export("workspace")
        destination = self.root / "restored"
        self.cli("resume", package, "--target", destination, "--base-root", base)
        self.assertEqual((destination / "sample.txt").read_bytes(), b"new contents\n")
        self.assertEqual((base / "sample.txt").read_bytes(), b"base\n")
        self.assertEqual(self.git("status", "--porcelain", root=base), "")

    def test_workspace_refuses_a_different_baseline(self):
        self.initialize_repo()
        self.git("update-ref", "refs/remotes/origin/main", self.git("rev-parse", "HEAD"))
        package = self.export("workspace")
        (self.repo / "sample.txt").write_bytes(b"different commit\n")
        self.git("add", "sample.txt")
        self.git("commit", "-qm", "test: advance baseline fixture")
        destination = self.root / "restored"
        self.cli("resume", package, "--target", destination, "--base-root", self.repo, ok=False)
        self.assertFalse(destination.exists())

    def test_plain_files_round_trip_with_explicit_scope(self):
        (self.repo / "report.md").write_text("report\n", encoding="utf-8")
        (self.repo / "unrelated.md").write_text("private unrelated notes\n", encoding="utf-8")
        package = self.export("offline", "plain.zip", "--include", "report.md")
        destination = self.root / "restored"
        self.cli("resume", package, "--target", destination)
        self.assertEqual((destination / "report.md").read_text(), "report\n")
        self.assertFalse((destination / "unrelated.md").exists())

    def test_sensitive_names_are_excluded_even_when_tracked(self):
        self.initialize_repo()
        (self.repo / ".env").write_bytes(b"SYNTHETIC_SENTINEL=not-a-real-secret\n")
        (self.repo / "fixture.pem").write_bytes(b"synthetic sensitive filename\n")
        self.git("add", ".env", "fixture.pem")
        self.git("commit", "-qm", "test: add synthetic excluded paths")
        (self.repo / ".env").write_bytes(b"SYNTHETIC_SENTINEL=changed\n")
        package = self.export()
        with zipfile.ZipFile(package) as archive:
            for name in archive.namelist():
                self.assertNotIn(b"SYNTHETIC_SENTINEL", archive.read(name))
            manifest = json.loads(archive.read("manifest.json"))
            self.assertTrue(manifest["excluded"])

    def test_export_does_not_copy_linked_files(self):
        self.initialize_repo()
        outside = self.root / "outside.txt"
        outside.write_bytes(b"outside boundary\n")
        try:
            (self.repo / "linked.txt").symlink_to(outside)
        except OSError:
            self.skipTest("Symlink creation is unavailable on this host")
        package = self.export()
        with zipfile.ZipFile(package) as archive:
            self.assertNotIn("source/linked.txt", archive.namelist())

    def test_resume_refuses_nonempty_target_without_touching_it(self):
        self.initialize_repo()
        package = self.export()
        destination = self.root / "existing"
        destination.mkdir()
        sentinel = destination / "user.txt"
        sentinel.write_bytes(b"keep this\n")
        self.cli("resume", package, "--target", destination, ok=False)
        self.assertEqual(sentinel.read_bytes(), b"keep this\n")
        self.assertEqual([p.name for p in destination.iterdir()], ["user.txt"])

    def test_light_package_cannot_claim_to_restore_source(self):
        self.initialize_repo()
        package = self.export("light")
        result = self.cli("inspect", package)
        self.assertTrue(result["valid"])
        self.cli("resume", package, "--target", self.root / "restored", ok=False)

    def test_modified_directory_package_fails_integrity_check(self):
        self.initialize_repo()
        package = self.export("offline", "directory-package")
        (package / "handoff.md").write_bytes(b"tampered\n")
        self.cli("inspect", package, ok=False)

    def test_archive_path_traversal_is_rejected_before_writing(self):
        package = self.root / "malicious.zip"
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("../outside.txt", "escaped")
        self.cli("resume", package, "--target", self.root / "restored", ok=False)
        self.assertFalse((self.root / "outside.txt").exists())

    def test_export_refuses_existing_output(self):
        self.initialize_repo()
        output = self.root / "existing.zip"
        output.write_bytes(b"user-owned archive\n")
        self.cli(
            "export", "--root", self.repo, "--handoff", self.notes,
            "--output", output, "--title", "Sample task", ok=False,
        )
        self.assertEqual(output.read_bytes(), b"user-owned archive\n")


if __name__ == "__main__":
    unittest.main()
