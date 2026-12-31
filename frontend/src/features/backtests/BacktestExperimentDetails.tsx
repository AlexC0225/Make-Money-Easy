import { Link } from 'react-router-dom'
import { formatCurrency } from '../../shared/format'
import type { BacktestResult } from '../../api/contracts'
import { BacktestDataPreflight } from './BacktestDataPreflight'
import { CandidateSourceLink } from './CandidateSourceLink'

const parameterLabels: Record<string, string> = {
  minimum_required_history: '最低歷史筆數', trend_period: '趨勢均線期數', rsi_period: 'RSI 期數',
  entry_rsi: '入場 RSI 門檻', exit_rsi: '退出 RSI 門檻', max_holding_days: '最長持有交易日',
  execution_timing: '執行時點', trade_frequency: '交易頻率', is_long_only: '策略僅做多',
  price_floor: '最低價格', minimum_average_volume: '最低平均成交量', minimum_average_turnover: '最低平均成交額',
  minimum_return_20: '20 日報酬門檻', minimum_return_60: '60 日報酬門檻', minimum_return_120: '120 日報酬門檻',
  minimum_relative_volume: '最低相對成交量', maximum_extension_above_ma20: '距 MA20 最大乖離',
  hold_reason: '持有理由', exit_rule: '退出條件', risk: '風險',
  atr_period: 'ATR 期數', initial_stop_pct: '初始停損比例', initial_stop_atr_multiple: '初始停損 ATR 倍數',
  trailing_stop_atr_multiple: '移動停損 ATR 倍數', ma_slope_lookback: '均線斜率回看期數',
  minimum_rsi_entry: '入場 RSI 下限', maximum_rsi_exit: '退出 RSI 門檻',
  breakout_lookback: '突破回看期數', volume_expansion_ratio: '量能擴張倍數',
}

export function BacktestExperimentDetails({ result, rerun, pending, error }: {
  result: BacktestResult; rerun: () => void; pending: boolean; error?: string
}) {
  const experiment = result.experiment
  return <section className="info-card" aria-label="歷史實驗設定">
    <h3>實驗設定（歷史快照）</h3>
    <p>實驗 #{result.id} · <Link to={`/backtests/${result.id}`}>固定網址</Link></p>
    {result.source_result_id ? <p><Link to={`/backtests/${result.source_result_id}`}>來源回測 #{result.source_result_id}</Link></p> : null}
    {experiment ? <>
      {experiment.source_candidate ? <p><CandidateSourceLink source={experiment.source_candidate} /></p> : null}
      <strong>{experiment.strategy.title} · 策略版本 {experiment.strategy.version}</strong>
      <p>{experiment.strategy.description}</p>
      <p>分析情境：{experiment.strategy.analysis_context === 'after_close' ? '收盤分析' : experiment.strategy.analysis_context}</p>
      <p>保存的本金：{formatCurrency(experiment.request.initial_cash)}</p>
      <p>要求區間：{experiment.request.start_date} ～ {experiment.request.end_date}</p>
      {experiment.data_preflight ? <BacktestDataPreflight report={experiment.data_preflight} historical />
        : <p>此舊實驗未保存資料預檢與各股有效區間。</p>}
      <p>股票順序：{experiment.request.codes.join('、')}；{experiment.request.portfolio_mode ? '投組模式' : '單股或依清單組成投組'}</p>
      <p>配置：{experiment.request.position_sizing_mode === 'fixed_shares' ? `固定 ${experiment.request.lot_size} 股` : `可用現金 ${experiment.request.cash_allocation_pct}%`}；最多持有 {experiment.request.max_open_positions} 檔。</p>
      <p>市場整股單位：{experiment.settings.default_lot_size} 股。以下成交政策與成本均為當次保存值。</p>
      <p>{experiment.universe_notice}</p>
      {Object.entries(experiment.market_summary).map(([code, data]) => <div key={code}>
        <p>保存行情：{code}，共 {data.row_count} 筆</p>
        <p>{data.first_date ?? '未知'} ～ {data.last_date ?? '未知'}（含暖機）；價格調整方式：{data.adjustment === 'unknown' ? '未知' : data.adjustment}</p>
      </div>)}
      <StrategyParameters parameters={experiment.strategy.parameters} />
      <a href={`/api/v1/backtests/${result.id}/snapshot`} download={`backtest-${result.id}-snapshot.json`}>下載實驗與行情快照</a>
    </> : null}
    <p>{result.rerun_unavailable_reason ?? '重跑使用原行情、策略、引擎與成本，不讀取目前表單或最新行情。'}</p>
    <button className="primary-button" type="button" onClick={rerun} disabled={!result.rerun_available || pending}>{pending ? '重跑中…' : '依原快照重跑'}</button>
    {error ? <p role="alert">{error}</p> : null}
  </section>
}

export function StrategyParameters({ parameters }: { parameters: Record<string, string | number | boolean> }) {
  return <details><summary>完整策略參數</summary><dl>{Object.entries(parameters).map(([name, value]) =>
    <div key={name}><dt>{parameterLabels[name] ?? name}</dt>
      <dd>{typeof value === 'boolean' ? value ? '是' : '否' : String(value)}</dd>
    </div>)}</dl></details>
}
