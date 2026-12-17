import tempfile
import unittest
from pathlib import Path

from ventilating_ai.privacy_audit import PrivacyAuditLog


class PrivacyAuditLogTests(unittest.TestCase):
    def test_log_contains_task_metadata_but_never_prompt_and_can_be_deleted(self):
        with tempfile.TemporaryDirectory() as temporary:
            audit=PrivacyAuditLog(Path(temporary)/"alice")
            audit.append_task("task-1",[{"worker_id":"node-a","model_name":"mistral","quantization":"Q4_K_M","quality_tier":"standard"}],"worker-visible",True,"standard")
            rows=audit.read()
            self.assertEqual(rows[0]["task_id"],"task-1")
            self.assertTrue(rows[0]["redacted"])
            self.assertEqual(rows[0]["workers"][0]["worker_id"],"node-a")
            self.assertNotIn("prompt",audit.path.read_text(encoding="utf-8").lower())
            self.assertTrue(audit.delete_all())
            self.assertEqual(audit.read(),[])


if __name__=="__main__":
    unittest.main()
