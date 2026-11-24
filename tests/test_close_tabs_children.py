"""Edmond's ruling of 2026-11-24 (attack R1): release closes only the tabs a
session opened itself, never a child tab a page (or the user, from a link)
opened from one of them (specs/design/2026-11-24-close-own-tabs.md).

Run: python3 -m unittest discover -s tests
"""

import json
import unittest

import test_e2e as e2e
import test_close_tabs  # not its class: unittest would run its tests here again


def setUpModule():
    e2e.setUpModule()


def tearDownModule():
    e2e.tearDownModule()


@unittest.skipUnless(e2e.NODE, "node is required for the add-on harness")
class ChildTabs(unittest.TestCase):
    setUp = e2e.EndToEnd.setUp
    tearDown = e2e.EndToEnd.tearDown
    session = e2e.EndToEnd.session
    call = e2e.EndToEnd.call
    pair = e2e.EndToEnd.pair
    open_tab = e2e.EndToEnd.open_tab
    tabs = test_close_tabs.CloseOwnTabs.tabs

    def test_a_child_tab_survives_release_while_its_opener_closes(self):
        self.work.cmd(cmd="closeWindowWithLastTab")
        s = self.session()
        self.pair(s, "Profile 4", self.work)
        opener = self.open_tab(s, "https://example.com/article")
        child = self.work.cmd(cmd="pageOpensTab", tabId=opener, url="https://example.com/link")
        # The session drives it (owned), so this is not a tab it never had.
        self.assertTrue(e2e.wait_until(lambda: child in [t["tabId"] for t in json.loads(self.call(s, "tabs")[0])]))
        window = self.tabs()[child]["windowId"]
        text, err = self.call(s, "release")
        self.assertFalse(err, text)
        self.assertNotIn(opener, self.tabs(), text)  # positive control: what it opened closes
        self.assertIn(child, self.tabs(), text)
        self.assertIn(window, self.work.cmd(cmd="allWindows"))  # the child keeps the window
        self.assertIn("closed 1 tab", text)


if __name__ == "__main__":
    unittest.main()
