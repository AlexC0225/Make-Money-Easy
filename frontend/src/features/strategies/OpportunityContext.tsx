import { useSearchParams } from 'react-router-dom'

export function OpportunityContext({ symbol, ranked = false }: { symbol?: string; ranked?: boolean }) {
  const [params] = useSearchParams()
  const origin = params.get('origin')
  const code = params.get('symbol')?.trim().toUpperCase()
  if (!code || (symbol !== undefined && code !== symbol.trim().toUpperCase())) return null
  if (origin === 'event') return <p className="technical-note">
    {code} 這項線索沒有可直接驗證的進場規則。這裡只回測所選的技術規則，無法據此驗證原線索。
  </p>
  if (origin !== 'opportunity') return null
  return <details className="technical-note">
    <summary>{code} 的量價情境尚未驗證，查看和回測規則的差異</summary>
    <p>原情境要求量比至少 1.5 倍，次日開盤高於突破價且不超過訊號日收盤的 101%，才用現金的 10% 試算整數股，假設零滑價。收盤跌破前 10 日低點時考慮退出。</p>
    <p>唐奇安回測以收盤突破前 20 日高點進場，跌破前 10 日低點退出，沒有量比或開盤價格區間限制。部位與成本依本頁設定。</p>
    {ranked && <p>逐日選股依股票範圍重新排名，未限定只買入 {code}。</p>}
  </details>
}
