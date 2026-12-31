"""Run Node UI fixtures through stdin, preserving node -e argument semantics."""
import json
import subprocess


def run_node(command, **kwargs):
    if len(command) < 3 or command[1] != "-e":
        raise ValueError("expected a Node -e fixture")
    script = "process.argv = [process.execPath, ..." + json.dumps(command[3:]) + "];\n" + command[2]
    text_mode = kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding") or kwargs.get("errors")
    return subprocess.run([command[0], "-"], input=script if text_mode else script.encode("utf-8"), **kwargs)
