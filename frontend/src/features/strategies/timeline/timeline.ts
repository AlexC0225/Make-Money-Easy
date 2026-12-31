import type { ValidationSample } from '../../../api/strategyValidation'

type Fill = ValidationSample['trades'][number]
export type Position = {
  id: number, buy: Fill, sell?: Fill, from: number, to: number, sessions: number,
  cost: number, value?: number, price?: number, pnl?: number, rate?: number
}
export type Event<T = Position> = { index: number, position: T, buy: boolean }

export const price = (fill: Fill) => fill.fill_price ?? fill.price
export const short = (date: string) => date.slice(5).replace('-', '/')
export function number(n?: number, precision = 2, signed = false) {
  if (n == null) return '—'
  return n.toLocaleString('zh-TW', { maximumFractionDigits: precision, signDisplay: signed ? 'exceptZero' : 'auto' })
}
export const pct = (n?: number | null) => n == null ? '—' : (n > 0 ? '+' : '') + (n * 100).toFixed(2) + '%'

export function drawdown(curve: { equity: number }[], firstCash: number) {
  let peak = firstCash, peakIndex = 0, worst = 0, high = 0, low = 0
  const draw = curve.map(({ equity }, i) => {
    if (equity >= peak) { peak = equity; peakIndex = i }
    const loss = equity / peak - 1
    if (loss < worst) { worst = loss; high = peakIndex; low = i }
    return loss
  })
  return { draw, worst, high, low }
}

export function timeline(sample: ValidationSample) {
  const curve = sample.curve.filter(point => point.phase === 'close')
  const firstCash = sample.curve[0].equity
  const { draw, worst, high, low } = drawdown(curve, firstCash)

  // Positions in the daily engine are always bought once and sold in full.
  // Match each round-trip independently, even if a symbol returns several times.
  const dates = new Map(curve.map((d, i) => [d.date, i]))
  const pending = new Map<string, Position>()
  const positions: Position[] = []
  const events: Event[] = []
  for (const fill of sample.trades) {
    const i = dates.get(fill.date)
    if (i == null) continue
    if (fill.side === 'BUY') {
      const position: Position = {
        id: positions.length, buy: fill, from: i, to: curve.length - 1, sessions: curve.length - i,
        cost: price(fill) * fill.quantity + fill.fee + fill.tax,
      }
      pending.set(fill.stock_code, position)
      positions.push(position)
      events.push({ position, index: i, buy: true })
    } else {
      const position = pending.get(fill.stock_code)
      if (!position) continue
      position.sell = fill
      position.to = i
      position.sessions = i - position.from
      position.price = price(fill)
      position.value = price(fill) * fill.quantity - fill.fee - fill.tax
      position.pnl = fill.pnl
      pending.delete(fill.stock_code)
      events.push({ position, index: i, buy: false })
    }
  }
  for (const item of sample.performance?.open_positions ?? []) {
    const position = pending.get(item.stock_code)
    if (!position) continue
    position.price = item.market_price
    position.value = item.market_value
    position.cost = item.entry_cost
    position.pnl = item.unrealized_pnl
  }
  for (const p of positions) {
    if (p.pnl != null && p.cost > 0) p.rate = p.pnl / p.cost
  }
  const wins = positions.filter(t => t.sell && (t.pnl ?? 0) > 0)
  const losses = positions.filter(t => t.sell && (t.pnl ?? 0) < 0)
  const average = (subset: Position[]) => subset.reduce((sum, t) => sum + t.pnl!, 0) / subset.length
  const payoff = wins.length && losses.length ? -average(wins) / average(losses) : undefined
  return { curve, positions, events, draw, worst, high, low, firstCash, payoff, wins: wins.length, losses: losses.length }
}
export type Timeline = ReturnType<typeof timeline>

export function rangeStart(data: Timeline, months: number) {
  const last = data.curve.length - 1
  if (!months) return 0
  const end = new Date(data.curve[last].date)
  // Clip month ends before subtracting (e.g. March 31 -> Feb 28).
  const boundary = new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth() - months + 1, 0))
  boundary.setUTCDate(Math.min(end.getUTCDate(), boundary.getUTCDate()))
  const first = data.curve.findIndex(point => point.date > boundary.toISOString().slice(0, 10))
  return first < 0 ? 0 : Math.max(0, Math.min(first, last - 1))
}

// Merge nearby dates into one selectable group before drawing. The chooser lists
// the exact date and side of each fill and keeps same-day sells before buys.
export function groupFills<T>(events: Event<T>[], first: number, x: (i: number) => number, spacing: number) {
  const groups: Event<T>[][] = []
  for (const event of events) {
    if (event.index < first) continue
    const group = groups.at(-1)
    if (group && x(event.index) - x(group[0].index) < spacing) group.push(event)
    else groups.push([event])
  }
  return groups
}
