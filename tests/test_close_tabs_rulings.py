"""Edmond's rulings of 2026-11-24 on closing a session's own tabs
(specs/design/2026-11-24-close-own-tabs.md), one regression each.

Run: python3 -m unittest discover -s tests
"""

import time
import unittest

import test_e2e as e2e
import test_close_tabs  # not its class: unittest would run its tests here again


def setUpModule():
    e2e.setUpModule()


def tearDownModule():
    e2e.tearDownModule()


@unittest.skipUnless(e2e.NODE, "node is required for the add-on harness")
class Rulings(unittest.TestCase):
    setUp = e2e.EndToEnd.setUp
    tearDown = e2e.EndToEnd.tearDown
    session = e2e.EndToEnd.session
    call = e2e.EndToEnd.call
    call_in_background = e2e.EndToEnd.call_in_background
    pair = e2e.EndToEnd.pair
    open_tab = e2e.EndToEnd.open_tab
    tabs = test_close_tabs.CloseOwnTabs.tabs
    users_window = test_close_tabs.CloseOwnTabs.users_window

    def test_an_owned_tab_the_user_drags_into_their_window_while_release_lists_tabs_stays(self):
        # Attack R2: which window each tab is in came from a snapshot taken
        # before the await, so a tab dragged during it still closed.
        s = self.session()
        self.pair(s, "Profile 4", self.work)
        taken = self.open_tab(s, "https://example.com/keep-me")
        goes = self.open_tab(s, "https://example.com/b")
        self.work.cmd(cmd="queryDelay", ms=600)
        join = self.call_in_background(s, "release")
        time.sleep(0.2)  # release is waiting on tabs.query
        self.work.cmd(cmd="userDragsTab", tabId=taken, windowId=self.users_window())
        text, err = join()
        self.assertFalse(err, text)
        self.assertIn(taken, self.tabs(), text)
        self.assertNotIn(goes, self.tabs(), text)  # positive control: the rest still close


if __name__ == "__main__":
    unittest.main()
