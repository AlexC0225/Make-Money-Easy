import { useState } from 'react'
import { number, pct, price, short, type Position, type Timeline } from './timeline'

type Props = {
  positions: Position[], current?: Position, data: Timeline, first: number, width: number,
  onSelect: (item: Position) => void, onPage: (item: Position) => void
}
export function Holdings({ positions, current, data, first, width, onSelect, onPage }: Props) {
  const [list, showList] = useState(false)
  const size = 10
  const page = current ? Math.floor(positions.indexOf(current) / size) : 0
  const items = positions.slice(page * size, (page + 1) * size)
  const thin = width < 530
  const length = Math.max(1, data.curve.length - first - 1)
  const percent = (i: number) => 100 * Math.max(0, i - first) / length
  const axis = thin ? 60 : 85, edge = thin ? 54 : 74
  return <>
    <div className="tl-flex tl-switch">
      <div>
        <button aria-pressed={!list} onClick={() => showList(false)}>持有時間軸</button>
        <button aria-pressed={list} onClick={() => showList(true)}>交易清單</button>
      </div>
      {!list && <div className="tl-key"><span>買進</span><span>賣出</span><span>仍持有</span></div>}
    </div>
    {!items.length ? <p>這段時間沒有持股。</p> : list ? <div className="sv-scroll" key={page}>
      <table aria-label="逐筆交易清單"><thead><tr>
        {['股票', '買進日', '買價', '賣出日', '賣價／期末', '股數', '費稅', '損益', '報酬率'].map(h => <th key={h}>{h}</th>)}
      </tr></thead><tbody>
        {items.map(t => <tr key={t.id} className={current === t ? 'tl-selected' : ''} onClick={() => onSelect(t)}>
          <td><button>{t.buy.stock_name} {t.buy.stock_code}</button></td><td>{t.buy.date}</td><td>{number(price(t.buy), 6)}</td>
          <td>{t.sell?.date ?? '仍持有'}</td><td>{number(t.price, 6)}</td><td>{number(t.buy.quantity)}</td>
          <td>{number(t.buy.fee + t.buy.tax + (t.sell?.fee ?? 0) + (t.sell?.tax ?? 0))}</td>
          <td>{number(t.pnl, 2, true)}</td><td>{pct(t.rate)}</td></tr>)}
      </tbody></table>
    </div> : items.map(t => {
      const interval = short(t.buy.date) + ' → ' + (t.sell ? short(t.sell.date) : '持有中')
      const span = percent(t.to) - percent(t.from)
      const pixels = (width - axis - edge) * span / 100
      return <button className="tl-track" key={t.id} style={{ gridTemplateColumns: axis + 'px 1fr ' + edge + 'px' }}
        aria-pressed={current === t} onClick={() => onSelect(t)}
        aria-label={t.buy.stock_name + ' ' + t.buy.date + ' 買進，' + (t.sell ? t.sell.date + ' 賣出' : '仍持有')}>
        <strong title={t.buy.stock_name}>{t.buy.stock_name}</strong>
        <span className="tl-rail">
          <span className="tl-span" style={{ left: percent(t.from) + '%', width: span + '%' }}>
            {t.from >= first && <i/>}
            {pixels > 114 ? interval : pixels > 57 ? t.sessions + ' 日' : ''}
            <i className={t.sell ? 'sold' : 'held'}/>
          </span>
        </span>
        <span>{pct(t.rate)}</span>
      </button>
    })}
    {positions.length > size && <div className="tl-steps">
      <button disabled={!page} onClick={() => onPage(positions[(page - 1) * size])}>上一頁</button>
      {page + 1} / {Math.ceil(positions.length / size)}
      <button disabled={(page + 1) * size >= positions.length} onClick={() => onPage(positions[(page + 1) * size])}>下一頁</button>
    </div>}
    {!!items.length && <small>{list ? '點選交易列' : '點選圖上買賣標記或持有區間'}查看單筆交易。{first > 0 ? '放大只影響圖表與交易範圍，績效仍按整段計算。' : '期末仍持有的股票按最後可用價格估值。'}</small>}
  </>
}
