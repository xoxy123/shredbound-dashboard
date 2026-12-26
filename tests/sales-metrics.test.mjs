import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeStripe, salesGoal } from '../src/online.js';
import { compareSales, goalsFor, summarizeRange } from '../src/sales-metrics.js';

// Keep the calendar fixtures independent of the machine running node --test.
process.env.TZ = 'Europe/Stockholm';
const at = s => new Date(s);
const sale = (created, settled = 10000, rest = {}) => ({
  created, settled, amount: 2000, settleCurrency: 'SEK', status: 'paid', ...rest,
});
const stripe = (...payments) => normalizeStripe({ connected: true, payments });
const ore = kr => Math.round(kr * 100);

test('day compares through the same local clock time, excludes the endpoint and future sales', () => {
  const now = at('2026-01-01T14:00:00');
  const result = compareSales(stripe(
    sale('2025-12-30T23:00:00Z'), // midnight, Stockholm
    sale('2025-12-31T14:00:00'),
    sale('2025-12-31T23:01:00Z', 8000),
    sale('2026-01-01T13:59:59.999', 7000),
    sale('2026-01-01T14:00:00'),
    sale('2026-01-01T20:30:00'),
  ), 'day', now);
  assert.deepEqual(result.current, {
    start: at('2026-01-01T00:00:00'), end: now, kr: 150, count: 2, complete: true,
  });
  assert.deepEqual(result.previous, {
    start: at('2025-12-31T00:00:00'), end: at('2025-12-31T14:00:00'), kr: 100, count: 1, complete: true,
  });
  assert.equal(result.krChange, 50);
  assert.equal(result.countChange, 100);
  assert.deepEqual(result.actual, result.current);
  assert.equal(result.clamped, false);
});

test('comparison excludes failed, disputed and fully refunded charges, nets partial refunds', () => {
  const data = stripe(
    sale('2026-11-23T13:00:00', 20000, { status: 'partial_refund', refunded: 1250 }),
    ...['refunded', 'failed', 'blocked', 'pending', 'disputed'].map(status =>
      sale('2026-11-23T15:00:00', null, { status })),
    sale('2026-11-16T14:00:00'),
    sale('2026-11-17T19:30:00'),
  );
  const r = compareSales(data, 'week', at('2026-11-24T19:30:00'));
  assert.equal(r.current.kr, 75);
  assert.equal(r.current.count, 1);
  assert.equal(r.previous.count, 1);
  assert.equal(r.krChange, -25);
  assert.equal(r.countChange, 0);
});

test('no baseline gives null, no current sales against a real baseline gives -100%', () => {
  const now = at('2026-06-01T12:00:00');
  const empty = compareSales(stripe(sale('2026-06-01T11:30:00')), 'day', now);
  assert.equal(empty.previous.complete, true);
  assert.equal(empty.krChange, null);
  assert.equal(empty.countChange, null);
  const decline = compareSales(stripe(sale('2026-05-31T11:30:00')), 'day', now);
  assert.equal(decline.krChange, -100);
  assert.equal(decline.countChange, -100);
  const publicData = compareSales(normalizeStripe({ connected: true }), 'day', now);
  assert.equal(publicData.current.complete, false);
  assert.equal(compareSales(null, 'day', now).previous.complete, false);
});

test('local clocks stay aligned through DST for day, week, month and repeated hour', () => {
  const after = at('2026-03-30T12:30:00');
  const d = compareSales(stripe(sale('2026-03-29T12:00:00'), sale('2026-03-29T13:00:00')), 'day', after);
  assert.equal(d.previous.count, 1);
  assert.equal((after - d.previous.end) / 3600000, 24);
  assert.equal((d.previous.end - d.previous.start) / 3600000, 11.5);
  const w = compareSales(stripe(), 'week', after);
  assert.equal(w.current.start.getDay(), 1);
  assert.deepEqual(w.previous.end, at('2026-03-23T12:30:00'));
  assert.equal((after - w.previous.end) / 3600000, 167);
  const m = compareSales(stripe(), 'month', at('2026-04-05T17:00:00'));
  assert.deepEqual(m.previous.end, at('2026-03-05T17:00:00'));
  const gap = compareSales(stripe(sale('2026-03-29T01:00:00')), 'day', at('2026-03-30T02:30:00'));
  assert.equal(gap.previous.complete, false);
  assert.equal(gap.krChange, null);
  const fall = compareSales(stripe(
    sale('2026-10-25T02:15:00+02:00'), sale('2026-10-25T02:15:00+01:00'),
  ), 'day', at('2026-10-26T04:00:00'));
  assert.equal(fall.previous.count, 2);
  assert.equal((fall.current.start - fall.previous.start) / 3600000, 25);
});

test('month compares common full days when the preceding month is shorter, keeping actual totals', () => {
  for (const [year, last] of [[2026, 28], [2024, 29]]) {
    const now = new Date(year, 2, 31, 9);
    const r = compareSales(stripe(
      sale(new Date(year, 1, last, 23, 59).toISOString()),
      sale(new Date(year, 2, last, 23, 59).toISOString()),
      sale(new Date(year, 2, last + 1).toISOString()),
    ), 'month', now);
    assert.equal(r.clamped, true);
    assert.deepEqual(r.current.end, new Date(year, 2, last + 1));
    assert.deepEqual(r.previous.end, new Date(year, 2, 1));
    assert.equal(r.current.kr, 100);
    assert.equal(r.krChange, 0);
    assert.equal(r.actual.kr, 200);
    assert.deepEqual(r.actual.end, now);
    const stillComparable = compareSales(stripe(), 'month', new Date(year, 2, last, 9));
    assert.equal(stillComparable.clamped, false);
    assert.deepEqual(stillComparable.previous.end, new Date(year, 1, last, 9));
  }
  const jan = compareSales(stripe(), 'month', at('2027-01-31T15:00:00'));
  assert.deepEqual(jan.previous.end, at('2026-12-31T15:00:00'));
});

