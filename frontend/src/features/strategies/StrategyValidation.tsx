import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { isApiError } from '../../api/client'
import { validationApi, type ValidationJob } from '../../api/strategyValidation'
import { lookbackStartDate, taipeiDateInput } from '../backtests/backtestPlanning'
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
    initial_cash: '1000000', cash_allocation_pct: '20', max_open_positions: '5', slippage_bps: '10', codes: '',
  }
}

export function StrategyValidation() {
  const { user } = useSession()
  const [params, setParams] = useSearchParams()
  const strategyName = researchStrategy(params)
  const [inputs, setInputs] = useState(defaultInputs)
  const [custom, setCustom] = useState(false)
  const [useExclusions, setUseExclusions] = useState(false)
  const queryClient = useQueryClient()
  const key = ['strategy-validation', user?.id]
  const strategies = useQuery({ queryKey: [...key, 'options'], queryFn: validationApi.options })
  const recent = useQuery({
    queryKey: [...key, 'recent'], queryFn: validationApi.recent,
    refetchInterval: query => query.state.data?.some(busy) ? 2000 : false,
  })
  const id = params.get('validation_id') ?? recent.data?.find(row => row.request.strategy_name === strategyName)?.id ?? ''
  const detail = useQuery({
    queryKey: [...key, 'detail', id], queryFn: () => validationApi.detail(id), enabled: Boolean(id),
    refetchInterval: query => busy(query.state.data) ? 1200 : false, retry: false,
  })
  const activeName = params.get('validation_id') && detail.data ? detail.data.request.strategy_name : strategyName
  const strategy = strategies.data?.find(s => s.name === activeName)
  const selectJob = (value: string, name = recent.data?.find(row => row.id === value)?.request.strategy_name) => setParams(previous => {
    const next = name && name !== researchStrategy(previous) ? withResearchStrategy(previous, name) : new URLSearchParams(previous)
    if (value) next.set('validation_id', value)
    else next.delete('validation_id')
    return next
  })
  const mutation = useMutation({
    mutationFn: validationApi.submit,
    onSuccess: job => {
      selectJob(job.id, job.request.strategy_name)
      void queryClient.invalidateQueries({ queryKey: [...key, 'recent'] })
    },
  })
  const codes = custom ? Array.from(new Set(inputs.codes.split(/[\s,，、]+/).map(v => v.toUpperCase()).filter(Boolean))) : []
  const datesValid = inputs.start_date < inputs.split_date && inputs.split_date < inputs.end_date
  const error = !datesValid ? '樣本外起日需要在開始日和結束日之間。'
    : Date.parse(inputs.end_date) - Date.parse(inputs.start_date) > 1827 * 86400000 ? '驗證區間最長五年。'
      : custom && (!codes.length || codes.length > 200) ? '請輸入 1 至 200 個代碼。' : ''
  function input(name: keyof typeof inputs) {
    return { value: inputs[name], onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      setInputs(previous => ({ ...previous, [name]: event.target.value })), required: true }
  }
  const job = detail.data
  const running = recent.data?.find(busy)
  return <div className="strategy-validation">
    <form className="panel sv-panel" onSubmit={event => {
      event.preventDefault()
      if (error || !strategy) return
      mutation.mutate({
        strategy_name: strategy.name, codes, use_exclusions: useExclusions,
        start_date: inputs.start_date, split_date: inputs.split_date,
        end_date: inputs.end_date, initial_cash: Number(inputs.initial_cash), max_open_positions: Number(inputs.max_open_positions),
        cash_allocation_pct: Number(inputs.cash_allocation_pct), slippage_bps: Number(inputs.slippage_bps),
      })
    }}>
      <div>
        <h2>逐日選股驗證</h2>
        <p>每個收盤重新篩選、排名，下一個交易日開盤先賣再買。保留最後一段行情，觀察同一套規則能否延續。</p>
      </div>
      <div className="sv-grid sv-pair">
        <label>驗證策略
          <select aria-label="驗證策略" value={strategy?.name ?? ''} disabled={mutation.isPending}
            onChange={e => setParams(withResearchStrategy(params, e.target.value))}>
            {!strategy && <option value="" disabled>{strategies.isPending ? '正在讀取策略' : '請重新選擇可驗證的策略'}</option>}
            {strategies.data?.map(option => <option key={option.name} value={option.name}>{option.title}</option>)}
          </select>
        </label>
        <label>股票範圍
          <select value={custom ? 'custom' : 'listed'} onChange={e => setCustom(e.target.value === 'custom')}>
            <option value="listed">目前主檔的全部上市普通股</option>
            <option value="custom">指定上市普通股</option>
          </select>
        </label>
        {custom && <label className="sv-wide">股票代碼<input {...input('codes')} placeholder="如 2330, 2317, 2454" /></label>}
      </div>
      {strategy && <div className="sv-hint">{strategy.description} 首日訊號含當天需要 {strategy.minimum_history} 筆完整日線。</div>}
      <label className="sv-check">
        <input type="checkbox" checked={useExclusions} onChange={e => setUseExclusions(e.target.checked)} />
        套用我目前的排除清單至整段歷史（每日排名後排除，不遞補）
      </label>
      <div className="sv-grid sv-dates">
        <label>開始日<input type="date" {...input('start_date')} min="1990-01-01" /></label>
        <label>樣本外起日<input type="date" {...input('split_date')} /></label>
        <label>結束日<input type="date" {...input('end_date')} max={taipeiDateInput()} /></label>
      </div>
      <div className="sv-grid sv-capital">
        <label>每段本金（元）<input type="number" {...input('initial_cash')} min="1" max="1000000000000" /></label>
        <label>每次買入可用現金比例（%）<input type="number" {...input('cash_allocation_pct')} min=".01" step=".01" max="100" /></label>
        <label>持倉上限<input type="number" {...input('max_open_positions')} min="1" max="20" /></label>
        <label>單邊滑價（基點）<input type="number" {...input('slippage_bps')} min="0" step=".01" max="500" /></label>
      </div>
      <p>兩段各從空手開始，沿用前段歷史計算指標。每筆按當下剩餘現金配置至整數股，買價上調、賣價下調，10 基點等於 0.1%。</p>
      <p>採目前股票主檔與背景執行時已保存的日線，可能有選樣、存活者與歷史修訂偏差。資料不足時列出缺口，持續補齊後可再驗證。</p>
      {(error || strategies.error || mutation.error) && <p role="alert">{error || errorText((strategies.error ?? mutation.error)!)}</p>}
      <div className="sv-actions">
        <button type="submit" className="primary-button" disabled={!strategy || !!error || !!running || mutation.isPending || busy(job)}>
          {mutation.isPending ? '提交中…' : '開始策略驗證'}
        </button>
        {running && running.id !== id && <button className="ghost-button" type="button" onClick={() => selectJob(running.id)}>查看進行中的驗證</button>}
        <span>背景執行，可離開頁面。僅供研究，不會送出委託。</span>
      </div>
    </form>
    <section className="panel sv-panel">
      <label>我的歷史驗證
        <select aria-label="我的歷史驗證" value={id} onChange={event => selectJob(event.target.value)}>
          {!id && <option value="" disabled>最近紀錄中沒有這套策略的驗證</option>}
          {id && !recent.data?.some(row => row.id === id) && <option value={id}>目前開啟的驗證</option>}
          {recent.data?.map(row => <option key={row.id} value={row.id}>
            {new Date(row.created_at).toLocaleString('zh-TW')} · {row.request.strategy_title} · {row.request.start_date} 至 {row.request.end_date} · {row.status === 'failed' ? '未完成' : row.progress}
          </option>)}
        </select>
      </label>
      {recent.error && <p role="alert">{errorText(recent.error)}</p>}
      {id && detail.isPending && <p role="status">讀取驗證中…</p>}
      {detail.error && <p role="alert">{errorText(detail.error)}</p>}
      {job && <div className="sv-hint">
        <strong>{job.request.strategy_title} v{job.request.strategy_version} · {job.request.universe.length} 檔</strong>
        <p>{job.request.start_date} 至 {job.request.end_date}，自 {job.request.split_date} 起為樣本外。每段本金 {job.request.initial_cash.toLocaleString('zh-TW')} 元，
          每筆現金 {job.request.cash_allocation_pct}%，最多 {job.request.max_open_positions} 檔，單邊滑價 {job.request.slippage_bps} 基點。</p>
        <p>{job.request.use_exclusions ? '套用提交時的個人排除清單 · ' + (job.request.exclusions.join('、') || '母體內無排除標的') : '本次未套用個人排除清單。'}</p>
        {busy(job) && <p role="status">{job.progress}…</p>}
        {job.status === 'failed' && <p role="alert">{job.progress}</p>}
      </div>}
      {job?.result && <ValidationResults key={job.id} report={job.result} job={job} />}
    </section>
  </div>
}
