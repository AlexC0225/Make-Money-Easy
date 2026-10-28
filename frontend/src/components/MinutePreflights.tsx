import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import { useSession } from '../lib/session'
import { jobTime } from '../lib/jobStatus'
import { minuteStatusLabels } from '../lib/minuteData'
import { QueryStatus } from './QueryStatus'
import { MinuteSampleQuality } from './MinuteSampleQuality'

export function MinutePreflights() {
  const { user } = useSession()
  const queryClient = useQueryClient()
  const [codes, setCodes] = useState('2330,6488')
  const [firstDate, setFirstDate] = useState('')
  const [secondDate, setSecondDate] = useState('')
  const list = useQuery({ queryKey: ['minute-preflights'], queryFn: api.listMinutePreflights, staleTime: 60_000, retry: false })
  const run = useMutation({ mutationFn: api.runMinutePreflight,
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: ['minute-preflights'] }) } })
  return <section aria-label="分鐘資料預檢">
    <h3>有限樣本預檢</h3>
    <p>最多檢查 2 檔股票各 2 日；小範圍樣本不代表完整歷史覆蓋。</p>
    {user?.is_admin ? <form onSubmit={(event) => {
      event.preventDefault()
      run.mutate({ codes: codes.trim().toUpperCase().split(/[\s,，、]+/).filter(Boolean), dates: [firstDate, secondDate].filter(Boolean) })
    }}>
      <label>分鐘預檢股票<input aria-label="分鐘預檢股票" value={codes} onChange={(event) => setCodes(event.target.value)} required /></label>
      <label>第一個樣本日期<input aria-label="第一個樣本日期" type="date" value={firstDate} onChange={(event) => setFirstDate(event.target.value)} required /></label>
      <label>第二個樣本日期<input aria-label="第二個樣本日期" type="date" value={secondDate} onChange={(event) => setSecondDate(event.target.value)} /></label>
      <button type="submit" disabled={run.isPending}>{run.isPending ? '正在檢查…' : '檢查來源與樣本'}</button>
      {run.error ? <p role="alert">{run.error.message}</p> : null}
    </form> : <p>請管理者發起來源與樣本檢查；成員可查看共用市場報告。</p>}
    <QueryStatus query={list} label="分鐘預檢報告" />
    {list.data?.length === 0 ? <p>尚無分鐘預檢報告。</p> : null}
    {list.data?.map((report) => <article key={report.id} aria-label="分鐘預檢報告" className="info-card">
      <h4>{jobTime(report.created_at)}</h4>
      <strong>{minuteStatusLabels[report.status]}</strong>
      <p>{report.reason}</p>
      <p>股票：{report.request.codes.join('、')}</p>
      <p>日期：{report.request.dates.join('、')}</p>
      <p>外部行情檢查：{report.external_check_performed ? '已執行，請檢視樣本結果' : '未執行'}</p>
      <p>真實資料保存：{report.ready_for_retention ? '此範圍已通過預檢' : '尚未就緒'}</p>
      <p>已檢查 {report.observations.length}／{report.request.codes.length * report.request.dates.length} 個股票日期；遇來源錯誤會停止，不自動重試。</p>
      {report.contract ? <p>時間與調整契約依據：{report.contract.reference ?? '未提供'}（部署宣告）。</p> : null}
      {report.observations.map((observation) => <section key={`${observation.code}-${observation.date}`}>
        <h5>{observation.code} · {observation.date} · {minuteStatusLabels[observation.status]}</h5>
        <p>{observation.reason}</p>
        {observation.quality ? <MinuteSampleQuality quality={observation.quality} /> : null}
      </section>)}
      {report.source_documentation ? <details><summary>本次來源文件快照</summary>
        <p>{report.source_documentation.name} · 文件複核 {report.source_documentation.checked_on}</p>
        <ul>{Object.entries(report.source_documentation.fields).map(([key, field]) => <li key={key}>
          {field.value} <a href={field.source_url} target="_blank" rel="noreferrer">官方依據</a>
        </li>)}</ul>
      </details> : null}
      <details><summary>報告識別</summary>{report.id}</details>
    </article>)}
  </section>
}
