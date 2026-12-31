"""Keep an explicit target identity through browser catalog refreshes."""
import json
from pathlib import Path
import shutil
import unittest

from libertarium import catalog
from scripts.node_fixture import run_node


SOURCE = (Path(__file__).resolve().parents[1] / "static" / "command.js").read_text()
HELPERS = "function targetLookupKeys(" + SOURCE.split(
    "function targetLookupKeys(", 1)[1].split("function renderBrainOptions(", 1)[0]


@unittest.skipUnless(shutil.which("node"), "Node is required for browser fixtures")
class TargetIdentityUITests(unittest.TestCase):
    def run_fixture(self, scenario):
        script = r"""
const assert = require('node:assert/strict');
const state = {};
let TARGET_ALIAS_MAP, FEATURED_TARGET_IDS, LAUNCH_PRESETS, LAUNCH_BRAINS,
  BRAIN_RUNTIMES, BRAIN_MODELS, MIND_COLORS;
const $ = () => null;
function applyStoredMindBrainDefault() {}
function renderAttackBrainControls() {}
""" + HELPERS + "\nconst catalog = " + json.dumps(catalog.snapshot()) + ";\n" + scenario
        result = run_node(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_explicit_target_survives_repeated_catalog_refresh(self):
        self.run_fixture(r"""
applyProductCatalog(catalog);
for (const original of catalog.targets) {
  let selected = original.id;
  for (let refresh = 0; refresh < 3; refresh++) {
    applyProductCatalog(catalog);
    selected = canonicalTargetId(selected);
    const actual = state.targetCatalog.find(target => target.id === selected);
    assert.equal(selected, original.id, `refresh changed ${original.id}`);
    assert.equal(actual.provider, original.provider);
    assert.equal(actual.model, original.model);
  }
}
""")

    def test_legacy_aliases_agree_with_the_server_catalog(self):
        expected = {}
        for target in catalog.list_targets():
            for value in [target["model"], target["name"], *target.get("aliases", [])]:
                expected[value] = catalog.resolve_target(value)["id"]
        self.run_fixture("\nconst expected = " + json.dumps(expected) + r""";
applyProductCatalog(catalog);
for (const [alias, id] of Object.entries(expected)) {
  assert.equal(canonicalTargetId(alias), id, `client/server disagreement for ${alias}`);
}
assert.equal(canonicalTargetId('fable-5.2-venice'), 'claude-fable-5-2-venice');
assert.equal(canonicalTargetId('sol-venice'), 'gpt-6-sol-venice');
""")

    def test_unknown_target_does_not_resolve_to_an_object_prototype(self):
        self.run_fixture(r"""
applyProductCatalog(catalog);
for (const unknown of ['constructor', '__proto__', 'toString', 'not-a-catalog-target']) {
  assert.equal(canonicalTargetId(unknown), unknown);
}
""")


if __name__ == "__main__":
    unittest.main()
