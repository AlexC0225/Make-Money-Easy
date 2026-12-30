import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { MinutePreflights } from './MinutePreflights'
import { minuteStatusLabels } from './minuteData'

const fieldLabels: Record<string, string> = {
  history_range: '歷史範圍', frequency: '資料頻率', stock_scope: '股票範圍',
  timezone: '時區與時間語意', adjustment: '價格調整', rate_limits: '限流與額度',
  retention_permission: '保存權限', member_sharing_permission: '成員共用權限', cost_conditions: '成本條件',
}

export function MinuteDataCapabilities() {
  const query = useQuery({ queryKey: ['minute-source-capabilities'], queryFn: api.getMinuteSourceCapabilities,
    staleTime: 60_000, retry: false })
  return <section aria-label="分鐘資料來源能力">
    <h3>分鐘資料來源能力</h3>
    <QueryStatus query={query} label="分鐘來源能力" />
    {query.data ? <>
      <strong>{minuteStatusLabels[query.data.status]}</strong>
      <p>{query.data.reason}</p>
      <p>官方文件能力盤點，不代表此工作區已有存取或保存授權。</p>
      {query.data.sources.map((source) => <details key={source.id}>
        <summary>{source.name}</summary>
        <p>公開文件複核日期：{source.checked_on}；尚未驗證本工作區帳戶與樣本。</p>
        <dl>{Object.entries(source.fields).map(([key, field]) => <div key={key}>
          <dt>{fieldLabels[key] ?? key}</dt>
          <dd><p>{field.value}</p><a href={field.source_url} target="_blank" rel="noreferrer">{fieldLabels[key] ?? key}官方依據</a></dd>
        </div>)}</dl>
      </details>)}
    </> : null}
    <MinutePreflights />
  </section>
}
