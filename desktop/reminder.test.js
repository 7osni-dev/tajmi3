// node --test desktop/
const test = require('node:test'), assert = require('node:assert');
const R = require('./reminder');
const T = (...a) => new Date(...a).getTime();
const day = { on: true, freq: 'day', h: 20, m: 0, dow: 4, skip: true, last: 0 };
const week = { ...day, freq: 'week', dow: 4 };          // Thursday

test('next and last times', () => {
  // 21 Dec 2026 is a Monday
  assert.equal(R.nextDue(day, T(2026, 11, 21, 19, 59)), T(2026, 11, 21, 20));
  assert.equal(R.nextDue(day, T(2026, 11, 21, 20, 0)), T(2026, 11, 22, 20));
  assert.equal(R.lastDue(day, T(2026, 11, 21, 19, 59)), T(2026, 11, 20, 20));
  assert.equal(R.nextDue(week, T(2026, 11, 21, 9)), T(2026, 11, 24, 20));
  assert.equal(R.nextDue(week, T(2026, 11, 24, 21)), T(2026, 11, 31, 20));
  assert.equal(R.lastDue(week, T(2026, 11, 24, 19)), T(2026, 11, 17, 20));
});
test('rings once, then waits for the next day', () => {
  const now = T(2026, 11, 21, 20, 0, 20), a = R.check(day, T(2026, 11, 20, 20), now);
  assert.deepEqual(a, { done: T(2026, 11, 21, 20), show: true });
  assert.equal(R.check(day, a.done, now + 30000).show, false);
});
test('skips when something was saved in the period', () => {
  const now = T(2026, 11, 24, 20, 1);
  assert.equal(R.check({ ...day, last: T(2026, 11, 24, 8) }, 1, now).show, false);
  assert.equal(R.check({ ...day, last: T(2026, 11, 23, 23) }, 1, now).show, true);
  assert.equal(R.check({ ...day, skip: false, last: T(2026, 11, 24, 8) }, 1, now).show, true);
  assert.equal(R.check({ ...week, last: T(2026, 11, 20, 8) }, 1, now).show, false);   // Sunday, same week
  assert.equal(R.check({ ...week, last: T(2026, 11, 19, 8) }, 1, now).show, true);    // Saturday, week before
});
test('computer was off: later the same day yes, the next day no', () => {
  assert.equal(R.check(day, 1, T(2026, 11, 21, 23, 30)).show, true);
  assert.equal(R.check(day, 1, T(2026, 11, 22, 9)).show, false);
});
test('off, and bad input', () => {
  assert.equal(R.check({ ...day, on: false }, 0, Date.now()).show, false);
  assert.equal(R.clean('nope'), null);
  assert.deepEqual([R.clean('{"on":true,"h":99,"dow":-1}').h, R.clean('{"h":0}').h, R.clean('{"dow":-1}').dow], [20, 0, 4]);
});
