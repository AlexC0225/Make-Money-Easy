import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { isApiError } from '../../api/client'
import { useSession } from '../../shared/session/session'
import { jobTime } from '../../shared/jobStatus'
import type { MinutePreflightReport, MinuteSyncJob } from '../../api/contracts'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { MinuteSampleQuality } from './MinuteSampleQuality'

const statusLabels: Record<MinuteSyncJob['status'], string> = {
  running: '正在同步', succeeded: '已完成此範圍保存', partial: '部分完成，請檢查缺口或來源錯誤', failed: '同步失敗',
}

export function MinuteHistory({ preflights }: { preflights: MinutePreflightReport[] | undefined }) {
  const { user } = useSession()
  const queryClient = useQueryClient()
  const [selected, setSelected] = useState('')
  const [snapshotId, setSnapshotId] = useState<string | null>(null)
  const ready = preflights?.filter((report) => report.ready_for_retention) ?? []
  const preflightId = selected || ready[0]?.id || ''
  const list = useQuery({ queryKey: ['minute-syncs'], queryFn: api.listMinuteSyncs, staleTime: 30_000, retry: false,
    refetchInterval: (query) => query.state.data?.some((job) => job.status === 'running') ? 1000 : false })
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['minute-syncs'] })
  const sync = useMutation({ mutationFn: api.syncMinuteHistory, onSettled: invalidate })
  const retry = useMutation({ mutationFn: api.retryMinuteSync, onSettled: invalidate })
  const snapshot = useQuery({ queryKey: ['minute-snapshot', snapshotId], queryFn: () => api.getMinuteSnapshot(snapshotId!),
    enabled: snapshotId !== null, staleTime: Infinity, retry: false })
  const error = sync.error ?? retry.error
  const pending = sync.isPending || retry.isPending
  return <section aria-label="分鐘資料保存">
    <h3>分鐘資料保存與覆蓋</h3>
    <p>僅保存通過預檢的兩檔各兩日範圍；每次同步建立新快照，原有內容不覆寫。分鐘快照不代表盤中策略已可用。</p>
    {user?.is_admin ? <>
      <label>保存範圍<select aria-label="保存範圍" value={preflightId} disabled={pending || !ready.length}
        onChange={(event) => { setSelected(event.target.value); sync.reset(); retry.reset() }}>
        {!ready.length ? <option value="">{preflights ? '尚無通過預檢的範圍' : '保存範圍尚未確認'}</option> : null}
        {ready.map((report) => <option key={report.id} value={report.id}>
          {report.request.codes.join('、')} · {report.request.dates.join('、')} · {jobTime(report.created_at)}
        </option>)}
      </select></label>
      <button type="button" className="secondary-button" disabled={pending || !ready.some((report) => report.id === preflightId)}
        onClick={() => { retry.reset(); sync.mutate(preflightId) }}>{sync.isPending ? '正在保存…' : '保存此範圍分鐘快照'}</button>
      {preflights && !ready.length ? <p>請先完成來源、保存／共用權限與兩檔各兩日預檢。</p> : null}
    </> : <p>只有管理者可同步；成員可查看共用市場快照。</p>}
    {error ? <p role="alert">{isApiError(error) && typeof error.detail === 'string' ? error.detail : error.message}</p> : null}
    <QueryStatus query={list} label="分鐘同步紀錄" />
    {list.data?.length === 0 ? <p>尚未保存分鐘資料。</p> : null}
    {list.data?.map((job) => <article key={job.id} aria-label="分鐘同步紀錄" className="info-card">
      <h4>{jobTime(job.created_at)}</h4>
      <strong>{statusLabels[job.status]}</strong>
      <p>{job.reason}</p>
      <p>要求股票：{job.request.codes.join('、')}；日期：{job.request.dates.join('、')}。</p>
      <p>取得 {job.observations.length}／{job.request.codes.length * job.request.dates.length} 個股票日期。</p>
      {job.failed_sample ? <p>來源失敗：{job.failed_sample.code} · {job.failed_sample.date}；{job.failed_sample.retryable ? '可稍後重試' : '請先處理來源條件'}。</p> : null}
      {job.retry_of ? <p>重試來源：{job.retry_of}</p> : null}
      {job.snapshot_id ? <button type="button" className="secondary-button" onClick={() => setSnapshotId(job.snapshot_id)}>查看分鐘快照</button> : null}
      {user?.is_admin && (job.status === 'failed' || job.status === 'partial') ? <button type="button" className="secondary-button" disabled={pending}
        onClick={() => { sync.reset(); retry.mutate(job.id) }}>重試分鐘同步</button> : null}
    </article>)}
    {snapshotId ? <section aria-label="分鐘快照內容">
      <h4>保存的分鐘快照</h4>
      <QueryStatus query={snapshot} label="分鐘快照" />
      {snapshot.data ? <>
        <p>粒度：{snapshot.data.granularity === '1m' ? '1 分鐘' : '未知'}；來源：{snapshot.data.source}</p>
        <p>授權依據：{snapshot.data.permission_declaration.reference ?? '未知'}</p>
        <p>快照建立：{jobTime(snapshot.data.created_at)}；時間／調整契約：{snapshot.data.contract.reference ?? '未知'}。</p>
        {snapshot.data.samples.map((sample) => <section key={`${sample.code}-${sample.date}`} aria-label={`${sample.code} · ${sample.date}`}>
          <h5>{sample.code} · {sample.date}</h5>
          <p>來源取得時間：{jobTime(sample.received_at)}</p>
          <MinuteSampleQuality quality={sample.quality} />
          <details><summary>檢視原始分鐘行情</summary><pre>{JSON.stringify(sample.payload, null, 2)}</pre></details>
        </section>)}
        <details><summary>快照識別與內容雜湊</summary>{snapshot.data.id}<br />{snapshot.data.content_hash}</details>
      </> : null}
    </section> : null}
  </section>
}
