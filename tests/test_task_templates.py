import argparse
import unittest

from ventilating_ai.client import resolve_task_prompt


class TaskTemplateTests(unittest.TestCase):
    def test_translation_template_includes_target_language_and_text(self):
        prompt=resolve_task_prompt(argparse.Namespace(template="translate",text="你好",prompt=None,target_language="French"))
        self.assertIn("into French",prompt)
        self.assertTrue(prompt.endswith("你好"))

    def test_summary_template_is_faithful_and_contains_input(self):
        prompt=resolve_task_prompt(argparse.Namespace(template="summarize",text="Decision: ship Friday",prompt=None))
        self.assertIn("do not invent",prompt)
        self.assertTrue(prompt.endswith("Decision: ship Friday"))

    def test_code_explanation_template_says_not_to_execute(self):
        prompt=resolve_task_prompt(argparse.Namespace(template="explain-code",text="print(1)",prompt=None))
        self.assertIn("Do not execute",prompt)
        self.assertTrue(prompt.endswith("print(1)"))

    def test_free_form_prompt_remains_supported_and_combinations_rejected(self):
        self.assertEqual(resolve_task_prompt(argparse.Namespace(template=None,text=None,prompt="hello")),"hello")
        with self.assertRaises(ValueError):
            resolve_task_prompt(argparse.Namespace(template="summarize",text="x",prompt="y"))
        with self.assertRaises(ValueError):
            resolve_task_prompt(argparse.Namespace(template=None,text="x",prompt=None))


if __name__ == "__main__":
    unittest.main()
