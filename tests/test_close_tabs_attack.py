"""Regressions from the attack on closing a session's own tabs
(specs/design/2026-11-24-close-own-tabs.md), one per reproduced break.

Run: python3 -m unittest discover -s tests
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

import test_e2e as e2e
import test_close_tabs  # not its class: unittest would run its tests here again

ROOT = e2e.ROOT


def setUpModule():
    e2e.setUpModule()


def tearDownModule():
    e2e.tearDownModule()


@unittest.skipUnless(e2e.NODE, "node is required for the add-on harness")
class AttackRegressions(unittest.TestCase):
    setUp = e2e.EndToEnd.setUp
    tearDown = e2e.EndToEnd.tearDown
    session = e2e.EndToEnd.session
    call = e2e.EndToEnd.call
    call_in_background = e2e.EndToEnd.call_in_background
    pair = e2e.EndToEnd.pair
    open_tab = e2e.EndToEnd.open_tab
    tabs = test_close_tabs.CloseOwnTabs.tabs

    def test_release_says_it_closed_tabs_even_when_stop_lands_during_the_close_wait(self):
        # The reply said only "not driving", hiding a close made under the lease.
        s = self.session()
        self.pair(s, "Profile 4", self.work)
        hangs = self.open_tab(s, "https://example.com/prompt")
        goes = self.open_tab(s, "https://example.com/b")
        self.work.cmd(cmd="removeHangs", tabId=hangs)
        join = self.call_in_background(s, "release")
        time.sleep(0.4)  # inside the add-on's close wait
        self.work.cmd(cmd="revoke", sessionId=s.id)
        text, _ = join()
        self.assertNotIn(goes, self.tabs())
        self.assertIn(hangs, self.tabs())
        self.assertIn("close", text)
        self.assertIn("stopped", text)

    def test_end_of_input_during_a_connect_to_a_hung_host_exits_within_bound(self):
        # A connect held Session.lock on a host that never says hello, and
        # shutdown waited on that lock for the 15 s hello timeout.
        self._connect_to_hung_host_then(lambda proc: proc.stdin.close())

    def test_sigterm_during_a_connect_to_a_hung_host_exits_within_bound(self):
        self._connect_to_hung_host_then(lambda proc: proc.send_signal(signal.SIGTERM))

    def _connect_to_hung_host_then(self, end):
        project = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(project.cleanup)
        env = {**os.environ, "FOXLATCH_STATE_DIR": str(self.state)}
        proc = subprocess.Popen([sys.executable, str(ROOT / "mcp" / "server.py")], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=project.name, text=True)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(5), proc.stdout.close(),
                                 proc.stdin.closed or proc.stdin.close()))
        entries = [json.loads(f.read_text()) for f in self.run_dir.glob("*.json")]
        pid = next(e["pid"] for e in entries if e["profile"]["name"] == "Profile 4")
        os.kill(pid, signal.SIGSTOP)  # the host is alive but answers nothing
        try:
            took = self._ended_after(proc, end)
        finally:
            os.kill(pid, signal.SIGCONT)  # before tearDown stops the profile
        self.assertLess(took, 2.0, f"the server took {took:.2f}s to exit")

    @staticmethod
    def _ended_after(proc, end):
        for i, (method, params) in enumerate([
                ("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}),
                ("tools/call", {"name": "connect", "arguments": {"profile": "Profile 4"}})], 1):
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
        proc.stdin.flush()
        time.sleep(0.5)  # connect is waiting on the host's hello
        end(proc)
        started = time.time()
        proc.wait(30)
        return time.time() - started


if __name__ == "__main__":
    unittest.main()
