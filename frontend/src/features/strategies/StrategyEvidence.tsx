import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { request } from '../../api/client'
import { formatPercent } from '../../shared/format'
import { useSession } from '../../shared/session/session'

type Evidence = {
  job_id: string; version: string; universe_size: number; split: string; end: string
  closed_trades: number; gaps: number; total_return: number | null; max_drawdown: number | null
  period: 'full' | 'holdout'; slippage_bps: number; unchecked_days: number
}

function percent(value: number | null) {
  return value === null ? '未能計算' : formatPercent(value)
}

export function StrategyEvidence({ strategy }: { strategy: string }) {
  const { user } = useSession()
  const evidence = useQuery({
    queryKey: ['strategy-validation', user?.id, 'evidence', strategy],
    queryFn: () => request<{ evidence: Evidence | null }>(`/strategy-validation/evidence/${encodeURIComponent(strategy)}`),
    retry: false,
  })
  const found = evidence.data?.evidence
  const to = `/research?view=validation&candidate_strategy=${encodeURIComponent(strategy)}`
  return <section className="desk-evidence" aria-label="選股規則驗證紀錄">
    <div className="desk-asof">
      <strong>{found ? (found.period === 'full' ? '我的最近一次全期驗證' : '我的最近一次後段驗證') : evidence.isPending ? '正在確認策略版本…'
        : evidence.error ? '暫時無法讀取驗證紀錄' : '目前版本尚無個人驗證紀錄'}</strong>
      <Link to={found ? `${to}&validation_id=${found.job_id}` : to}>{found ? '查看完整驗證 →' : '驗證這套選股規則 →'}</Link>
    </div>
    {found ? <>
      <p>{found.split} ～ {found.end} · {found.universe_size} 檔 · 單邊滑價 {found.slippage_bps} 基點</p>
      <p>策略 {percent(found.total_return)} · 最大回撤 {percent(found.max_drawdown)} · 已平倉 {found.closed_trades} 筆</p>
      {found.unchecked_days > 0 && <p>有 {found.unchecked_days} 天無法檢查部分持股的賣出條件，回測可能低估風險。</p>}
      {found.gaps > 0 && <p>其中 {found.gaps} 檔部分或全部期間無法檢查進場。</p>}
      <small>同版本策略的歷史試驗，股票池與本次精選可能不同。{found.closed_trades === 0 && '沒有完整交易可評估。'}</small>
    </> : <p>研究中的條件分數不代表獲利機率。先用未參與設定的期間檢查規則。</p>}
  </section>
}
