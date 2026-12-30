import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'

import { api } from '../../api'
import { fieldValidationMessage, isApiError } from '../../api/client'
import { PaperPolicyDetails } from './PaperPolicyDetails'
import type { AutomationConfig, AutomationConfigUpdatePayload, StrategyDefinition } from '../../api/contracts'

type NumericField = 'buy_quantity' | 'cash_allocation_pct' | 'max_open_positions'
type Draft = Omit<AutomationConfigUpdatePayload, NumericField> & Record<NumericField, string>
const numericFields: Array<{ name: NumericField; label: string }> = [
  { name: 'buy_quantity', label: '每次買進股數' },
  { name: 'cash_allocation_pct', label: '每次投入可用現金比例' },
  { name: 'max_open_positions', label: '最大持倉檔數' },
]

function toDraft(config: AutomationConfig): Draft {
  return {
    expected_version: config.version, enabled: config.enabled,
    strategy_name: config.strategy_name, position_sizing_mode: config.position_sizing_mode,
    buy_quantity: String(config.buy_quantity), cash_allocation_pct: String(config.cash_allocation_pct),
    max_open_positions: String(config.max_open_positions),
  }
}

function validateDraft(draft: Draft, lotSize: number, strategies: StrategyDefinition[]) {
  const errors: Record<string, string> = {}
  for (const { name } of numericFields) {
    const value = Number(draft[name])
    if (!draft[name].trim() || !Number.isFinite(value) || value <= 0) {
      errors[name] = '請輸入大於 0 的數值。'
    } else if (name === 'cash_allocation_pct') {
      if (value > 100) errors[name] = '比例不可超過 100%。'
    } else if (!Number.isInteger(value) || value > 2147483647) {
      errors[name] = '請輸入 1 至 2147483647 的整數。'
    }
  }
  if (!errors.buy_quantity && draft.position_sizing_mode === 'fixed_shares' && Number(draft.buy_quantity) % lotSize !== 0) {
    errors.buy_quantity = `股數須為 ${lotSize} 的倍數。`
  }
  if (!strategies.some((strategy) => strategy.name === draft.strategy_name)) errors.strategy_name = '請選擇可用策略。'
  return errors
}

