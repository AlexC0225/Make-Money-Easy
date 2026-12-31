import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { isApiError } from '../../api/client'
import { validationApi, type ValidationJob } from '../../api/strategyValidation'
import { lookbackStartDate, taipeiDateInput } from '../backtests/backtestPlanning'
import { CapitalInput } from '../backtests/CapitalInput'
import { useCapital } from '../backtests/capital'
import { OpportunityContext } from './OpportunityContext'
import { useSession } from '../../shared/session/session'
import { researchStrategy, withResearchStrategy } from './researchStrategy'
import { ValidationResults } from './ValidationResults'
import './StrategyValidation.css'

function busy(job?: ValidationJob) {
  return job?.status === 'queued' || job?.status === 'running'
}

function errorText(error: Error) {
  if (isApiError(error) && typeof error.detail === 'string') return error.detail
  return error.message
}

function defaultInputs() {
  const end = taipeiDateInput()
  return {
    start_date: lookbackStartDate(end, 12)!, split_date: lookbackStartDate(end, 3)!, end_date: end,
    cash_allocation_pct: '20', max_open_positions: '5', slippage_bps: '10', codes: '',
  }
}

export function StrategyValidation() {
  const { user, localPersonalMode } = useSession()
  const budget = useCapital('TWD')
  const [params, setParams] = useSearchParams()
  const strategyName = researchStrategy(params, false)
  const [inputs, setInputs] = useState(defaultInputs)
  const [split, setSplit] = useState(false)
  const [custom, setCustom] = useState(false)
  const [useExclusions, setUseExclusions] = useState(false)
  const queryClient = useQueryClient()
  const key = ['strategy-validation', user?.id, localPersonalMode]
  const strategies = useQuery({ queryKey: ['strategy-validation', 'options'], queryFn: validationApi.options })
  const recent = useQuery({
    queryKey: [...key, 'recent'], queryFn: validationApi.recent,
    refetchInterval: query => query.state.data?.some(busy) ? 2000 : false,
  })
  const latest = recent.data?.find(row => row.request.strategy_name === strategyName)
  const id = params.get('validation_id') ?? (localPersonalMode ? '' : latest?.id ?? '')
  const detail = useQuery({
    queryKey: [...key, 'detail', id], queryFn: () => validationApi.detail(id), enabled: Boolean(id),
    refetchInterval: query => busy(query.state.data) ? 1200 : false, retry: false,
  })
  const strategy = strategies.data?.find(s => s.name === strategyName)
  const selectJob = (value: string, name = recent.data?.find(row => row.id === value)?.request.strategy_name) => setParams(previous => {
    const next = name && name !== researchStrategy(previous) ? withResearchStrategy(previous, name) : new URLSearchParams(previous)
    if (value) next.set('validation_id', value)
    else next.delete('validation_id')
    return next
  })
  const mutation = useMutation({
    mutationFn: validationApi.submit,
    onError: error => budget.refreshOnConflict(error),
    onMutate: () => window.location.href,
    onSuccess: (job, _request, originUrl) => {
      if (window.location.href === originUrl) selectJob(job.id, job.request.strategy_name)
      void queryClient.invalidateQueries({ queryKey: [...key, 'recent'] })
    },
  })
  const codes = custom ? Array.from(new Set(inputs.codes.split(/[\s,，、]+/).map(v => v.toUpperCase()).filter(Boolean))) : []
  const datesValid = inputs.start_date && inputs.start_date < inputs.end_date
  const error = !datesValid ? '開始日必須早於結束日。'
    : split && !(inputs.start_date < inputs.split_date && inputs.split_date < inputs.end_date) ? '後段起日需要在開始日和結束日之間。'
      : Date.parse(inputs.end_date) - Date.parse(inputs.start_date) > 1827 * 86400000 ? '驗證區間最長五年。'
        : custom && (!codes.length || codes.length > 200) ? '請輸入 1 至 200 個代碼。' : ''
  function input(name: keyof typeof inputs) {
    return { value: inputs[name], onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      setInputs(previous => ({ ...previous, [name]: event.target.value })), required: true }
  }
  const job = detail.data
  const running = recent.data?.find(busy)
  const blocked = !strategy || !!error || !budget.ready || !!running || mutation.isPending || busy(job)
  return <div className="strategy-validation">
    <OpportunityContext ranked />
    <details className="sv-plan" key={job?.result ? 'review' : 'edit'} open={!localPersonalMode || !job?.result}>
      <summary>{job?.result ? '調整條件，重新驗證' : '設定模擬'}</summary>
      <form className="panel sv-panel" onSubmit={event => {
        event.preventDefault()
        if (blocked || !strategy) return
        mutation.mutate({
          strategy_name: strategy.name, codes, use_exclusions: useExclusions, ...budget.payload,
          start_date: inputs.start_date, split_date: split ? inputs.split_date : null, end_date: inputs.end_date,
          max_open_positions: Number(inputs.max_open_positions), cash_allocation_pct: Number(inputs.cash_allocation_pct),
          slippage_bps: Number(inputs.slippage_bps),
        })
      }}>
        <div className="sv-grid sv-pair">
          <div>
            <h2>{localPersonalMode ? '上市普通股' : '逐日選股驗證'}</h2>
            <p>每天收盤選股，下一交易日開盤先賣再買。{split ? '前後兩段分開模擬。' : '全期沿用同一筆本金與持股。'}</p>
            {!localPersonalMode && <label>驗證策略
              <select aria-label="驗證策略" value={strategy?.name ?? ''} disabled={mutation.isPending}
                onChange={e => setParams(withResearchStrategy(params, e.target.value))}>
                {!strategy && <option value="" disabled>{strategies.isPending ? '正在讀取策略' : '請選擇策略'}</option>}
                {strategies.data?.map(option => <option key={option.name} value={option.name}>{option.title}</option>)}
              </select>
            </label>}
            {strategy && <p>{strategy.name === 'sma200_trend'
              ? '收盤高於 200 日均線的股票中，超出均線百分比最大的優先買入。收盤回到均線或以下才賣出。'
              : strategy.description} 每檔需有 {strategy.minimum_history} 筆完整日線。最多持有 {inputs.max_open_positions} 檔，每次用剩餘現金的 {inputs.cash_allocation_pct}%。</p>}
            <p>{inputs.start_date} 至 {inputs.end_date} · {custom ? '指定 ' + codes.length + ' 檔' : '全部上市普通股'}</p>
          </div>
          <CapitalInput budget={budget} disabled={mutation.isPending} />
        </div>
        <details>
          <summary>調整期間、股票範圍與成本</summary>
          <div className="sv-grid sv-window">
            <label>開始日<input type="date" {...input('start_date')} min="1990-01-01" /></label>
            <label>結束日<input type="date" {...input('end_date')} max={taipeiDateInput()} /></label>
            <label className="sv-check"><input type="checkbox" checked={split} onChange={e => setSplit(e.target.checked)} />分成前後兩段驗證</label>
            {split && <label>後段起日<input type="date" {...input('split_date')} /></label>}
          </div>
          <div className="sv-grid sv-universe">
            <label>股票範圍
              <select value={custom ? 'custom' : 'listed'} onChange={e => setCustom(e.target.value === 'custom')}>
                <option value="listed">全部上市普通股</option>
                <option value="custom">指定上市普通股</option>
              </select>
            </label>
            {custom && <label>股票代碼<input {...input('codes')} placeholder="如 2330, 2317, 2454" /></label>}
            <label className="sv-check">
              <input type="checkbox" checked={useExclusions} onChange={e => setUseExclusions(e.target.checked)} />
              套用目前排除清單，排名後排除、不遞補
            </label>
          </div>
          <div className="sv-grid sv-dates">
            <label>每次買入可用現金比例（%）<input type="number" {...input('cash_allocation_pct')} min=".01" step=".01" max="100" /></label>
            <label>持倉上限<input type="number" {...input('max_open_positions')} min="1" max="20" /></label>
            <label>單邊滑價（基點）<input type="number" {...input('slippage_bps')} min="0" step=".01" max="500" /></label>
          </div>
          <p>{split && '前後兩段各從相同本金、零持股開始。'}每次按剩餘現金買入整數股。滑價會提高買價、降低賣價，10 基點等於 0.1%。</p>
          <p>股票範圍以提交時主檔為準，可能漏掉已下市股票。驗證使用執行時已儲存的日線。</p>
        </details>
        {(error || strategies.error || mutation.error) && <p role="alert">{error || errorText((strategies.error ?? mutation.error)!)}</p>}
        {strategies.isSuccess && !strategy && <p role="alert">目前沒有這項策略的驗證條件。請切換規則，或稍後再試。</p>}
        <div className="sv-actions">
          <button type="submit" className="primary-button" disabled={blocked}>
            {mutation.isPending ? '提交中…' : running || busy(job) ? '驗證進行中…' : localPersonalMode ? '開始驗證' : '開始策略驗證'}
          </button>
          {running && running.id !== id && <button className="ghost-button" type="button" onClick={() => selectJob(running.id)}>查看進行中的驗證</button>}
          <span>可離開頁面，稍後從歷史驗證查看結果。全程模擬，不會送出委託。</span>
        </div>
      </form>
    </details>
    {id && <section className="sv-panel sv-report">
      {detail.isPending && <p role="status">讀取驗證中…</p>}
      {detail.error && <p role="alert">{errorText(detail.error)}</p>}
      {job && <>
        {busy(job) && <p role="status">{job.progress}…</p>}
        {job.status === 'failed' && <p role="alert">{job.progress}</p>}
        {job.result && <ValidationResults key={job.id} report={job.result} job={job} />}
      </>}
    </section>}
    {recent.error && <p role="alert">{errorText(recent.error)}</p>}
    {!!recent.data?.length && <details className="sv-history">
      <summary>歷史驗證 · 最近 {recent.data.length} 筆</summary>
      <label>我的歷史驗證
        <select aria-label="我的歷史驗證" value={id} onChange={event => selectJob(event.target.value)}>
          {!id && <option value="" disabled>選擇一筆驗證</option>}
          {id && !recent.data.some(row => row.id === id) && <option value={id}>目前開啟的驗證</option>}
          {recent.data.map(row => <option key={row.id} value={row.id}>
            {new Date(row.created_at).toLocaleString('zh-TW')} · {row.request.strategy_title} · {row.request.initial_cash.toLocaleString('zh-TW')} 元 · {row.status === 'failed' ? '未完成' : row.status === 'succeeded' ? (row.request.split_date ? '分段驗證' : '全期驗證') : row.progress}
          </option>)}
        </select>
      </label>
    </details>}
  </div>
}
