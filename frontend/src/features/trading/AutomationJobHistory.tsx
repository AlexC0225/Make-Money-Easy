import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { api } from '../../api'
import { jobStatusLabel, jobTime } from '../../shared/jobStatus'
import { HoldingAssessment } from './HoldingAssessment'
import { ExecutionIdentityDetails } from './ExecutionIdentityDetails'
import { PaperPolicyDetails } from './PaperPolicyDetails'
import { Panel } from '../../shared/ui/Panel'
import { QueryStatus } from '../../shared/ui/QueryStatus'

function failureReason(reason?: string | null) {
  if (reason === 'execution_interrupted') return '執行程序中斷；下列已完成的成交與明細仍保留。同一執行識別會讀回已完成結果，未完成部分可重試。'
  if (reason === 'execution_failed') return '執行未完成；已提交的結果仍保留，請查看明細。'
  if (reason === 'no_enabled_plan') return '這次沒有執行策略計畫，請確認計畫已啟用。'
  if (reason === 'non_trading_day') return '非交易日，已略過執行。'
  return reason
}

export function AutomationJobHistory({ ownerId }: { ownerId: number }) {
  const [params, setParams] = useSearchParams()
  const runId = params.get('automation_run')
  const offset = Math.max(0, Number(params.get('automation_offset')) || 0)
  const list = useQuery({ queryKey: ['automation-jobs', ownerId, offset], queryFn: () => api.listAutomationJobs(offset),
    refetchInterval: 5000, staleTime: 5000, retry: false })
  const detail = useQuery({ queryKey: ['automation-job', ownerId, runId], queryFn: () => api.getAutomationJob(runId!),
    enabled: Boolean(runId), retry: false,
    refetchInterval: (query) => query.state.data?.status === 'running' ? 1000 : false })
  function select(key: string, value: string) {
    setParams((current) => { const next = new URLSearchParams(current); next.set(key, value); return next })
  }
  const job = detail.data
  return <Panel title="策略任務歷史" subtitle="先檢查持倉，再處理入場候選">
    <section aria-label="策略任務歷史">
      <QueryStatus query={list} label="策略任務歷史" />
      {list.data?.length === 0 ? <p>尚無策略執行任務。</p> : null}
      {list.data?.map((row) => <div key={row.run_id}>
        <p>{jobTime(row.started_at)} · {jobStatusLabel(row.status)} · 成交 {row.counts.applied} · 失敗 {row.counts.failed}</p>
        <button type="button" className="ghost-button" onClick={() => select('automation_run', row.run_id)}>查看策略結果</button>
      </div>)}
      <div className="inline-actions">
        <button type="button" className="ghost-button" disabled={offset === 0} onClick={() => select('automation_offset', String(Math.max(0, offset - 20)))}>較新策略任務</button>
        <button type="button" className="ghost-button" disabled={!list.data || list.data.length < 20} onClick={() => select('automation_offset', String(offset + 20))}>較早策略任務</button>
      </div>
    </section>
    {runId ? <section aria-label="策略任務詳情">
      <QueryStatus query={detail} label="策略任務詳情" />
      {job ? <>
        <h3>{jobStatusLabel(job.status)}</h3>
        <p>任務識別：{job.run_id}</p>
        <p>{jobTime(job.started_at)}</p>
        <p>評估 {job.counts.evaluated} · 符合條件 {job.counts.eligible} · 成交 {job.counts.applied} · 跳過 {job.counts.skipped} · 失敗 {job.counts.failed}</p>
        <p className="muted-text">符合條件代表策略產生買賣訊號；仍須通過行情、資金與持倉檢查才能成交。拒單與資料不足列入失敗；重送讀回原結果列入跳過，不算本次評估或成交。</p>
        {job.reason ? <p role={job.status === 'failed' ? 'alert' : undefined}>{failureReason(job.reason)}</p> : null}
        <div className="table-wrap"><table className="data-table">
          <thead><tr><th>代碼</th><th>檢查範圍</th><th>結果</th></tr></thead>
          <tbody>{job.execution_details.map((row, index) => <tr key={index}>
            <td>{row.code ?? '—'}</td><td>{row.evaluation_scope === 'holding' ? '持倉監控' : row.evaluation_scope === 'plan' ? '計畫檢查' : '入場候選'}</td>
            <td>{row.execution_identity?.disposition === 'replayed' ? null : row.assessment ? <HoldingAssessment assessment={row.assessment} /> : <p>{row.execution?.message}</p>}
              <ExecutionIdentityDetails identity={row.execution_identity} />
              {row.allocation?.ranking?.rank != null ? <p>入場名次 {row.allocation.ranking.rank} · 條件分數 {row.allocation.ranking.score}</p> : row.allocation?.phase === 'entry' ? <p>未取得入場名次；{row.allocation.ranking?.reason}</p> : null}
              <PaperPolicyDetails execution={row.execution_policy} allocation={row.allocation?.policy} />
            </td>
          </tr>)}</tbody>
        </table></div>
      </> : null}
    </section> : null}
  </Panel>
}
