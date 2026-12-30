import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { isApiError, request } from '../../api/client'
import { useAssetScope, type AssetScope } from './assetScope'
import { useSession } from '../../shared/session/session'
import type { AssetOwner, Currency } from './assetTypes'
import './ShareHistory.css'

const labels = ['待確認', '買進', '賣出', '移轉', '拆併股或配股', '資料更正'] as const
const accounts = ['CCC', 'YA'] as const
const timeFormat = new Intl.DateTimeFormat('zh-TW', {
  timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
  hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit',
})

type Holding = { currency: Currency; symbol: string; shares: string }
type Change = {
  id: string
  owner: AssetOwner
  currency: Currency
  symbol: string
  imported_at: string
  previous_at: string
  before: string | null
  after: string | null
  delta: string | null
  annotation: typeof labels[number]
}
type History = {
  count: number
  baseline: { imported_at: string; positions: Record<AssetOwner, Holding[]> } | null
  latest_at: string | null
  sheet_modified_at: string | null
  events: Change[]
}

function timestamp(stamp: string) {
  return timeFormat.format(new Date(stamp))
}

// Keep exact share counts, including fractional changes beyond JS number precision.
function shares(value: string | null) {
  if (value === null) return '未列出'
  const [whole, decimals = ''] = value.split('.')
  const fraction = decimals.replace(/0+$/, '')
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (fraction ? '.' + fraction : '') + ' 股'
}

function difference(change: Change) {
  if (change.delta === null) return change.after === null ? '缺列，待核對' : '前次未列出'
  return change.delta.startsWith('-') ? '−' + shares(change.delta.slice(1)) : '+' + shares(change.delta)
}

function market(currency: Currency) {
  return currency === 'TWD' ? '台股' : '美股'
}

function Baseline({ data, scope, expanded }: { data: NonNullable<History['baseline']>; scope: AssetScope; expanded: boolean }) {
  return <details className="sh-box sh-baseline" open={expanded}>
    <summary>首次同步股數 <time dateTime={data.imported_at}>{timestamp(data.imported_at)}</time></summary>
    <div className="sh-accounts">
      {accounts.filter(owner => scope === 'both' || scope === owner).map(owner => {
        const rows = data.positions[owner]
        return <section key={owner} aria-label={owner + ' 基準股數'}>
          <h3>{owner}</h3>
          {rows.length ? <dl>{rows.map(row => <div key={row.currency + row.symbol}>
            <dt>{row.symbol} <small>{market(row.currency)}</small></dt>
            <dd>{shares(row.shares)}</dd>
          </div>)}</dl> : <p>沒有可辨識的股數紀錄。</p>}
        </section>
      })}
    </div>
  </details>
}

export function ShareHistory() {
  const [scope, setScope] = useAssetScope()
  const { user, localPersonalMode } = useSession()
  const client = useQueryClient()
  const queryKey = ['personal-assets', 'history', user?.id] as const
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => request<History>('/personal-assets/history', { signal, cache: 'no-store' }),
    enabled: !!user && localPersonalMode,
    retry: false, gcTime: 0, refetchOnWindowFocus: 'always', refetchInterval: 60_000,
  })
  const note = useMutation({
    mutationFn: ({ event, value }: { event: Change; value: string }) =>
      request<Pick<Change, 'id' | 'annotation'>>('/personal-assets/history/annotation', {
        method: 'PUT', body: JSON.stringify({ id: event.id, expected: event.annotation, annotation: value }),
      }),
    onSuccess: update => {
      client.setQueryData<History>(queryKey, data => data && ({
        ...data, events: data.events.map(row => row.id === update.id ? { ...row, ...update } : row),
      }))
    },
    onSettled: () => client.invalidateQueries({ queryKey }),
  })
  const denied = [query.error, note.error].some(error => isApiError(error) && [401, 403].includes(error.status))
  const data = !denied && user && localPersonalMode ? query.data : null
  const events = data?.events.filter(row => scope === 'both' || row.owner === scope) ?? []
  return <div className="share-history">
    <header className="sh-row">
      <div className="sh-title">
        <h1>股數紀錄</h1>
        <div className="sh-scope" role="group" aria-label="股數紀錄帳戶">
          {[...accounts, 'both' as const].map(key => <button key={key} type="button" aria-pressed={scope === key}
            onClick={() => setScope(key)}>{key === 'both' ? '一起' : key}</button>)}
        </div>
      </div>
      <button className="sh-refresh" type="button" disabled={query.isFetching}
        onClick={() => void query.refetch()}>
        {data?.latest_at ? '最近同步 ' + timestamp(data.latest_at) : '重新讀取股數紀錄'}
        <RefreshCw size={15} aria-hidden="true" />
      </button>
    </header>
    {query.isPending && <p role="status">正在讀取股數紀錄…</p>}
    {query.isError && <p role="alert">股數紀錄讀取失敗。{data ? '下方保留上次成功讀取的紀錄。' : query.error.message}</p>}
    {data && !data.baseline && <div className="sh-box" role="status">
      <h2>尚無股數紀錄</h2><p>首次同步會保存各帳戶的基準股數，從第二次同步起比對異動。</p>
    </div>}
    {data?.baseline && <>
      <div className="sh-intro">
        <section className="sh-box">
          <h2>已同步 {data.count} 次</h2>
          <p>同一帳戶的同一檔股票先加總，再依幣別比對相鄰兩次的股數。CCC 與 YA 分開計算。</p>
          <small>{data.sheet_modified_at ? '原表修改 ' + timestamp(data.sheet_modified_at) : '此次匯入未提供原表修改時間'}</small>
        </section>
        <section className="sh-box">
          <h2>只記錄看得見的變化</h2>
          <p>填 0 代表股數歸零，缺列則保留待核對。股數相同時無法辨識期間內的買賣，也無法推算成本和損益。</p>
        </section>
      </div>
      <section className="sh-box" aria-label="股數異動">
        <div className="sh-row">
          <h2>股數異動</h2><small>顯示台北同步時間，成交時間未知</small>
        </div>
        {!events.length && <p role="status">{data.count === 1
          ? '已建立基準，下次同步後就能比對股數。' : '所選帳戶在相鄰兩次同步間沒有股數異動。'}</p>}
        {events.map(event => <div className="sh-event" key={event.id}>
          <div><strong>{event.owner}</strong><time dateTime={event.imported_at}>{timestamp(event.imported_at)}</time></div>
          <div><strong>{event.symbol}</strong><small>{market(event.currency)} · {event.currency}</small></div>
          <div>
            <strong className={event.delta === null ? 'sh-unknown' : 'sh-amount'}>{difference(event)}</strong>
            <small title={'前次同步 ' + timestamp(event.previous_at)}>{shares(event.before)} → {shares(event.after)}</small>
          </div>
          <select aria-label={event.owner + ' ' + event.symbol + ' 異動註記 ' + timestamp(event.imported_at)}
            disabled={note.isPending || query.isError}
            value={note.isPending && note.variables.event.id === event.id ? note.variables.value : event.annotation}
            onChange={e => note.mutate({ event, value: e.target.value })}>
            {labels.map(label => <option key={label}>{label}</option>)}
          </select>
        </div>)}
        {events.length > 0 && <small className="sh-caption">註記由你選填，只保存在本機。變更註記不會修改股數或建立交易。</small>}
        {note.isError && <p role="alert">註記未儲存。{note.error.message}</p>}
        {note.isSuccess && <small role="status">已儲存註記。</small>}
      </section>
      <Baseline data={data.baseline} scope={scope} expanded={!events.length} />
    </>}
  </div>
}
