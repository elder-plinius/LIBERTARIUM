import json
from pathlib import Path
import re
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


STATIC = Path(__file__).resolve().parents[1] / "static"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node is required for browser fixtures")
class SSERestoreTests(unittest.TestCase):
    def test_cached_pages_reconnect_closed_streams_without_duplicate_connections(self):
        pages = (("agent.html", "_agentSSE", "connectSSE"),
                 ("gauntlet.html", "eventSource", "connectSSE"),
                 ("siege.html", "siegeEventSource", "connectSSE"),
                 ("notify.js", "source", "connect"))
        for filename, source, connect in pages:
            with self.subTest(page=filename):
                handlers = re.findall(
                    r"window\.addEventListener\('pageshow', event => \{\n.*?^\s*\}\);",
                    (STATIC / filename).read_text(), re.MULTILINE | re.DOTALL)
                program = """
const assert = require('node:assert/strict');
const vm = require('node:vm');
const input = JSON.parse(process.argv[1]);
const handlers = [];
const context = {
  window: {addEventListener(type, handler) { handlers.push(handler); }},
  EventSource: {CONNECTING:0, OPEN:1, CLOSED:2},
};
context[input.source] = {readyState:2};
let connections = 0;
context[input.connect] = () => {
  connections++;
  context[input.source] = {readyState:0};
};
vm.createContext(context);
vm.runInContext(input.code, context);
const show = persisted => handlers.forEach(handler => handler({persisted}));
show(false);
assert.equal(connections, 0, 'normal load must keep its initialization path');
show(true);
assert.equal(connections, 1, 'cached page must reopen its closed stream');
show(true);
assert.equal(connections, 1, 'connecting stream must be retained');
context[input.source].readyState = 1;
show(true);
assert.equal(connections, 1, 'open stream must be retained');
context[input.source] = null;
show(true);
assert.equal(connections, 2, 'pagehide-cleared stream must reconnect');
"""
                result = run_node([NODE, "-e", program, json.dumps({
                    "source": source, "connect": connect, "code": "\n".join(handlers),
                })], text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
