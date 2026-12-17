import unittest

from ventilating_ai.privacy import chunk_text, partition_worker_groups, redact_sensitive, restore_sensitive


class ClientPrivacyTests(unittest.TestCase):
    def test_chunking_preserves_exact_text_and_respects_limit(self):
        text = "Paragraph one has enough words.\n\nParagraph two has more words and detail."
        pieces = chunk_text(text, 24)
        self.assertEqual("".join(pieces), text)
        self.assertTrue(all(len(piece) <= 24 for piece in pieces))
        self.assertGreater(len(pieces), 1)

    def test_redaction_and_restoration_are_client_side_reversible(self):
        source = "Contact ada@example.com or +1 (202) 555-0199. Token sk-1234567890abcdef1234567890"
        masked, mapping = redact_sensitive(source)
        self.assertNotIn("ada@example.com", masked)
        self.assertNotIn("555-0199", masked)
        self.assertNotIn("sk-1234567890abcdef1234567890", masked)
        self.assertEqual(restore_sensitive(masked, mapping), source)
        self.assertEqual(redact_sensitive("same@example.com and same@example.com")[1],
                         {"[[VAI_PRIVATE_1]]": "same@example.com"})

    def test_worker_groups_are_distinct_and_disjoint(self):
        workers=[{"worker_id": f"node-{i}"} for i in range(7)]
        workers.append(workers[0])
        groups=partition_worker_groups(workers,2,3)
        self.assertEqual([[w["worker_id"] for w in group] for group in groups],
                         [["node-0","node-1","node-2"],["node-3","node-4","node-5"]])
        with self.assertRaisesRegex(ValueError,"need 6 distinct"):
            partition_worker_groups(workers[:5],2,3)

    def test_invalid_chunk_size_rejected(self):
        with self.assertRaises(ValueError):
            chunk_text("text", 0)


if __name__ == "__main__":
    unittest.main()
