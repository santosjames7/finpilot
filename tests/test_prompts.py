"""Tests for the system prompt variants and choosing one in build_agent()."""

import sys
import unittest
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "app"), str(HERE)]

from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402

import agent.graph as graph  # noqa: E402
from agent.prompts import PROMPT_A, PROMPT_B, PROMPT_C, PROMPTS  # noqa: E402
from test_agent_loop import scripted  # noqa: E402

TODAY = date(2026, 12, 21)


class PromptVariantsTest(unittest.TestCase):
    def test_variants_build_on_each_other(self):
        self.assertTrue(PROMPT_B.startswith(PROMPT_A))
        self.assertTrue(PROMPT_C.startswith(PROMPT_B))
        self.assertEqual(PROMPTS, {"A": PROMPT_A, "B": PROMPT_B, "C": PROMPT_C})

    def test_default_is_prompt_b(self):
        self.assertIs(graph.SYSTEM_PROMPT, PROMPT_B)

    def test_every_variant_fills_in_dates(self):
        for name, prompt in PROMPTS.items():
            text = graph.system_prompt(TODAY, prompt)
            self.assertIn("Today is 2026-12-21", text, name)
            self.assertIn('"last month" is 2026-11', text, name)
            self.assertNotIn("{", text, name)

    def sent_prompt(self, **kwargs) -> str:
        model = scripted(AIMessage("ok"))
        graph.build_agent(model=model, today=TODAY, **kwargs).invoke({"messages": [HumanMessage("hi")]})
        return model.seen[0][0].content

    def test_build_agent_uses_the_chosen_variant(self):
        self.assertEqual(self.sent_prompt(), graph.system_prompt(TODAY, PROMPT_B))
        for prompt in (PROMPT_A, PROMPT_C):
            self.assertEqual(self.sent_prompt(prompt=prompt), graph.system_prompt(TODAY, prompt))


if __name__ == "__main__":
    unittest.main()
