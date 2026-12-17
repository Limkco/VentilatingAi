import gzip
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from ventilating_ai.reproducible_sdist import normalize_sdist


def make_archive(path, timestamp, uid, user):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in (("package/", None), ("package/module.py", b"print('stable')\n")):
            info = tarfile.TarInfo(name)
            info.mtime = timestamp
            info.uid = uid
            info.gid = uid + 1
            info.uname = user
            info.gname = user
            if data is None:
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                archive.addfile(info)
            else:
                info.size = len(data)
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(data))
    path.write_bytes(buffer.getvalue())


class ReproducibleSdistTests(unittest.TestCase):
    def test_normalization_makes_archives_identical_across_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.tar.gz"
            second = Path(directory) / "second.tar.gz"
            make_archive(first, 111, 101, "alice")
            make_archive(second, 222, 202, "bob")

            normalize_sdist(first, 1234567890)
            normalize_sdist(second, 1234567890)

            self.assertEqual(first.read_bytes(), second.read_bytes())
            with tarfile.open(first, "r:gz") as archive:
                module = archive.extractfile("package/module.py")
                self.assertEqual(b"print('stable')\n", module.read())
                self.assertTrue(all(member.uid == 0 and member.gid == 0 for member in archive.getmembers()))
                self.assertTrue(all(member.mtime == 1234567890 for member in archive.getmembers()))

    def test_rejects_unsafe_or_non_archive_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "unsafe.tar.gz"
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
                info = tarfile.TarInfo("../escape")
                info.size = 1
                archive.addfile(info, io.BytesIO(b"x"))
            path.write_bytes(buffer.getvalue())
            with self.assertRaisesRegex(ValueError, "unsafe archive path"):
                normalize_sdist(path, 0)
            with self.assertRaisesRegex(ValueError, "nonnegative"):
                normalize_sdist(path, -1)


if __name__ == "__main__":
    unittest.main()
