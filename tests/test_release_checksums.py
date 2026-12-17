import tempfile
import unittest
from pathlib import Path

from ventilating_ai.release_checksums import verify_manifest, write_manifest


class ReleaseChecksumTests(unittest.TestCase):
    def test_manifest_is_sorted_and_detects_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "z.whl").write_bytes(b"wheel payload")
            (root / "a.tar.gz").write_bytes(b"source payload")
            (root / "ignored.txt").write_text("not a release artifact", encoding="utf-8")

            manifest = write_manifest(root)
            self.assertEqual(["a.tar.gz", "z.whl"], verify_manifest(root))
            self.assertEqual(["a.tar.gz", "z.whl"], [
                line.split("  ", 1)[1]
                for line in manifest.read_text(encoding="ascii").splitlines()
            ])

            (root / "z.whl").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                verify_manifest(root)

    def test_manifest_rejects_path_traversal_and_unlisted_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pkg.whl").write_bytes(b"wheel")
            write_manifest(root)
            (root / "extra.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "file list mismatch"):
                verify_manifest(root)
            (root / "SHA256SUMS").write_text("0" * 64 + "  ../pkg.whl\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "invalid or duplicate"):
                verify_manifest(root)

    def test_write_requires_at_least_one_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "no wheel"):
                write_manifest(Path(directory))


if __name__ == "__main__":
    unittest.main()