export function AutomationConfigEditor({ config, strategies, onSaved }: {
  config: AutomationConfig
  strategies: StrategyDefinition[]
  onSaved: (config: AutomationConfig) => void
}) {
  // No effect copies incoming cache updates over an in-progress draft.
  const [draft, setDraft] = useState<Draft | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<AutomationConfig | null>(null)
  const values = draft ?? toDraft(config)
  const active = conflict ?? config
  const selected = strategies.find((strategy) => strategy.name === values.strategy_name)
  const save = useMutation({
    mutationFn: (payload: AutomationConfigUpdatePayload) => api.updateAutomationConfig(config.user_id, payload),
    onSuccess: (updated) => {
      onSaved(updated)
      setDraft(null)
      setConflict(null)
      setErrors({})
    },
    onError: (error) => {
      if (!isApiError(error)) return
      if (error.status === 409 && error.detail && typeof error.detail === 'object' && 'current' in error.detail) {
        setConflict(error.detail.current as AutomationConfig)
      } else if (error.status === 422 && Array.isArray(error.detail)) {
        const fieldErrors: Record<string, string> = {}
        for (const item of error.detail) {
          if (Array.isArray(item.loc)) fieldErrors[String(item.loc.at(-1))] = fieldValidationMessage(item)
        }
        setErrors(fieldErrors)
      }
    },
  })

  function change(update: Partial<Draft>) {
    setDraft({ ...values, ...update })
    setErrors({})
    save.reset()
  }

  function submit() {
    const nextErrors = validateDraft(values, active.lot_size, strategies)
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length || conflict) return
    save.mutate({ ...values, buy_quantity: Number(values.buy_quantity),
      cash_allocation_pct: Number(values.cash_allocation_pct), max_open_positions: Number(values.max_open_positions) })
  }

  return <form className="strategy-focus-card" noValidate onSubmit={(event) => { event.preventDefault(); submit() }}>
    <div className="info-card" aria-label="生效設定">
      <strong>生效設定 · 版本 {active.version}</strong>
      <PaperPolicyDetails execution={active.execution_policy} allocation={active.allocation_policy} />
      <p>{active.enabled ? '自動化已啟用' : '自動化已停用'}，{strategies.find((strategy) => strategy.name === active.strategy_name)?.title ?? active.strategy_name}</p>
      <p>{active.position_sizing_mode === 'cash_percent' ? `每次投入可用現金 ${active.cash_allocation_pct}%` : `每次買進 ${active.buy_quantity.toLocaleString('zh-TW')} 股`}，最多持有 {active.max_open_positions} 檔。</p>
    </div>
    <p role="status">{draft ? '有未儲存變更' : '目前沒有未儲存變更'}</p>
    {!active.policy_compatible ? <section aria-label="待儲存政策" className="info-card">
      <p>生效設定未保存相容政策；請檢視下列政策，重新儲存後才會執行。</p>
      <PaperPolicyDetails execution={active.current_policies?.execution_policy} allocation={active.current_policies?.allocation_policy} />
    </section> : null}
    <fieldset disabled={save.isPending}>
      <label>目前策略
        <select value={values.strategy_name} onChange={(event) => change({ strategy_name: event.target.value })}
          aria-invalid={Boolean(errors.strategy_name)} aria-describedby="strategy-error">
          {!selected && <option value={values.strategy_name} disabled>原規則已停用，請重新選擇</option>}
          {strategies.map((strategy) => <option key={strategy.name} value={strategy.name}>{strategy.title}</option>)}
        </select>
      </label>
      {errors.strategy_name ? <p id="strategy-error" className="error-text">{errors.strategy_name}</p> : null}
      <p>{selected?.description}</p>
      <p>{selected?.paper_execution_policy?.label}，{selected?.paper_execution_policy?.comparison_note}</p>
      <label>進場部位模式
        <select value={values.position_sizing_mode} onChange={(event) => change({ position_sizing_mode: event.target.value as Draft['position_sizing_mode'] })}>
          <option value="fixed_shares">固定股數</option><option value="cash_percent">可用現金比例</option>
        </select>
      </label>
      {numericFields.map(({ name, label }) => <div key={name}>
        <label>{label}<input type="number" step="any" value={values[name]}
          onWheel={(event) => event.currentTarget.blur()}
          onChange={(event) => change({ [name]: event.target.value })}
          aria-invalid={Boolean(errors[name])} aria-describedby={`${name}-error`} /></label>
        {errors[name] ? <p id={`${name}-error`} className="error-text">{errors[name]}</p> : null}
      </div>)}
      <p>固定股數模式使用股數；可用現金比例模式使用比例。所有修改儲存後才會生效。</p>
      <label><input type="checkbox" checked={values.enabled} onChange={(event) => change({ enabled: event.target.checked })} />啟用自動化</label>
    </fieldset>

    {conflict ? <div role="alert" className="info-card">
      <strong>設定已由其他頁面更新，草稿尚未儲存。</strong>
      <table className="data-table" aria-label="設定版本差異">
        <thead><tr><th>欄位</th><th>目前生效值</th><th>你的草稿</th></tr></thead>
        <tbody>
          <tr><td>策略</td><td>{conflict.strategy_name}</td><td>{values.strategy_name}</td></tr>
          <tr><td>部位模式</td><td>{conflict.position_sizing_mode}</td><td>{values.position_sizing_mode}</td></tr>
          <tr><td>自動化</td><td>{conflict.enabled ? '啟用' : '停用'}</td><td>{values.enabled ? '啟用' : '停用'}</td></tr>
          {numericFields.map(({ name, label }) => <tr key={name}><td>{label}</td><td>{conflict[name]}</td><td>{values[name]}</td></tr>)}
        </tbody>
      </table>
      <button type="button" className="ghost-button" onClick={() => {
        onSaved(conflict); setDraft(null); setConflict(null); setErrors({}); save.reset()
      }}>載入最新設定並捨棄草稿</button>
      <button type="button" className="ghost-button" onClick={() => {
        onSaved(conflict); setDraft({ ...values, expected_version: conflict.version }); setConflict(null); save.reset()
      }}>保留草稿，改以最新版本儲存</button>
      <p>保留草稿後仍需再次按儲存；期間若又有人修改，會再次提示衝突。</p>
    </div> : null}
    <div className="inline-actions">
      <button type="submit" className="primary-button" disabled={(!draft && active.policy_compatible) || save.isPending || Boolean(conflict)}>{save.isPending ? '儲存中...' : '儲存策略設定'}</button>
      <button type="button" className="ghost-button" disabled={!draft || save.isPending} onClick={() => {
        if (conflict) onSaved(conflict)
        setDraft(null); setConflict(null); setErrors({}); save.reset()
      }}>取消變更</button>
    </div>
    {save.isSuccess ? <p className="success-text" role="status">設定已儲存並生效。</p> : null}
    {save.error && !conflict ? <p className="error-text" role="alert">{save.error.message}</p> : null}
    {errors.expected_version ? <p className="error-text">{errors.expected_version}</p> : null}
  </form>
}
