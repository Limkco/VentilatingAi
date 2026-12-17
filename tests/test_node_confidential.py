import unittest
from unittest.mock import patch

from ventilating_ai.node import process_one


class ConfidentialWorkerExecutionTests(unittest.TestCase):
    def test_real_attestation_without_tee_runtime_refuses_before_decryption(self):
        task={"task_id":"conf-task","privacy_mode":"confidential","attestation_simulated":False,
              "envelope":{"nonce":"unused"},"client_public_key":"unused"}
        with patch("ventilating_ai.node.request_json",return_value=(200,{"task":task})), \
             patch("ventilating_ai.node.decrypt_worker_envelope") as decrypt:
            with self.assertRaisesRegex(RuntimeError,"no hardware TEE execution provider"):
                process_one("http://coord.invalid","worker-a",None,None)
            decrypt.assert_not_called()

    def test_simulated_attestation_requires_explicit_worker_demo_opt_in(self):
        task={"task_id":"conf-task","privacy_mode":"confidential","attestation_simulated":True,
              "envelope":{"nonce":"unused"},"client_public_key":"unused"}
        with patch("ventilating_ai.node.request_json",return_value=(200,{"task":task})), \
             patch("ventilating_ai.node.decrypt_worker_envelope") as decrypt:
            with self.assertRaisesRegex(RuntimeError,"explicit worker demo opt-in"):
                process_one("http://coord.invalid","worker-a",None,None)
            decrypt.assert_not_called()


if __name__=="__main__":
    unittest.main()
