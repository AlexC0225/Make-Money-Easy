import { useQuery } from '@tanstack/react-query'
import { useJobHistory } from '../../shared/ui/useJobHistory'
import { api } from '../../api'
import { jobStatusLabel, jobTime } from '../../shared/jobStatus'
import { useSession } from '../../shared/session/session'
import { Panel } from '../../shared/ui/Panel'
import { QueryStatus } from '../../shared/ui/QueryStatus'

const jobNames: Record<string, string> = {
  'sync-listed-history': '上市股票日線 · 本批按交易日計算',
  'sync-otc-history': '上櫃股票日線',
  'sync-stock-universe': '股票清單',
  'sync-stocks': '股票清單',
  'sync-history-range': '指定期間日線',
}

export function SyncJobHistory() {
  const { user } = useSession()
  const { runId, offset, detailRef, listRef, select } = useJobHistory('sync')
  const list = useQuery({ queryKey: ['sync-jobs', user?.id, offset], queryFn: () => api.listSyncJobs(offset),
    enabled: Boolean(user?.is_admin), refetchInterval: 5000, staleTime: 5000, retry: false })
  const detail = useQuery({ queryKey: ['sync-job', user?.id, runId], queryFn: () => api.getSyncProgress(runId!),
    enabled: Boolean(user?.is_admin && runId), retry: false,
    refetchInterval: (query) => query.state.data?.status === 'running' ? 1000 : false })
  if (!user?.is_admin) return null
  return <Panel title="同步任務歷史" subtitle="市場資料">
    <section ref={listRef} tabIndex={-1} className="job-list" aria-label="同步任務歷史">
      <QueryStatus query={list} label="同步任務歷史" />
      {list.data?.length === 0 ? <p>尚無同步任務。</p> : null}
      {list.data?.map((job) => <div className="job-line" key={job.run_id}>
        <div><strong>{jobNames[job.job_name] ?? job.job_name}</strong>
          <p>{jobTime(job.started_at)}</p></div>
        <p>{jobStatusLabel(job.status)} · <span>{job.completed_codes} / {job.total_codes}</span></p>
        <button type="button" className="ghost-button" aria-expanded={runId === job.run_id} onClick={() => select(job.run_id)}>查看同步結果</button>
      </div>)}
      <div className="inline-actions">
        <button type="button" className="ghost-button" disabled={offset === 0} onClick={() => select(null, Math.max(0, offset - 20))}>較新同步</button>
        <button type="button" className="ghost-button" disabled={!list.data || list.data.length < 20} onClick={() => select(null, offset + 20)}>較早同步</button>
      </div>
    </section>
    {runId ? <section ref={detailRef} tabIndex={-1} className="job-detail" aria-label="同步任務詳情">
      <button type="button" className="ghost-button" onClick={() => select(null)}>返回任務清單</button>
      <QueryStatus query={detail} label="同步任務詳情" />
      {detail.data ? <>
        <h3>{jobStatusLabel(detail.data.status)}</h3>
        <p>任務識別：{detail.data.run_id}</p>
        <p>已處理 {detail.data.synced_codes} · 跳過 {detail.data.skipped_codes.length} · 失敗 {detail.data.failed_codes.length} · 資料待補 {detail.data.pending_codes.length}</p>
        {detail.data.error_message && !detail.data.results.some((row) => row.reason === detail.data?.error_message) ? <p role="alert">{detail.data.error_message === 'non_trading_day' ? '今日為非交易日，已略過排程同步。' : detail.data.error_message}</p> : null}
        <div className="table-wrap"><table className="data-table"><thead><tr><th>{detail.data.job_name === 'sync-listed-history' ? '交易日或月份' : '代碼'}</th><th>結果</th><th>原因</th></tr></thead>
          <tbody>{detail.data.results.map((row, index) => <tr key={index}><td>{row.code ?? '—'}</td><td>{row.status === 'applied' ? '已寫入' : jobStatusLabel(row.status)}</td><td>{row.reason ?? '—'}</td></tr>)}</tbody>
        </table></div>
      </> : null}
    </section> : null}
  </Panel>
}
