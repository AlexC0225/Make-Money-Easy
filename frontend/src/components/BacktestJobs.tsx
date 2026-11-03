import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { withResearchContext } from '../lib/researchNavigation'
import { api } from '../api'
import type { BacktestJob } from '../types/api'
import { CandidateSourceLink } from './CandidateSourceLink'
import { Panel } from './Panel'
import { QueryStatus } from './QueryStatus'

const statusLabels = { queued: '排隊中', running: '執行中', succeeded: '已完成', failed: '失敗' }

function jobTime(value: string) {
  return `${new Date(value).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false })}（台灣時間）`
}

export function BacktestJobDetails({ job, retry, retryNew, pending, error }: {
  job: BacktestJob; retry: () => void; retryNew: () => void; pending: boolean; error?: string
}) {
  const context = new URLSearchParams(job.request.codes.length === 1 ? { symbol: job.request.codes[0] } : undefined)
  return <section className="info-card" aria-label="回測任務詳情">
    <h3>回測任務</h3>
    <p>任務識別：{job.id}</p>
    <p role="status">{statusLabels[job.status]}</p>
    <p>{job.request.strategy_name} / {job.request.codes.join('、')}</p>
    <p>要求區間：{job.request.start_date} ～ {job.request.end_date}</p>
    <p>提交時間：{jobTime(job.created_at)}</p>
    {job.source_candidate ? <p><CandidateSourceLink source={job.source_candidate} /></p> : null}
    {job.status === 'queued' || job.status === 'running' ? <p>可以離開此頁，稍後由任務清單或此網址查看結果。</p> : null}
    {job.error_message ? <p role="alert">{job.error_message}（{job.error_code}）</p> : null}
    {job.source_job_id ? <p>此次重試保留原條件與行情。<Link to={withResearchContext(`/backtests?job=${job.source_job_id}`, context, job.source_candidate)}>原失敗任務</Link></p> : null}
    {job.status === 'failed' ? <button type="button" className="secondary-button" disabled={pending} onClick={retry}>
      {pending ? '提交重試中…' : '重試此任務'}
    </button> : null}
    {job.status === 'failed' ? <button type="button" className="ghost-button" disabled={pending} onClick={retryNew}>建立另一次重試</button> : null}
    {error ? <p role="alert">{error}</p> : null}
    {job.result_id !== null ? <Link to={withResearchContext(`/backtests/${job.result_id}`, context, job.source_candidate)}>查看結果</Link> : null}
  </section>
}

export function BacktestJobs({ ownerId }: { ownerId: number | null }) {
  const [search, setSearch] = useSearchParams()
  const beforeId = search.get('jobs_before') ?? undefined
  const pageSize = 20
  const jobs = useQuery({ queryKey: ['backtest-jobs', ownerId, beforeId], queryFn: () => api.listBacktestJobs(pageSize + 1, beforeId),
    refetchInterval: 2000, staleTime: 2000, retry: false })
  const page = (jobs.data ?? []).slice(0, pageSize)
  function changePage(cursor?: string) {
    const next = new URLSearchParams(search)
    if (cursor) next.set('jobs_before', cursor)
    else next.delete('jobs_before')
    setSearch(next)
  }
  return <Panel title="回測任務" subtitle="每頁 20 筆提交">
    <QueryStatus query={jobs} label="回測任務" />
    <button type="button" className="ghost-button" disabled={!beforeId || jobs.isFetching} onClick={() => changePage()}>最新任務</button>
    <button type="button" className="ghost-button" disabled={!jobs.data || jobs.data.length <= pageSize || jobs.isFetching}
      onClick={() => changePage(page.at(-1)?.id)}>較早任務</button>
    {jobs.data?.length === 0 ? <p>尚未提交回測任務。</p> : null}
    {page.map((job) => <div className="info-card" key={job.id}>
      <p>{job.request.strategy_name} / {job.request.codes.join('、')} · {statusLabels[job.status]}</p>
      <p>{job.request.start_date} ～ {job.request.end_date} · {jobTime(job.created_at)}</p>
      <Link to={withResearchContext(`/backtests?job=${job.id}`, new URLSearchParams(job.request.codes.length === 1 ? { symbol: job.request.codes[0] } : undefined), job.source_candidate)}>開啟任務</Link>
      {job.result_id !== null ? <> · <Link to={withResearchContext(`/backtests/${job.result_id}`, new URLSearchParams(job.request.codes.length === 1 ? { symbol: job.request.codes[0] } : undefined), job.source_candidate)}>查看結果</Link></> : null}
    </div>)}
  </Panel>
}
