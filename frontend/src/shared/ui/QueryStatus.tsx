import { isApiError } from '../../api/client'

type QueryState = {
  data: unknown
  error: Error | null
  isPending: boolean
  isFetching: boolean
  isStale: boolean
  dataUpdatedAt: number
  refetch: () => unknown
}

export function QueryStatus({ query, label, expires = false }: { query: QueryState; label: string; expires?: boolean }) {
  // A query may allow a background refresh immediately. Only timed views promise expiry.
  const expired = expires && query.isStale
  const hasData = query.data !== undefined
  const errorMessage = isApiError(query.error) ? query.error.message : '連線失敗，請檢查網路後重試。'
  return <div aria-label={`${label}讀取狀態`} aria-busy={query.isFetching}>
    {query.error ? <p role="alert" className="error-text">
      {hasData ? `${label}更新失敗，顯示上次成功資料。` : `${label}讀取失敗。`}{errorMessage}
    </p> : query.isPending || (query.isFetching && !hasData) ? <p role="status">正在讀取{label}…</p>
      : hasData && expired ? <p role="status">{label}已過期，顯示上次成功資料。</p> : null}
    {hasData && (query.error || expired) ? <p>
      最後成功時間：{new Date(query.dataUpdatedAt).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false })}（台灣時間）
    </p> : null}
    <button type="button" className="ghost-button" disabled={query.isFetching} onClick={() => { void query.refetch() }}>
      {query.error ? '重試' : '重新整理'}{label}
    </button>
  </div>
}
