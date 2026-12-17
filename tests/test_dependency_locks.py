import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def requirements_lines(path):
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


class DependencyLockTests(unittest.TestCase):
    def test_runtime_input_matches_package_metadata_and_compatibility_file(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        project_section = re.search(r"(?ms)^\[project\]\s*(.*?)(?=^\[|\Z)", pyproject)
        self.assertIsNotNone(project_section)
        dependency_list = re.search(
            r"(?m)^\s*dependencies\s*=\s*\[([^]]*)\]", project_section.group(1)
        )
        self.assertIsNotNone(dependency_list)
        metadata_dependencies = re.findall(r"['\"]([^'\"]+)['\"]", dependency_list.group(1))
        runtime_inputs = requirements_lines(ROOT / "requirements.in")
        self.assertEqual(metadata_dependencies, runtime_inputs)
        self.assertIn("-r requirements.lock", requirements_lines(ROOT / "requirements.txt"))

    def test_all_generated_locks_pin_every_distribution_with_hashes(self):
        for name in ("requirements.lock", "requirements-build.lock", "requirements-security.lock"):
            with self.subTest(lock=name):
                lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
                package_lines = [index for index, line in enumerate(lines)
                                 if re.match(r"^[A-Za-z0-9_.-]+==", line)]
                self.assertTrue(package_lines, f"no pinned packages found in {name}")
                for index in package_lines:
                    self.assertTrue(lines[index].rstrip().endswith("\\"), lines[index])
                    self.assertLess(index + 1, len(lines))
                    self.assertRegex(lines[index + 1], r"^\s+--hash=sha256:[0-9a-f]{64}")

    def test_selected_runtime_versions_match_security_reviewed_lock(self):
        runtime_lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
        build_lock = (ROOT / "requirements-build.lock").read_text(encoding="utf-8")
        self.assertRegex(runtime_lock, r"(?m)^cryptography==50\.0\.2 \\")
        self.assertRegex(runtime_lock, r"(?m)^pycparser==3\.11 \\")
        self.assertRegex(build_lock, r"(?m)^setuptools==84\.2\.1 \\")
        self.assertRegex(build_lock, r"(?m)^pip==26\.3\.1 \\")
        self.assertRegex(build_lock, r"(?m)^tomli==2\.5\.0 \\")


if __name__ == "__main__":
    unittest.main()
