import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { fieldValidationMessage, isApiError } from '../../api/client'
import { useSession } from '../../shared/session/session'
import { jobTime } from '../../shared/jobStatus'
import { minuteStatusLabels } from './minuteData'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { MinuteSampleQuality } from './MinuteSampleQuality'
import { MinuteHistory } from './MinuteHistory'

export function MinutePreflights() {
  const { user } = useSession()
  const queryClient = useQueryClient()
  const [codes, setCodes] = useState('2330,6488')
  const [firstDate, setFirstDate] = useState('')
  const [secondDate, setSecondDate] = useState('')
  const list = useQuery({ queryKey: ['minute-preflights'], queryFn: api.listMinutePreflights, staleTime: 60_000, retry: false })
  const run = useMutation({ mutationFn: api.runMinutePreflight,
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: ['minute-preflights'] }) } })
  const fieldErrors: Record<string, string> = {}
  if (isApiError(run.error) && run.error.status === 422 && Array.isArray(run.error.detail)) {
    for (const error of run.error.detail) {
      if (!Array.isArray(error.loc)) continue
      const field = String(error.loc[1])
      const message = error.type === 'duplicate_sample'
        ? (field === 'codes' ? '股票代碼不可重複。' : '樣本日期不可重複。')
        : field === 'codes' && error.type === 'too_long' ? '一次最多檢查 2 檔股票。'
          : field === 'codes' && error.type === 'too_short' ? '請輸入至少一個股票代碼。'
            : field === 'codes' && error.type === 'string_pattern_mismatch' ? '股票代碼須為 2–10 碼英文字母或數字。'
              : fieldValidationMessage(error)
      const key = field === 'dates' && typeof error.loc[2] === 'number' ? `date${error.loc[2]}` : field
      fieldErrors[key] = message
    }
  }
  const firstDateError = fieldErrors.date0 ?? fieldErrors.dates
  const secondDateError = fieldErrors.date1 ?? fieldErrors.dates
  return <section aria-label="分鐘資料預檢">
    <h3>有限樣本預檢</h3>
    <p>最多檢查 2 檔股票各 2 日；小範圍樣本不代表完整歷史覆蓋。</p>
    {user?.is_admin ? <form onSubmit={(event) => {
      event.preventDefault()
      run.mutate({ codes: codes.trim().toUpperCase().split(/[\s,，、]+/).filter(Boolean), dates: [firstDate, secondDate].filter(Boolean) })
    }}>
      <label>分鐘預檢股票<input aria-label="分鐘預檢股票" value={codes} disabled={run.isPending}
        aria-invalid={Boolean(fieldErrors.codes)} aria-describedby={fieldErrors.codes ? 'minute-codes-error' : undefined}
        onChange={(event) => { setCodes(event.target.value); run.reset() }} required /></label>
      {fieldErrors.codes ? <p id="minute-codes-error" role="alert">{fieldErrors.codes}</p> : null}
      <label>第一個樣本日期<input aria-label="第一個樣本日期" type="date" value={firstDate} disabled={run.isPending}
        aria-invalid={Boolean(firstDateError)} aria-describedby={firstDateError ? 'minute-first-date-error' : undefined}
        onChange={(event) => { setFirstDate(event.target.value); run.reset() }} required /></label>
      {firstDateError ? <p id="minute-first-date-error" role="alert">{firstDateError}</p> : null}
      <label>第二個樣本日期<input aria-label="第二個樣本日期" type="date" value={secondDate} disabled={run.isPending}
        aria-invalid={Boolean(secondDateError)} aria-describedby={secondDateError ? 'minute-second-date-error' : undefined}
        onChange={(event) => { setSecondDate(event.target.value); run.reset() }} /></label>
      {secondDateError ? <p id="minute-second-date-error" role="alert">{secondDateError}</p> : null}
      <button type="submit" className="primary-button" disabled={run.isPending}>{run.isPending ? '正在檢查…' : '檢查來源與樣本'}</button>
      {run.error ? <p role="alert">{run.error.message}</p> : null}
    </form> : <p>請管理者發起來源與樣本檢查；成員可查看共用市場報告。</p>}
    <QueryStatus query={list} label="分鐘預檢報告" />
    {list.data?.length === 0 ? <p>尚無分鐘預檢報告。</p> : null}
    <MinuteHistory preflights={list.data} />
    {list.data?.map((report) => <article key={report.id} aria-label="分鐘預檢報告" className="info-card">
      <h4>{jobTime(report.created_at)}</h4>
      <strong>{minuteStatusLabels[report.status]}</strong>
      <p>{report.reason}</p>
      <p>股票：{report.request.codes.join('、')}</p>
      <p>日期：{report.request.dates.join('、')}</p>
      <p>外部行情檢查：{report.external_check_performed ? '已執行，請檢視樣本結果' : '未執行'}</p>
      <p>真實資料保存：{report.ready_for_retention ? '此範圍已通過預檢' : '尚未就緒'}</p>
      <p>授權依據：{report.permission_declaration.reference ?? '未知，未保留依據'}（本次部署宣告）</p>
      <p>保存：{report.permission_declaration.retention_confirmed ? '已確認' : '未確認'}；固定成員共用：{report.permission_declaration.member_sharing_confirmed ? '已確認' : '未確認'}；成本：{report.permission_declaration.cost_confirmed ? '已確認' : '未確認'}。</p>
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
