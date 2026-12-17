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
        with self.assertRaisesRegex(ValueError,"unique devices"):
            partition_worker_groups(workers[:5],2,3)

    def test_worker_grouping_rejects_same_device_or_ip(self):
        workers=[{"worker_id":"a","device_fingerprint":"dev-a","network_group":"net-1"},
                 {"worker_id":"b","device_fingerprint":"dev-b","network_group":"net-1"},
                 {"worker_id":"c","device_fingerprint":"dev-c","network_group":"net-2"},
                 {"worker_id":"d","device_fingerprint":"dev-a","network_group":"net-3"},
                 {"worker_id":"e","device_fingerprint":"dev-e","network_group":"net-3"}]
        groups=partition_worker_groups(workers,1,3)
        self.assertEqual({w["worker_id"] for w in groups[0]},{"a","c","e"})
        self.assertEqual(len({w["network_group"] for w in groups[0]}),3)
        self.assertEqual(len({w["device_fingerprint"] for w in groups[0]}),3)
        with self.assertRaisesRegex(ValueError,"unique devices"):
            partition_worker_groups(workers,2,3)

    def test_redaction_fixture_recall_and_known_miss_rate(self):
        known_sensitive=[
            "邮箱 ada@example.com",
            "电话 +1 (202) 555-0199",
            "身份证 11010519491231002X",
            "银行卡 4111111111111111",
            "地址 北京市朝阳区建国路88号",
            "地址 1600 Pennsylvania Ave",
            "api_key=abcdefghijk12345",
            "密钥 -----BEGIN PRIVATE KEY-----\\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\\n-----END PRIVATE KEY-----",
        ]
        caught=sum(bool(redact_sensitive(value)[1]) for value in known_sensitive)
        recall=caught/len(known_sensitive)
        self.assertEqual(recall,1.0)
        known_misses=["邮箱 ada [at] example dot com", "银行卡 1234567890123456"]
        false_negatives=sum(not bool(redact_sensitive(value)[1]) for value in known_misses)
        miss_rate=false_negatives/(len(known_sensitive)+len(known_misses))
        self.assertEqual(miss_rate,0.2)  # 2 known misses in this 10-string fixture only
        # Fixture rate is not a general-world leakage estimate or assurance bound.

    def test_invalid_chunk_size_rejected(self):
        with self.assertRaises(ValueError):
            chunk_text("text", 0)


if __name__ == "__main__":
    unittest.main()
