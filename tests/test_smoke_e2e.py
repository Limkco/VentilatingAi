import subprocess
import sys
import unittest
from pathlib import Path


class EndToEndSmokeTests(unittest.TestCase):
    def test_install_registration_settlement_and_export_delete(self):
        root=Path(__file__).resolve().parents[1]
        completed=subprocess.run([sys.executable,str(root/"scripts"/"smoke_e2e.py")],
                                 cwd=root,capture_output=True,text=True,timeout=120)
        self.assertEqual(completed.returncode,0,completed.stdout+"\n"+completed.stderr)
        self.assertIn("installed CLI: VentilatingAI 0.9.1",completed.stdout)
        self.assertIn("Smoke test passed",completed.stdout)
        self.assertIn("client=7 points, Workers=[1, 1, 1]",completed.stdout)
