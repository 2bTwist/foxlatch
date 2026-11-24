"""A session closes the tabs it owns before its lease ends, on release and on
a normal shutdown of its MCP server, and never after the lease has ended
(specs/design/2026-11-24-close-own-tabs.md). Uses the end-to-end fixture of
test_e2e (real server, host and add-on scripts, fake Firefox).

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
from pathlib import Path

import test_e2e as e2e

ROOT = e2e.ROOT
USERS_TAB = "https://example.org/users-own-tab"  # the harness's own tab in the user's window


def setUpModule():
    e2e.setUpModule()


def tearDownModule():
    e2e.tearDownModule()


@unittest.skipUnless(e2e.NODE, "node is required for the add-on harness")
class CloseOwnTabs(unittest.TestCase):
    # The fixture and helpers of test_e2e.EndToEnd, without its tests.
    setUp = e2e.EndToEnd.setUp
    tearDown = e2e.EndToEnd.tearDown
    session = e2e.EndToEnd.session
    call = e2e.EndToEnd.call
    pair = e2e.EndToEnd.pair
    open_tab = e2e.EndToEnd.open_tab

    def tabs(self, firefox=None):
        return {t["id"]: t for t in (firefox or self.work).cmd(cmd="allTabs")}

    def window_of(self, tab):
        return self.tabs()[tab]["windowId"]

    def users_window(self):
        return next(t["windowId"] for t in self.tabs().values() if t["url"] == USERS_TAB)

    def leases(self):
        return self.work.cmd(cmd="view")["leases"]

    def test_release_closes_the_tabs_it_opened_and_a_child_tab_keeps_its_window(self):
        # Edmond, 2026-11-24: a child tab may be the user's (middle-click), so it stays.
        self.work.cmd(cmd="closeWindowWithLastTab")
        s = self.session()
        self.pair(s, "Profile 4", self.work)
        one = self.open_tab(s, "https://example.com/a")
        two = self.open_tab(s, "https://example.com/b")
        child = self.work.cmd(cmd="pageOpensTab", tabId=one, url="https://example.com/child")
        self.assertTrue(e2e.wait_until(lambda: child in [t["tabId"] for t in json.loads(self.call(s, "tabs")[0])]))
        window = self.window_of(one)
        text, err = self.call(s, "release")
        self.assertFalse(err, text)
        self.assertIn("closed 2", text)
        left = self.tabs()
        for tab in (one, two):
            self.assertNotIn(tab, left)
        self.assertIn(child, left)
        self.assertIn(window, self.work.cmd(cmd="allWindows"))
        self.assertIn(USERS_TAB, [t["url"] for t in left.values()])  # the user's own tab is untouched
        self.assertEqual(self.leases(), [])
        self.assertIn("not connected", self.call(s, "tabs")[0])

    def test_a_tab_the_user_opened_in_the_agents_window_stays_and_keeps_the_window(self):
        self.work.cmd(cmd="closeWindowWithLastTab")
        s = self.session()
        self.pair(s, "Profile 4", self.work)
        own = self.open_tab(s, "https://example.com/a")
        window = self.window_of(own)
        mine = self.work.cmd(cmd="userOpensTab", windowId=window, url="https://example.org/mine")
        text, err = self.call(s, "release")
        self.assertFalse(err, text)
        left = self.tabs()
        self.assertNotIn(own, left)
        self.assertIn(mine, left)
        self.assertIn(window, self.work.cmd(cmd="allWindows"))

    def test_a_tab_the_user_moved_into_their_own_window_stays(self):
        s = self.session()
        self.pair(s, "Profile 4", self.work)
        stays = self.open_tab(s, "https://example.com/a")
        goes = self.open_tab(s, "https://example.com/b")
        self.work.cmd(cmd="userMovesTab", tabId=stays, windowId=self.users_window())
        self.call(s, "release")
        left = self.tabs()
        self.assertIn(stays, left)
        self.assertNotIn(goes, left)

    def test_keep_tabs_leaves_them_and_another_sessions_tabs_are_never_closed(self):
        a, b = self.session("acme"), self.session("billing")
        self.pair(a, "Profile 4", self.work)
        self.pair(b, "Profile 4", self.work)
        ta = self.open_tab(a, "https://example.com/a")
        tb = self.open_tab(b, "https://example.com/b")
        text, err = self.call(b, "release")
        self.assertFalse(err, text)
        self.assertNotIn(tb, self.tabs())
        self.assertIn(ta, self.tabs())  # b's release closes only b's tabs
        text, err = self.call(a, "release", keepTabs=True)
        self.assertFalse(err, text)
        self.assertIn(ta, self.tabs())
        # Allowed again, a starts with none: its old tab is the user's and stays.
        self.pair(a, "Profile 4", self.work)
        fresh = self.open_tab(a, "https://example.com/again")
        self.call(a, "release")
        self.assertIn(ta, self.tabs())
        self.assertNotIn(fresh, self.tabs())

    def test_nothing_is_closed_once_the_lease_has_ended(self):
        s = self.session()
        self.pair(s, "Profile 4", self.work)
        tab = self.open_tab(s, "https://example.com/a")
        self.work.cmd(cmd="revoke", sessionId=s.id)  # the user clicks Stop
        self.call(s, "release")
        self.assertIn(tab, self.tabs())
        s.shutdown()
        self.assertIn(tab, self.tabs())
        # Positive control: under a lease, the same shutdown closes.
        t = self.session()
        self.pair(t, "Profile 4", self.work)
        theirs = self.open_tab(t, "https://example.com/b")
        t.shutdown()
        self.assertNotIn(theirs, self.tabs())
        self.assertIn(tab, self.tabs())


@unittest.skipUnless(e2e.NODE, "node is required for the add-on harness")
class ServerShutdown(unittest.TestCase):
    """The MCP server as a client runs it: its own process, on stdio."""

    setUp = e2e.EndToEnd.setUp
    tearDown = e2e.EndToEnd.tearDown
    leases = CloseOwnTabs.leases
    tabs = CloseOwnTabs.tabs

    def start(self):
        project = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(project.cleanup)
        env = {**os.environ, "FOXLATCH_STATE_DIR": str(self.state)}
        proc = subprocess.Popen([sys.executable, str(ROOT / "mcp" / "server.py")], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=project.name, text=True)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(5), proc.stdout.close(),
                                 proc.stdin.closed or proc.stdin.close()))
        self.rid = 0

        def rpc(method, params=None):
            self.rid += 1
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.rid, "method": method, "params": params or {}}) + "\n")
            proc.stdin.flush()
            while True:
                msg = json.loads(proc.stdout.readline())
                if msg.get("id") == self.rid:
                    return msg["result"]

        def tool(name, **args):
            out = rpc("tools/call", {"name": name, "arguments": args})
            self.assertFalse(out.get("isError"), out)
            return out["content"][0]["text"]

        rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
        tool("connect", profile="Profile 4")
        sid = self.work.wait_event("confirm")["sessionId"]
        self.work.cmd(cmd="decide", sessionId=sid, approve=True)
        self.assertIn("Connected", tool("await_approval", timeout_seconds=5))
        tab = json.loads(tool("open", url="https://example.com/a"))["tabId"]
        return proc, tab

    def exits(self, proc, within=2.0):
        started = time.time()
        proc.wait(5)
        took = time.time() - started
        self.assertLess(took, within, f"the server took {took:.2f}s to exit")

    def test_end_of_input_closes_its_tabs_before_the_lease_ends(self):
        proc, tab = self.start()
        proc.stdin.close()  # the client ends the session
        self.exits(proc)
        self.assertNotIn(tab, self.tabs())
        self.assertTrue(e2e.wait_until(lambda: self.leases() == []))

    def test_sigterm_closes_its_tabs_too(self):
        proc, tab = self.start()
        proc.send_signal(signal.SIGTERM)
        self.exits(proc)
        self.assertNotIn(tab, self.tabs())

    def test_a_server_killed_outright_leaves_its_tabs_to_the_user(self):
        proc, tab = self.start()
        proc.kill()  # kill -9: no clean shutdown, as accepted
        proc.wait(5)
        self.assertTrue(e2e.wait_until(lambda: self.leases() == []))
        self.assertIn(tab, self.tabs())

    def test_a_close_that_never_finishes_still_lets_the_server_exit_in_time(self):
        proc, tab = self.start()
        self.work.cmd(cmd="removeHangs", tabId=tab)
        proc.stdin.close()
        self.exits(proc)
        self.assertTrue(e2e.wait_until(lambda: self.leases() == []))


if __name__ == "__main__":
    unittest.main()
