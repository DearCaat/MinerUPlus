"""The judge cache key (入-17, 11-30): what shapes an answer is in the key, and the answers kept before stay found."""
import tempfile, unittest
from pathlib import Path
from mineru_plus.backends import agy, openai_chat
from mineru_plus.check import judge_cache as JC


class Spec(dict):
    def require(self, k):
        return self[k]


def chat(**kw):
    j = openai_chat.PageJudge.__new__(openai_chat.PageJudge)
    j.model, j.temperature, j.max_tokens = "m", kw.get("temperature", 0), kw.get("max_tokens", 4096)
    return j


class KeyInfo(unittest.TestCase):
    def test_current_settings_keep_the_old_key(self):
        a = agy.PageJudge(Spec(command="agy-min", model="g"))
        self.assertEqual(JC.judge_info(a), a.info())
        self.assertEqual(JC.judge_info(chat()), {"model": "m"})

    def test_a_changed_prompt_or_sampling_enters_the_key(self):
        self.assertIn("temperature", JC.judge_info(chat(temperature=0.7)))
        old = agy.PROMPT_HEAD
        try:
            agy.PROMPT_HEAD = old + "Answer briefly.\n"
            self.assertIn("prompt", JC.judge_info(agy.PageJudge(Spec(command="agy-min"))))
        finally:
            agy.PROMPT_HEAD = old


class Counts(unittest.TestCase):
    def test_hits_and_misses_per_judge(self):
        JC.COUNTS.clear()
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "page_judge"
            k = JC.key("x")
            self.assertIsNone(JC.get(d, k))
            JC.put(d, k, {"answer": 1})
            self.assertEqual(JC.get(d, k), {"answer": 1})
        self.assertEqual(JC.counts(), {"page_judge": {"from cache": 1, "asked": 1}})


if __name__ == "__main__":
    unittest.main()
