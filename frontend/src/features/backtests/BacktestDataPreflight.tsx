import type { BacktestDataPreflight as Preflight } from '../../api/contracts'

export function BacktestDataPreflight({ report, historical = false }: { report: Preflight; historical?: boolean }) {
  return <section className="info-card" aria-label={historical ? '當次有效區間' : '執行前資料預檢'}>
    <h3>{historical ? '當次有效區間' : '執行前資料預檢'}</h3>
    <p>要求區間：{report.requested_start} ～ {report.requested_end}</p>
    <p>整體有效區間：{report.effective_start ?? '無可用區間'} ～ {report.effective_end ?? '無可用區間'}</p>
    <p>有效起點是暖機後第一個可計算訊號的資料日；最早成交需等後續可成交開盤。整體區間為各股有效期間的聯集，各股起點可能不同。</p>
    <p>{report.universe_notice}</p>
    {!report.can_run ? <p role="alert">部分標的無法使用，請修正資料或明確調整股票池後再檢查。</p> : null}
    {report.stocks.map((stock) => <div className="info-card" key={stock.code}>
      <strong>{stock.code} {stock.name ?? '未同步'} · {stock.status === 'ready' ? '資料可用' : stock.status === 'limited' ? '可用，但有限制' : '無法使用'}</strong>
      <p>可用行情：{stock.data_start ?? '無'} ～ {stock.data_end ?? '無'}，共 {stock.available_history} 筆。</p>
      <p>暖機需求：{stock.required_history} 筆（含第一個訊號日）；要求起點前已有 {stock.warmup_rows_before_start} 筆。</p>
      <p>{stock.code} 有效區間：{stock.effective_start ?? '無可用區間'} ～ {stock.effective_end ?? '無可用區間'}</p>
      {stock.reasons.map((reason) => <p key={reason}>{reason}</p>)}
      <details><summary>資料缺漏與排除日期</summary>
        <p>缺少交易日：{stock.missing_dates.join('、') || '未發現'}</p>
        <p>價位缺損日期：{stock.invalid_price_dates.join('、') || '未發現'}</p>
        <p>歷史來源確認不足：{stock.unconfirmed_dates.join('、') || '無'}</p>
        <p>量額缺漏：{stock.liquidity_gaps === undefined ? '此舊預檢未保存證據。' : stock.liquidity_gaps.map((gap) => `${gap.date}（${gap.fields.map((field) => field === 'volume' ? '成交量' : '成交額').join('、')}）`).join('；') || '無'}</p>
        <p>零量或不可交易日期：{stock.nontradable_dates === undefined ? '此舊預檢未保存證據。' : stock.nontradable_dates.join('、') || '無'}</p>
        <p>尚未完成或確認而排除：{stock.excluded_unfinished_dates.join('、') || '無'}</p>
      </details>
    </div>)}
  </section>
}
