import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { isApiError, request } from '../../api/client'
import { formatNumber, formatPercent } from '../../shared/format'
import { Panel } from '../../shared/ui/Panel'

type Breadth = {
  as_of: string | null
  previous: string | null
  expected: string
  total: number
  compared: number
  above_ma20: number
  ma20_count: number
  turnover: number | null
  up: number
  flat: number
  down: number
  industries: { industry: string; up: number; count: number; median_return: number; turnover: number | null }[]
}

const amount = (value: number | null) => value === null ? '未齊' : `${formatNumber(Math.round(value / 1e8))} 億`

export function MarketBreadth() {
  const query = useQuery({ queryKey: ['market-breadth'], queryFn: () => request<Breadth>('/market/breadth'),
    staleTime: 60_000, retry: false })
  const data = query.data
  const error = isApiError(query.error) && query.error.status === 503 && typeof query.error.detail === 'string'
    ? query.error.detail : query.error?.message
  return <Panel title="市場總覽" subtitle="上市普通股 · 收盤分析"
    action={<button type="button" className="secondary-button" disabled={query.isFetching} onClick={() => query.refetch()}>
      {error ? '重試市場統計' : '更新統計'}
    </button>}>
    {query.isPending && <p role="status">正在讀取市場統計…</p>}
    {error && <p role="alert">{error} {data && '以下保留上次成功讀取的市場統計。'}</p>}
    {data && <>
      <div className="desk-asof">
        <strong>{data.as_of ?? '尚無確認日線'}</strong>
        <span>同日可比較 {formatNumber(data.compared)} / {formatNumber(data.total)} 檔</span>
      </div>
      {data.as_of !== data.expected && <p className="desk-warning">預期收盤日為 {data.expected}，尚無該日確認行情。以下僅供歷史觀察。</p>}
      {data.compared > 0 ? <>
        <div className="desk-metrics">
          <div><span>上漲家數占比</span><strong>{formatPercent(data.up / data.compared)}</strong>
            <small>相較 {data.previous}</small></div>
          <div><span>站上 20 日線</span><strong>{data.ma20_count ? formatPercent(data.above_ma20 / data.ma20_count) : '資料不足'}</strong>
            <small>連續 20 日有資料的 {data.ma20_count} 檔</small></div>
          <div><span>樣本成交額</span><strong>{amount(data.turnover)}</strong><small>新台幣</small></div>
        </div>
        <div className="breadth-bar" aria-hidden="true">
          <span style={{ flex: data.up }} /><span style={{ flex: data.flat }} /><span style={{ flex: data.down }} />
        </div>
        <div className="breadth-key"><span>上漲 {data.up}</span><span>平盤 {data.flat}</span><span>下跌 {data.down}</span></div>
        <h3>產業強弱</h3>
        <p>依個股單日漲跌幅中位數排序。點選產業查看該產業的精選機會，產業篩選會保留原批次排名。</p>
        <div className="desk-scroll"><table className="breadth-table">
          <thead><tr><th>產業</th><th>漲跌中位數</th><th>上漲 / 樣本</th><th>成交額</th></tr></thead>
          <tbody>{data.industries.map(row => <tr key={row.industry}>
            <td><Link to={`/research?view=candidates&candidate_industry=${encodeURIComponent(row.industry)}`}>{row.industry}</Link></td>
            <td className={row.median_return > 0 ? 'desk-up' : row.median_return < 0 ? 'desk-down' : ''}>
              {row.median_return > 0 ? '+' : ''}{formatPercent(row.median_return)}</td>
            <td>{row.up} / {row.count}</td><td>{amount(row.turnover)}</td>
          </tr>)}</tbody>
        </table></div>
        <small>只計入兩日均有確認收盤且有成交的上市股票。採原始價，除權息可能影響漲跌幅。統計不代表指數報酬或法人淨買賣。</small>
      </> : <p>還沒有兩個相鄰交易日的完整樣本。背景同步後請更新統計。</p>}
    </>}
  </Panel>
}
