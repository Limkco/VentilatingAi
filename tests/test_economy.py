import unittest

from ventilating_ai.economy import run_simulation


class PointEconomySimulationTests(unittest.TestCase):
    def test_100_node_simulation_conserves_supply_and_blocks_reward_replays(self):
        result=run_simulation()
        self.assertEqual(result["nodes"],100)
        self.assertEqual(result["tasks_accepted"],500)
        self.assertEqual(result["point_inflation"],0)
        self.assertEqual(result["initial_supply"],result["final_supply"])
        self.assertGreater(result["duplicate_reward_attempts_blocked"],0)
        self.assertEqual(result["self_dealing_group_point_delta"],0)
        self.assertGreater(result["self_dealing_reputation_gain"],0)

    def test_results_are_deterministic_for_same_seed(self):
        self.assertEqual(run_simulation(),run_simulation())

    def test_too_few_nodes_are_rejected(self):
        with self.assertRaises(ValueError):
            run_simulation(node_count=2)


if __name__=="__main__":
    unittest.main()