test('incomplete settlements affect only their window, unknown dates affect every window', () => {
  const now = at('2026-11-24T18:00:00');
  const good = [sale('2026-11-23T12:00:00'), sale('2026-11-24T12:00:00')];
  for (const bad of [{ settled: null }, { settleCurrency: 'USD' }, { status: 'partial_refund', amount: null, refunded: 100 }]) {
    const r = compareSales(stripe(...good, sale('2026-11-23T08:00:00', 500, bad)), 'day', now);
    assert.equal(r.current.complete, true);
    assert.equal(r.previous.complete, false);
    assert.equal(r.previous.count, 1);
    assert.equal(r.krChange, null);
    assert.equal(r.countChange, null);
  }
  const r = compareSales(stripe(...good, sale('bad'), sale(null), sale('2026-02-30T12:00:00')), 'day', now);
  assert.equal(r.undated, 3);
  assert.equal(r.current.complete, false);
  assert.equal(r.previous.complete, false);
  assert.equal(r.countChange, null);
});

test('truncated Stripe data must reach before the start of the interval', () => {
  const now = at('2026-11-24T18:00:00');
  const limited = { ...stripe(sale('2026-11-24T12:00:00'), sale('2026-11-23T00:00:00')), truncated: true };
  const r = compareSales(limited, 'day', now);
  assert.equal(r.current.complete, true);
  assert.equal(r.previous.complete, false);
  assert.equal(r.krChange, null);
  limited.payments.push(sale('2026-11-22T22:00:00', null, { status: 'failed' }));
  assert.equal(compareSales(limited, 'day', now).krChange, 0);
  assert.equal(compareSales({ ...stripe(), truncated: true }, 'day', now).current.complete, false);
});

test('null and invalid settings preserve existing direct goals, January weeks can cross years', () => {
  const now = at('2027-01-01T08:00:00');
  for (const settings of [null, {}, { mode: 'month', amount: 0 }, { mode: 'week', amount: Infinity }, { mode: 'day', amount: 500 }]) {
    const g = goalsFor(settings, now);
    for (const kind of ['day', 'week', 'month']) assert.equal(g[kind], salesGoal(kind));
    assert.deepEqual(g.weekStart, at('2026-12-28T00:00:00'));
    assert.deepEqual(g.weekEnd, at('2027-01-04T00:00:00'));
  }
  const weekly = goalsFor({ mode: 'week', amount: 7000 }, now);
  assert.equal(weekly.week, 7000);
  assert.equal(weekly.day, 1000);
  assert.equal(weekly.month, 31000);
  assert.deepEqual(weekly.weekStart, at('2026-12-28T00:00:00'));
  assert.deepEqual(weekly.weekEnd, at('2027-01-04T00:00:00'));
});

test('monthly goal splits at Mondays and conserves every öre across leap days and DST', () => {
  for (const [year, month, days] of [[2024, 1, 29], [2026, 1, 28], [2026, 2, 31], [2026, 9, 31], [2027, 0, 31]]) {
    const settings = { mode: 'month', amount: 12345.67 };
    const g = goalsFor(settings, new Date(year, month, 1));
    assert.deepEqual(g.weeks[0].start, new Date(year, month, 1));
    assert.deepEqual(g.weeks.at(-1).end, new Date(year, month + 1, 1));
    assert.equal(g.weeks.reduce((n, w) => n + ore(w.goal), 0), 1234567);
    for (let i = 0; i < g.weeks.length; i++) {
      const w = g.weeks[i];
      if (i) {
        assert.equal(w.start.getDay(), 1);
        assert.deepEqual(w.start, g.weeks[i - 1].end);
      }
      const length = (i === g.weeks.length - 1 ? days + 1 : w.end.getDate()) - w.start.getDate();
      assert.ok(Math.abs(ore(w.goal) - 1234567 * length / days) < 1);
      let sum = 0;
      for (let day = 0; day < length; day++) {
        const daily = goalsFor(settings, new Date(year, month, w.start.getDate() + day, 15));
        assert.deepEqual(daily.weekStart, w.start);
        assert.deepEqual(daily.weekEnd, w.end);
        assert.equal(daily.week, w.goal);
        sum += ore(daily.day);
      }
      assert.equal(sum, ore(w.goal));
    }
  }
});

test('clipped month week measures only those days, including a one-day Sunday', () => {
  const g = goalsFor({ mode: 'month', amount: 3100 }, at('2026-03-01T15:00:00'));
  assert.equal(g.week, 100);
  assert.deepEqual(g.weekStart, at('2026-03-01T00:00:00'));
  assert.deepEqual(g.weekEnd, at('2026-03-02T00:00:00'));
  const r = summarizeRange(stripe(sale('2026-02-28T23:59:59'), sale('2026-03-01T00:00:00'),
    sale('2026-03-02T00:00:00')), g.weekStart, g.weekEnd);
  assert.equal(r.kr, 100);
  assert.equal(r.count, 1);
  assert.equal(r.complete, true);
});
