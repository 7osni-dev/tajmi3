// Saving reminder: when it is due. Shared by the Windows app (main.js) and the Chrome extension (sw.js; build.js copies it).
// plan = remPlan() in index.html: {on, freq: 'day'|'week', h, m, dow (0 = Sunday), skip, last, title, body}
// The phone app has the same rules in Reminders.kt.
(function (g) {
  'use strict';
  const at = (d, days, p) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + days, p.h, p.m);
  /* the newest reminder time that is not after now */
  function lastDue(p, now) {
    const d = new Date(now), week = p.freq === 'week';
    const back = week ? (d.getDay() - p.dow + 7) % 7 : 0;
    const t = at(d, -back, p).getTime();
    return t <= now ? t : at(d, -back - (week ? 7 : 1), p).getTime();
  }
  /* the first reminder time after now */
  function nextDue(p, now) {
    const d = new Date(now), week = p.freq === 'week';
    const fwd = week ? (p.dow - d.getDay() + 7) % 7 : 0;
    const t = at(d, fwd, p).getTime();
    return t > now ? t : at(d, fwd + (week ? 7 : 1), p).getTime();
  }
  /* something was saved today, or this week (from Sunday) for a weekly reminder */
  function saved(p, now) {
    const d = new Date(now);
    return !!p.skip && (+p.last || 0) >= new Date(d.getFullYear(), d.getMonth(), d.getDate() - (p.freq === 'week' ? d.getDay() : 0)).getTime();
  }
  /* done = the last reminder time already handled. If the computer was off or asleep, the reminder still comes
     later the same day, but never on another day.  -> {done, show} */
  function check(p, done, now) {
    if (!p || !p.on) return { done: now, show: false };
    const due = lastDue(p, now);
    if (due <= (done || 0)) return { done: done || 0, show: false };
    const sameDay = new Date(due).toDateString() === new Date(now).toDateString();
    return { done: due, show: sameDay && !saved(p, now) };
  }
  /* what the page sends, cleaned */
  function clean(json) {
    let p; try { p = JSON.parse(json); } catch (e) { return null; }
    if (!p || typeof p !== 'object') return null;
    const n = (v, max, d) => { v = Math.round(+v); return v >= 0 && v <= max ? v : d; };
    return { on: p.on === true, freq: p.freq === 'week' ? 'week' : 'day', h: n(p.h, 23, 20), m: n(p.m, 59, 0), dow: n(p.dow, 6, 4), skip: p.skip !== false,
      last: +p.last || 0, title: String(p.title || 'tajmi3').slice(0, 120), body: String(p.body || '').slice(0, 300), test: p.test === true };
  }
  /* a new time or day starts counting from now, so choosing an hour that already passed does not ring at once */
  const sameTime = (a, b) => !!a && !!b && a.on === b.on && a.freq === b.freq && a.h === b.h && a.m === b.m && a.dow === b.dow;
  const api = { lastDue, nextDue, saved, check, clean, sameTime };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else g.Reminder = api;
})(typeof self !== 'undefined' ? self : globalThis);
