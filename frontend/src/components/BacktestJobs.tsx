import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api'
import type { BacktestJob } from '../types/api'
import { Panel } from './Panel'
import { QueryStatus } from './QueryStatus'

const statusLabels = { queued: '排隊中', running: '執行中', succeeded: '已完成', failed: '失敗' }

export function BacktestJobDetails({ job }: { job: BacktestJob }) {
  return <section className="info-card" aria-label="回測任務詳情">
    <h3>回測任務</h3>
    <p>任務識別：{job.id}</p>
    <p role="status">{statusLabels[job.status]}</p>
    <p>{job.request.strategy_name} / {job.request.codes.join('、')}</p>
    <p>要求區間：{job.request.start_date} ～ {job.request.end_date}</p>
    <p>提交時間：{new Date(job.created_at).toLocaleString('zh-TW')}</p>
    {job.status === 'queued' || job.status === 'running' ? <p>可以離開此頁，稍後由任務清單或此網址查看結果。</p> : null}
    {job.error_message ? <p role="alert">{job.error_message}（{job.error_code}）</p> : null}
    {job.result_id !== null ? <Link to={`/backtests/${job.result_id}`}>查看結果</Link> : null}
  </section>
}

export function BacktestJobs({ ownerId }: { ownerId: number | null }) {
  const jobs = useQuery({ queryKey: ['backtest-jobs', ownerId], queryFn: api.listBacktestJobs,
    refetchInterval: 2000, staleTime: 2000, retry: false })
  return <Panel title="回測任務" subtitle="最近 20 筆提交">
    <QueryStatus query={jobs} label="回測任務" />
    {jobs.data?.length === 0 ? <p>尚未提交回測任務。</p> : null}
    {jobs.data?.map((job) => <div className="info-card" key={job.id}>
      <p>{job.request.strategy_name} / {job.request.codes.join('、')} · {statusLabels[job.status]}</p>
      <p>{job.request.start_date} ～ {job.request.end_date} · {new Date(job.created_at).toLocaleString('zh-TW')}</p>
      <Link to={`/backtests?job=${job.id}`}>開啟任務</Link>
      {job.result_id !== null ? <> · <Link to={`/backtests/${job.result_id}`}>查看結果</Link></> : null}
    </div>)}
  </Panel>
}
