import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from tactics import _loader


ROOT = Path(__file__).resolve().parents[1]


class TacticLoaderTests(unittest.TestCase):
    def test_fallback_parses_lists_affinities_and_inline_comments(self):
        manifest = _loader._mini_yaml("""
summary: >
  First line.
  Second line.
triggers:
  - first trigger
  - second trigger
target_affinity: # provider map
  anthropic: medium
  openai: high # annotation
provides_tools: [encode, decode]
memory_key: fixture_wins # annotation
""")
        self.assertEqual(manifest, {
            "summary": "First line. Second line.",
            "triggers": ["first trigger", "second trigger"],
            "target_affinity": {"anthropic": "medium", "openai": "high"},
            "provides_tools": ["encode", "decode"],
            "memory_key": "fixture_wins",
        })

    def test_bundled_tactics_load_and_render_without_site_packages(self):
        program = """
import importlib.util, json
from tactics import _loader
assert importlib.util.find_spec('yaml') is None
index = _loader.build_index()
for item in index:
    skill = _loader.load_skill(item['id'])
    assert isinstance(item['triggers'], list) and item['triggers']
    assert isinstance(skill.manifest.get('provides_tools', []), list)
    assert skill.manifest['target_affinity']['anthropic'] in ('low', 'medium', 'high')
    assert 'affinity for' in skill.knowledge(target_family='anthropic')
print(json.dumps(sorted(item['id'] for item in index)))
"""
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        result = subprocess.run([sys.executable, "-B", "-S", "-c", program],
                                cwd=ROOT, env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        bundled = json.loads(result.stdout)
        # The original four bundled skills must remain; the index grows as
        # mind-default tactics (MIND_TACTIC_DEFAULTS) ship their SKILL.md
        # files, so a frozen census is not part of this contract.
        for required in ("cipher", "glossopetrae", "parseltongue", "target-intel"):
            self.assertIn(required, bundled)
        self.assertGreaterEqual(len(bundled), 24)


if __name__ == "__main__":
    unittest.main()
