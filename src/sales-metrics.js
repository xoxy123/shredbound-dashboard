import { periodOf, salesGoal, salesPoints } from './online.js';

// Stripe supplies ISO timestamps. Date.parse silently rolls e.g. February 30 into March.
function chargeTime(created) {
  const date = typeof created === 'string' && /^(\d{4})-(\d{2})-(\d{2})(?:T|$)/.exec(created);
  if (!date) return NaN;
  const [, year, month, day] = date.map(Number);
  if (day > new Date(Date.UTC(year, month, 0)).getUTCDate()) return NaN;
  return Date.parse(created);
}

function salesData(stripe) {
  const available = Array.isArray(stripe?.payments) && stripe.admin !== false &&
    stripe.connected !== false && !stripe.error;
  let oldest = Infinity, undated = 0;
  const eligible = [], missing = [];
  for (const payment of available ? stripe.payments : []) {
    const t = chargeTime(payment?.created);
    if (Number.isFinite(t)) oldest = Math.min(oldest, t);
    if (payment?.status !== 'paid' && payment?.status !== 'partial_refund') continue;
    if (!Number.isFinite(t)) {
      undated++;
      continue;
    }
    const { amount, refunded = 0, settled, settleCurrency, status } = payment;
    if (settleCurrency !== 'SEK' || !Number.isFinite(settled) || settled < 0 ||
        !Number.isFinite(refunded) || refunded < 0 ||
        (refunded > 0 && !(amount > refunded)) || (status === 'partial_refund' && !refunded)) {
      missing.push(t);
      continue;
    }
    eligible.push(payment);
  }
  // stripe-stats pages through charges newest first, including failed attempts.
  // A truncated page can end in the middle of a second shared by several charges.
  const coveredAfter = stripe?.truncated ? oldest : -Infinity;
  return { available, coveredAfter, undated, missing, points: salesPoints(eligible) };
}

function summarize(data, start, end) {
  const from = start.getTime(), until = end.getTime();
  const inside = t => t >= from && t < until;
  let kr = 0, count = 0;
  for (const point of data.points) {
    if (!inside(point.t)) continue;
    kr += point.kr;
    count++;
  }
  const complete = data.available && !data.undated && from > data.coveredAfter &&
    from <= until && !data.missing.some(inside);
  return { start, end, kr: Math.round(kr * 100) / 100, count, complete };
}

// Half-open local calendar ranges, matching periodOf and salesBars.
export function summarizeRange(stripe, start, end) {
  return summarize(salesData(stripe), start, end);
}

export function compareSales(stripe, kind, now = new Date()) {
  const data = salesData(stripe);
  const { start } = periodOf(kind, now);
  const prior = periodOf(kind, new Date(start.getTime() - 1));
  const actual = summarize(data, start, new Date(now));
  const previousDays = new Date(start.getTime() - 1).getDate();
  const clamped = kind === 'month' && now.getDate() > previousDays;
  // After the last day of a shorter month compare only overlapping full days.
  // Calendar offsets preserve the clock time when the UTC offset changes.
  const current = clamped
    ? summarize(data, start, new Date(start.getFullYear(), start.getMonth(), previousDays + 1))
    : actual;
  const priorEnd = new Date(now);
  if (clamped) priorEnd.setTime(start.getTime());
  else if (kind === 'month') priorEnd.setFullYear(prior.start.getFullYear(), prior.start.getMonth(), now.getDate());
  else priorEnd.setDate(now.getDate() - (kind === 'week' ? 7 : 1));
  const previous = summarize(data, prior.start, priorEnd);
  // A nonexistent local time on the spring DST transition has no equal-clock baseline.
  if (!clamped && priorEnd.getHours() !== now.getHours()) previous.complete = false;
  const change = key => current.complete && previous.complete && previous[key] > 0
    ? (current[key] - previous[key]) * 100 / previous[key] : null;
  return { current, previous, actual, clamped, undated: data.undated,
    krChange: change('kr'), countChange: change('count') };
}

export function goalsFor(settings, now = new Date()) {
  const monthRange = periodOf('month', now);
  const days = new Date(monthRange.end.getTime() - 1).getDate();
  const amount = Number.isFinite(settings?.amount) ? Math.round(settings.amount * 100) : 0;
  const mode = Number.isSafeInteger(amount) && amount > 0 ? settings?.mode : null;
  const monthly = mode === 'month', weekly = mode === 'week';
  const monthOre = monthly ? amount : weekly ? Math.round(amount * days / 7) : salesGoal('month') * 100;
  // Round cumulative allocations so every last öre belongs to exactly one week.
  const allocated = n => Math.round(monthOre * n / days);
  const weeks = [];
  for (let start = monthRange.start; start < monthRange.end;) {
    const nextMonday = periodOf('week', start).end;
    const end = nextMonday < monthRange.end ? nextMonday : monthRange.end;
    const through = end < monthRange.end ? end.getDate() - 1 : days;
    weeks.push({ start, end, goal: (allocated(through) - allocated(start.getDate() - 1)) / 100 });
    start = end;
  }
  const active = monthly ? weeks.find(w => now >= w.start && now < w.end) : periodOf('week', now);
  const day = monthly ? (allocated(now.getDate()) - allocated(now.getDate() - 1)) / 100
    : weekly ? Math.round(amount / 7) / 100 : salesGoal('day');
  const week = monthly ? active.goal : weekly ? amount / 100 : salesGoal('week');
  return { day, week, month: monthOre / 100, weeks, weekStart: active.start, weekEnd: active.end };
}
