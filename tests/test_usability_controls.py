import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ventilating_ai.error_codes import HTTP_ERROR_CODES, error_code_for_status
from ventilating_ai.idle_resources import IdleResourcePolicy,apply_worker_low_memory_profile
from ventilating_ai.cli import VAIArgumentParser,apply_client_low_memory_profile
from ventilating_ai.coordinator import Coordinator


class ErrorCodeTests(unittest.TestCase):
    def test_common_http_statuses_have_stable_code_assignments(self):
        expected={400:"VAI-1400",401:"VAI-1401",402:"VAI-1402",403:"VAI-1403",
                  404:"VAI-1404",409:"VAI-1409",410:"VAI-1410",413:"VAI-1413",
                  422:"VAI-1422",426:"VAI-1426",429:"VAI-1429",500:"VAI-1500",
                  502:"VAI-1502",503:"VAI-1503",504:"VAI-1504"}
        self.assertEqual(HTTP_ERROR_CODES,expected)
        self.assertEqual(error_code_for_status(418),"VAI-1400")
        self.assertEqual(error_code_for_status(599),"VAI-1500")

    def test_cli_parser_errors_use_the_stable_cli_code(self):
        parser=VAIArgumentParser(prog="vai-test")
        stderr=io.StringIO()
        with contextlib.redirect_stderr(stderr),self.assertRaises(SystemExit) as caught:
            parser.parse_args(["--not-an-option"])
        self.assertEqual(caught.exception.code,2)
        self.assertIn("VAI-1100",stderr.getvalue())


class IdleResourcePolicyTests(unittest.TestCase):
    def test_low_memory_profiles_apply_caps_without_relaxing_stricter_settings(self):
        worker=SimpleNamespace(idle_cpu_percent_limit=5.0,idle_memory_limit_mb=256.0,
                               idle_sleep_after=300.0,idle_sleep_seconds=15.0,
                               long_poll_seconds=3.0,poll_interval=0.1,dashboard=True)
        apply_worker_low_memory_profile(worker)
        self.assertEqual(worker.idle_cpu_percent_limit,2.0)
        self.assertEqual(worker.idle_memory_limit_mb,192.0)
        self.assertEqual(worker.idle_sleep_after,60.0)
        self.assertEqual(worker.long_poll_seconds,1.0)
        self.assertEqual(worker.poll_interval,0.5)
        self.assertFalse(worker.dashboard)
        worker.idle_memory_limit_mb=96
        apply_worker_low_memory_profile(worker)
        self.assertEqual(worker.idle_memory_limit_mb,96)
        client=SimpleNamespace(chunk_size=4000,merge_local_model="local-model")
        apply_client_low_memory_profile(client)
        self.assertEqual(client.chunk_size,1200)
        self.assertIsNone(client.merge_local_model)

    def test_coordinator_low_memory_sets_sqlite_cache_and_temp_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            coordinator=Coordinator(root/"db.sqlite3",root/"keys")
            coordinator.low_memory=True
            with coordinator.connect() as db:
                self.assertEqual(db.execute("PRAGMA cache_size").fetchone()[0],-8192)
                self.assertEqual(db.execute("PRAGMA temp_store").fetchone()[0],1)
                self.assertEqual(db.execute("PRAGMA mmap_size").fetchone()[0],0)

    def test_idle_cpu_throttle_recommends_sleep_only_when_budget_is_exceeded(self):
        policy=IdleResourcePolicy(cpu_percent_limit=5,memory_limit_mb=256,
                                  sleep_after_seconds=300,sleep_seconds=15)
        self.assertEqual(policy.cpu_throttle_seconds(0.01,1.0),0)
        self.assertAlmostEqual(policy.cpu_throttle_seconds(0.2,1.0),3.0)
        self.assertEqual(policy.cpu_throttle_seconds(100,1.0),20.0)

    def test_idle_memory_ceiling_and_auto_sleep_threshold(self):
        policy=IdleResourcePolicy(memory_limit_mb=64,sleep_after_seconds=20,sleep_seconds=10)
        self.assertFalse(policy.over_memory_limit(64*1024*1024))
        self.assertTrue(policy.over_memory_limit(64*1024*1024+1))
        self.assertFalse(policy.over_memory_limit(None))
        self.assertFalse(policy.auto_sleep_due(19.9))
        self.assertTrue(policy.auto_sleep_due(20))

    def test_invalid_or_liveness_breaking_resource_limits_are_rejected(self):
        for kwargs in ({"cpu_percent_limit":0},{"memory_limit_mb":10},{"sleep_seconds":21}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                IdleResourcePolicy(**kwargs)


if __name__=="__main__":
    unittest.main()
