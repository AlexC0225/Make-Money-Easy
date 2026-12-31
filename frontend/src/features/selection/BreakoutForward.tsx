import { useState } from 'react'
import { stages, useForward, type Forward } from './breakout'
import { TradeDetail } from './BreakoutTrades'
import { errorText, stamp } from './ideaFeed'
import { number, pct } from '../strategies/timeline/timeline'
import './Breakout.css'

type Entry = Forward['rows'][number]
type Props = { code?: string; onStudy?: (entry: Entry) => void }

function Entries({ data, code, onStudy, searching }: Props & { data: Forward; searching: boolean }) {
  const {counts, performance} = data
  return <>
    {data.issue && <p role="alert">{data.issue}</p>}
    {!data.total ? !data.issue && (searching ? <p>找不到相符紀錄。</p>
      : <p>{code ? '這檔股票還沒有事先記錄的訊號。' : '還沒有事先記錄的訊號。'}系統會在收盤後自動記錄，不回填開盤後才看到的機會。</p>) : <>
      <p>{searching ? '符合搜尋' : '累積'} {data.total} 次&emsp;待核對開盤 {counts.pending ?? 0}&emsp;持有 {(counts.open ?? 0) + (counts.exit_pending ?? 0)}&emsp;已賣出 {counts.closed ?? 0}&emsp;未買入 {counts.skipped ?? 0}</p>
      {performance && performance.closed_count > 0 && <p>
        現行規則已完成 {performance.closed_count} 筆&emsp;勝率 <b>{pct(performance.win_rate)}</b>&emsp;單筆平均 <b>{pct(performance.mean_return)}</b>&emsp;單筆最低 <b>{pct(performance.worst_return)}</b>
      </p>}
      {performance && performance.closed_count < (counts.closed ?? 0) && <small>統計已排除舊版規則、資料或成交有疑慮的交易。</small>}
      {data.rows.map(row => <details className="bo-entry" key={row.code + row.signal_date + row.version}>
        <summary>
          <small>{row.signal_date}</small>
          <span>{row.code} {row.name}</span>
          <span>{stages[row.status]}{(row.unchecked_days > 0 || row.volume_conflicts > 0 || !!row.exit_misses?.length) && ' · 待核對'}</span>
          <span>{row.pnl == null ? '—' : (row.sell_date ? '' : '未實現 ') + number(row.pnl, 2, true) + ' 元'}</span>
        </summary>
        <small>首次記錄 {row.first_seen.slice(0, 4)} / {stamp(row.first_seen)}（台北） · 預定開盤 {row.planned_entry ?? '待核對'} · {row.version}</small>
        <TradeDetail item={row}/>
        {row.unchecked_days > 0 && <p className="close-warn">有 {row.unchecked_days} 天無法判斷退出條件。</p>}
        {row.volume_conflicts > 0 && <p className="close-warn">模擬成交數量超出當日成交量，結果不可靠。</p>}
        <div className="bo-row">
          {/^https:\/\//.test(row.source) && <a href={row.source} target="_blank" rel="noopener noreferrer">日線來源 ↗</a>}
          {onStudy && <button type="button" onClick={() => onStudy(row)}>同條件回測</button>}
        </div>
      </details>)}
    </>}
  </>
}

export function BreakoutForward({ code, onStudy }: Props) {
  const [filter, setFilter] = useState('')
  const [page, turn] = useState(0)
  const size = 6
  const search = filter.trim() || undefined
  const feed = useForward({code, search, offset: page * size, limit: size})
  const pages = Math.ceil((feed.data?.total ?? 0) / size)
  return <section className="bo-forward" aria-label="台股放量突破後續追蹤">
    <div className="bo-row">
      <h2>{code ? code + ' 的後續追蹤' : '台股放量突破 · 後續追蹤'}</h2>
      <div className="bo-nav">
        {feed.data?.as_of && <small>日線至 {feed.data.as_of}</small>}
        {!code && <input type="search" aria-label="搜尋追蹤訊號" placeholder="名稱或代碼" maxLength={32}
          value={filter} onChange={e => { setFilter(e.target.value); turn(0) }}/>}
        <button type="button" disabled={feed.isFetching} onClick={() => void feed.refetch()}>更新追蹤紀錄</button>
      </div>
    </div>
    <small>自動記錄所有符合條件的台股，含略過或未關注的股票。每筆獨立用 10 萬元的 10% 模擬，與個人帳戶分開計算。</small>
    {feed.isPending ? <p role="status">讀取後續追蹤…</p> : feed.isError
      ? <p role="alert">無法讀取後續追蹤。{errorText(feed.error)}</p>
      : <Entries data={feed.data} code={code} onStudy={onStudy} searching={!!search}/>}
    {(pages > 1 || page > 0) && <div className="bo-nav">
      <button type="button" disabled={!page} onClick={() => turn(page - 1)}>上一頁</button>
      <small>{page + 1} / {pages || '…'}</small>
      <button type="button" disabled={page + 1 >= pages} onClick={() => turn(page + 1)}>下一頁</button>
    </div>}
  </section>
}
