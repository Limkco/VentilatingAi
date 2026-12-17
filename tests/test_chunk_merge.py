import unittest
from unittest.mock import patch

from ventilating_ai.chunk_merge import merge_chunk_results


class LocalChunkMergeTests(unittest.TestCase):
    def test_rule_merge_preserves_order_and_deduplicates_exact_repeats(self):
        merged=merge_chunk_results([{"answer":"Alpha\nShared."},{"answer":"Shared.\nBeta"}])
        self.assertEqual(merged["merge_method"],"local-ordered-rules")
        self.assertFalse(merged["semantic_synthesis"])
        self.assertIn("[片段 1] Alpha",merged["answer"])
        self.assertEqual(merged["answer"].count("Shared."),1)
        self.assertLess(merged["answer"].index("Alpha"),merged["answer"].index("Beta"))

    def test_optional_local_model_only_receives_data_through_loopback_adapter(self):
        with patch("ventilating_ai.chunk_merge.OllamaAdapter.generate",return_value={"answer":"Synthesis"}) as generate:
            merged=merge_chunk_results([{"answer":"part one"},{"answer":"part two"}],local_model="local-model")
        self.assertEqual(merged["merge_method"],"local-loopback-ollama")
        self.assertTrue(merged["semantic_synthesis"])
        self.assertIn("part one",generate.call_args.args[0])
        with patch("ventilating_ai.chunk_merge.OllamaAdapter.generate",side_effect=ValueError("remote endpoint rejected")):
            fallback=merge_chunk_results(["part one","part two"],local_model="local-model",
                                         local_model_url="https://remote.example")
        self.assertEqual(fallback["merge_method"],"local-ordered-rules")
        self.assertEqual(fallback["merge_fallback"],"local_model_unavailable")

    def test_empty_result_list_rejected(self):
        with self.assertRaises(ValueError):
            merge_chunk_results([])


if __name__=="__main__":
    unittest.main()
