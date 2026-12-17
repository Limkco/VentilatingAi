import tempfile
import unittest
from pathlib import Path

from ventilating_ai.offline_queue import OfflineQueue


class OfflineQueueTests(unittest.TestCase):
    def test_encrypted_outbox_round_trip_and_ordered_removal(self):
        with tempfile.TemporaryDirectory() as temporary:
            queue=OfflineQueue(Path(temporary)/"alice")
            first={"prompt":"private prompt: example@example.com","privacy_mode":"worker-visible"}
            second={"prompt":"second","privacy_mode":"worker-visible"}
            queue.enqueue(first)
            queue.enqueue(second)
            raw=queue.queue_path.read_text(encoding="ascii")
            self.assertNotIn("private prompt",raw)
            self.assertNotIn("example@example.com",raw)
            self.assertEqual([item for _,item in queue.pending()],[first,second])
            queue.mark_attempting(0)
            self.assertEqual([item for _,item in queue.ready()],[second])
            self.assertEqual(queue.pending()[0][1]["delivery_state"],"attempting")
            queue.remove(1)
            self.assertEqual(queue.ready(),[])
            self.assertEqual([item for _,item in queue.pending()],[{**first,"delivery_state":"attempting"}])

    def test_outbox_integrity_failure_is_not_silently_ignored(self):
        with tempfile.TemporaryDirectory() as temporary:
            queue=OfflineQueue(Path(temporary)/"alice")
            queue.enqueue({"prompt":"private"})
            queue.key_path.write_bytes(b"x"*32)
            with self.assertRaises(Exception):
                queue.pending()


if __name__=="__main__":
    unittest.main()
