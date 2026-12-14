// core.closingPlan: which of a session's own tabs release closes, with tab
// groups (the session's tabs in a group in the user's window) and without
// (a window of its own). The window rule is also driven end to end in
// tests/test_close_tabs.py, whose fake Firefox has no tab groups; the group
// path is checked here and live.
// Run: node --test tests/tab-groups.test.js

const test = require('node:test');
const assert = require('node:assert/strict');
const { closingPlan, createCore } = require('../extension/core.js');

const GROUP = 7;
const USERS = 1; // the user's window, where the group sits
const tab = (id, windowId, groupId = -1) => ({ id, windowId, groupId });

test('in a group, release closes only its own tabs still in its group', () => {
  const own = new Set([10, 11, 12]);
  const tabs = [
    tab(1, USERS), tab(2, USERS, GROUP), // the user's own tabs, one dropped into the agent's group
    tab(10, USERS, GROUP), tab(11, USERS, GROUP),
    tab(12, USERS), // the user dragged it out of the group
  ];
  assert.deepEqual(closingPlan({ own, tabs, groupId: GROUP }), { closing: [10, 11], kept: 1 });
});

test('in a group, a tab moved to another window meanwhile, or into another group, stays', () => {
  const own = new Set([10, 11, 12]);
  const tabs = [tab(10, USERS, GROUP), tab(11, USERS, GROUP), tab(12, USERS, 9)];
  const plan = closingPlan({ own, tabs, movedTo: new Map([[11, 5]]), groupId: GROUP });
  assert.deepEqual(plan, { closing: [10], kept: 2 });
});

test('in a group, a tab Firefox no longer lists is neither closed nor counted', () => {
  assert.deepEqual(closingPlan({ own: new Set([10, 99]), tabs: [tab(10, USERS, GROUP)], groupId: GROUP }), { closing: [10], kept: 0 });
});

test('without a group, the window rule stands: own tabs in a window holding the user\'s tabs stay', () => {
  const own = new Set([10, 11]);
  const tabs = [tab(1, USERS), tab(10, 4), tab(11, USERS)];
  assert.deepEqual(closingPlan({ own, tabs, sessionWindow: 4 }), { closing: [10], kept: 1 });
  // A tab of the user's made in the session's own window does not make it the user's.
  assert.deepEqual(closingPlan({ own, tabs: [...tabs, tab(2, 4)], sessionWindow: 4 }), { closing: [10], kept: 1 });
  // One made in another window while Firefox answered does.
  assert.deepEqual(closingPlan({ own: new Set([10]), tabs: [tab(10, 6)], madeIn: new Set([6]) }), { closing: [], kept: 1 });
});

test('a session\'s tab group is only where its tabs sit: a new lease, or the group gone, clears it', () => {
  let n = 0;
  const core = createCore({ now: () => 1_000_000, makeCode: () => `00${n++}`.slice(-3) + ' 000' });
  core.configure({ profile: { name: 'Profile 4', dir: '/p4' } });
  const S = 'a'.repeat(32);
  core.opened(S, '/home/user/acme');
  const pair = () => { // as core.test.js grants a lease
    const { code } = core.claim(S);
    const shown = core.view().pending.find((p) => p.sessionId === S)?.approvalsDigest;
    assert.deepEqual(core.decide(S, code, true, shown), { ok: true, status: 'granted' });
  };
  assert.throws(() => core.setGroup(S, GROUP), 'a group without a lease');
  pair();
  core.setGroup(S, GROUP);
  assert.equal(core.tabGroupOf(S), GROUP);
  core.groupRemoved(GROUP);
  assert.equal(core.tabGroupOf(S), null);
  core.setGroup(S, GROUP);
  core.release(S, 'r');
  pair();
  assert.equal(core.tabGroupOf(S), null, 'a session allowed again starts with no group');
});
