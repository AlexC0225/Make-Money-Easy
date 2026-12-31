import { Link } from 'react-router-dom'
import { useMarketEvents, type CompanyEvent } from './coverage'

const filters = ['全部', '營運', '重大訊息'] as const
const category = (row: CompanyEvent) => row.category === '營運' || row.subject.includes('營收') ? '營運' : '重大訊息'
const stamp = new Intl.DateTimeFormat('zh-TW', {
  month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Asia/Taipei',
})

function Story({ item }: { item: CompanyEvent }) {
  return <details className="pulse-story">
    <summary>
      <small><time dateTime={item.announced_at}>{stamp.format(new Date(item.announced_at))}</time>&emsp;{item.category}</small>
      <strong>{item.name} <small>{item.symbol}</small></strong>
      <span>{item.subject}</span>
      <span className="pulse-open">展開核對</span><span className="pulse-shut">收起</span>
    </summary>
    <p role="region" aria-label="公告全文" tabIndex={0}>{item.description || '本則公告未提供說明。'}</p>
    <div className="pulse-row">
      <small>{item.origin === 'archive' ? '本機存檔' : '證交所日報'} · 出表 {item.published} · 取得 {stamp.format(new Date(item.fetched_at))}</small>
      <a href={item.source} target="_blank" rel="noreferrer">公告來源 ↗</a>
      <Link to={'/research?view=chart&symbol=' + encodeURIComponent(item.symbol)}>個股判讀 →</Link>
      {category(item) === '營運' && <Link to={'/research?view=revenue&symbol=' + encodeURIComponent(item.symbol)}>核對基本面 →</Link>}
    </div>
  </details>
}

export function PulseEvents({ value, onChange }: { value: string | null; onChange: (value: string) => void }) {
  const filter = filters.find(key => key === value) ?? '全部'
  const { data, isPending, isError, isFetching, refetch } = useMarketEvents()
  const rows = data?.rows.filter(row => filter === '全部' || filter === category(row)).slice(0, 3) ?? []
  return <div className="pulse-events">
    <div className="pulse-row">
      <h2>最新事件</h2>
      <div className="pulse-row" role="group" aria-label="依公告主旨篩選">
        {filters.map(key => <button type="button" key={key} aria-pressed={key === filter}
          onClick={() => onChange(key === '全部' ? '' : key)}>{key}</button>)}
      </div>
      <small className="pulse-end">上市公司 · 近七日依發言時間排序</small>
    </div>
    {isPending && <p role="status">正在核對上市公司公告…</p>}
    {isError && <div className="pulse-row" role="status">
      <span className="close-warn">事件來源暫時無法使用。{data && '以下為先前讀取的公告。'}</span>
      <button type="button" disabled={isFetching} onClick={() => refetch()}>重試事件</button>
    </div>}
    {data && <>
      {(data.warning || !data.live_available) && <p className="close-warn" role="status">
        {data.warning || '無法核對最新公告，僅顯示本機存檔。'}
      </p>}
      {rows.map(item => <Story key={item.symbol + item.announced_at + item.subject} item={item} />)}
      {!rows.length && data.live_available && <p>已收錄的公告中沒有符合此分類的項目。</p>}
    </>}
    <div className="pulse-row pulse-more">
      <Link to="/research?view=disclosures&personal=0">查看全部公告 →</Link>
    </div>
  </div>
}
