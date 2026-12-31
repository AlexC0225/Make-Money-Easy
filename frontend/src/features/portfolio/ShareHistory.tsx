import { useMutation, useQueryClient } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { isApiError, request } from '../../api/client'
import { useAssetScope, type AssetScope } from './assetScope'
import { labels, shares, useShareHistory, type Change, type History } from './shareHistoryData'
import type { Currency } from './assetTypes'
import './ShareHistory.css'

const accounts = ['CCC', 'YA'] as const
const timeFormat = new Intl.DateTimeFormat('zh-TW', {
  timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
  hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit',
})

function timestamp(stamp: string) {
  return timeFormat.format(new Date(stamp))
}

function difference(change: Change) {
  if (change.delta === null) return change.after === null ? '本次未列出' : '前次未列出'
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
  const [editing, setEditing] = useState(false)
  const { query, queryKey, user, localPersonalMode } = useShareHistory()
  const client = useQueryClient()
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
            onClick={() => { setEditing(false); setScope(key) }}>{key === 'both' ? '一起' : key}</button>)}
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
      <section className="sh-box" aria-label="股數異動">
        <div className="sh-row">
          <h2>股數異動</h2>
          {events.length > 0 && <button className="sh-edit" type="button" aria-expanded={editing}
            onClick={() => setEditing(!editing)}>{editing ? '收起註記選單' : '編輯註記（選填）'}</button>}
        </div>
        {events.length > 0 && <>
          <p>同步時自動記錄股數變化，無需逐筆確認。下方顯示同步時間（台北）。</p>
          {editing && <small>選取後自動儲存於本機。註記不會修改股數或建立交易。</small>}
        </>}
        {!events.length && <p role="status">{data.count === 1
          ? '已建立基準，下次同步後就能比對股數。' : '所選帳戶在相鄰兩次同步間沒有股數異動。'}</p>}
        {events.map(event => <div className="sh-event" key={event.id}>
          <div><strong>{event.owner}</strong><time dateTime={event.imported_at}>{timestamp(event.imported_at)}</time></div>
          <div><strong>{event.symbol}</strong><small>{market(event.currency)} · {event.currency}</small></div>
          <div>
            <strong className={event.delta === null ? 'sh-unknown' : 'sh-amount'}>{difference(event)}</strong>
            <small title={'前次同步 ' + timestamp(event.previous_at)}>{shares(event.before)} → {shares(event.after)}</small>
          </div>
          <div className="sh-note">
            {editing ? <select aria-label={event.owner + ' ' + event.symbol + ' 異動註記 ' + timestamp(event.imported_at)}
              disabled={note.isPending || query.isError}
              value={note.isPending && note.variables.event.id === event.id ? note.variables.value : event.annotation}
              onChange={e => note.mutate({ event, value: e.target.value })}>
              {labels.map(label => <option key={label} value={label}>{label === '待確認' ? '不加註記' : label}</option>)}
            </select> : event.annotation !== '待確認' && <small>註記 · {event.annotation}</small>}
            {note.variables?.event.id === event.id && <>
              {note.isPending && <small role="status">儲存中…</small>}
              {note.isError && <small role="alert">註記未儲存。{note.error.message}</small>}
              {note.isSuccess && note.data.annotation === event.annotation && <small role="status">已儲存註記。</small>}
            </>}
          </div>
        </div>)}
        {note.isError && !events.some(event => event.id === note.variables.event.id) &&
          <p role="alert">註記未儲存。{note.error.message}</p>}
      </section>
      <details className="sh-box">
        <summary>同步與計算方式 <small>已同步 {data.count} 次</small></summary>
        <p>每個帳戶依代號和幣別加總股數，再比對相鄰兩次同步的結果。原表明列 0 股才代表歸零，未列出時無法計算差額。</p>
        <p>股數變化無法反映期間內的每筆買賣、成交時間、成本或損益。</p>
        <small>{data.sheet_modified_at ? '原表修改 ' + timestamp(data.sheet_modified_at) : '此次匯入未提供原表修改時間'}</small>
      </details>
      <Baseline data={data.baseline} scope={scope} expanded={!events.length} />
    </>}
  </div>
}
