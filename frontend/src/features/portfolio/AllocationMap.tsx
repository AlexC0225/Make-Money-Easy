import { useRef, useState, type ReactNode } from 'react'
import type { AssetPosition, AssetSummary } from './assetTypes'

type MapProps = {
  summary: AssetSummary
  name: (position: AssetPosition) => string | undefined
  active: string | null
  selected?: string
  highlight: (symbol: string | null) => void
  select: (position: AssetPosition | null) => void
  percent: (weight: number) => string
  amount: (value: number) => string
}

type Tip = { x: number; y: number; below: boolean; description: string }

export function AllocationMap({ summary, name, active, selected, highlight, select, percent, amount }: MapProps) {
  const [tip, setTip] = useState<Tip | null>(null)
  const board = useRef<HTMLDivElement>(null)
  const { positions, cash_twd: cash, total_twd: total } = summary
  if (total <= 0 || cash < 0) {
    return <p className="pa-map-empty">總資產未大於零或現金餘額為負，無法以面積表示配置。</p>
  }
  // Flex leaves unused space if the sum of a sibling group's factors is below 1.
  const unit = Math.min(1, cash || 1, ...positions.map(p => p.value_twd || 1))

  function tile(p: AssetPosition | null) {
    const value = p?.value_twd ?? cash
    const label = p?.symbol ?? '現金'
    const title = p && p.currency === 'TWD' ? name(p) || label : label
    const ratio = percent(value / total)
    const description = [p && name(p), label, amount(value) + ' TWD', ratio].filter(Boolean).join(' · ')
    const lit = (active ?? selected) === label
    const enter = (el: HTMLElement) => {
      highlight(label)
      const rect = el.getBoundingClientRect()
      const container = board.current!.getBoundingClientRect()
      const below = rect.top < 85
      const margin = Math.min(container.width / 2, 133)
      const center = rect.left + rect.width / 2 - container.left
      setTip({ description, below, x: Math.max(margin, Math.min(center, container.width - margin)),
        y: (below ? rect.bottom : rect.top) - container.top })
    }
    const leave = () => { highlight(null); setTip(null) }
    return <button type="button" style={{ flexGrow: value / unit }} aria-label={description}
      className={`pa-tile pa-${p?.currency ?? 'cash'}${value >= total * .135 ? ' pa-big' : ''}${lit ? ' pa-lit' : ''}`}
      onMouseEnter={event => enter(event.currentTarget)} onMouseLeave={leave}
      onFocus={event => enter(event.currentTarget)} onBlur={leave}
      onClick={() => { leave(); select(p) }}>
      {title === label ? <b>{title}</b> : <>
        <b className="pa-map-name">{title}</b><b className="pa-map-code">{label}</b>
      </>}
      <span>{ratio}</span>
    </button>
  }

  // Split each market near half its weight, alternating axes. No minimum tile
  // size or fixed gaps: even fractional shares must not inflate the total area.
  function split(rows: AssetPosition[], vertical = false): ReactNode {
    if (!rows.length) return null
    if (rows.length === 1) return tile(rows[0])
    const sum = rows.reduce((acc, row) => acc + row.value_twd, 0)
    let weight = rows[0].value_twd
    let pivot = 1
    while (pivot < rows.length - 1 && weight + rows[pivot].value_twd / 2 < sum / 2) {
      weight += rows[pivot++].value_twd
    }
    return <div className={vertical ? 'pa-node pa-column' : 'pa-node'} style={{ flexGrow: sum / unit }}>
      {split(rows.slice(0, pivot), !vertical)}
      {split(rows.slice(pivot), !vertical)}
    </div>
  }

  const tw = positions.filter(p => p.currency === 'TWD')
  const us = positions.filter(p => p.currency === 'USD')
  return <div className="pa-map" role="group" aria-label="各部位占總資產比例" ref={board}>
    {split(tw)}
    {(us.length > 0 || cash > 0) && <div className="pa-node pa-foreign" style={{ flexGrow: (summary.us_stocks_twd + cash) / unit }}>
      {split(us)}
      {cash > 0 && tile(null)}
    </div>}
    {tip && active && <span className={`pa-tip${tip.below ? ' pa-below' : ''}`} aria-hidden="true"
      style={{ left: tip.x, top: tip.y }}>{tip.description}</span>}
  </div>
}
