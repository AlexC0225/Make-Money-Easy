export type PositionAssessment = {
  checked_at: string
  strategy_name: string
  status: 'evaluated' | 'unevaluated'
  signal: string | null
  reason: string
  execution_status: string
  execution_message: string
}

export type Position = {
  last_assessment: PositionAssessment | null
  stock_code: string
  stock_name: string
  quantity: number
  avg_cost: number
  market_price: number
  unrealized_pnl: number
  realized_pnl: number
  updated_at: string
}

export type PortfolioSummary = {
  user_id: number
  available_cash: number
  frozen_cash: number
  market_value: number
  total_equity: number
  unrealized_pnl: number
  realized_pnl: number
}

export type UserAccount = {
  id: number
  user_id: number
  initial_cash: number
  available_cash: number
  frozen_cash: number
  market_value: number
  total_equity: number
}

export type UserProfile = {
  is_admin: boolean
  id: number
  username: string
  email: string
  created_at: string
  account: UserAccount
}

export type Member = Omit<UserProfile, 'account'> & { login_enabled: boolean }
export type MemberCreatePayload = { username: string; email: string; password: string }

export type LoginPayload = {
  login: string
  password: string
}

export type LoginResponse = {
  user: UserProfile
  active_user_id: number
  local_personal_mode: boolean
}

export type SingleUserResponse = {
  user: UserProfile | null
  active_user_id: number | null
  requires_setup: boolean
}

export type StockLookupItem = {
  code: string
  name: string
  market: string
  industry?: string | null
  latest_price?: number | null
}

export type ManualPositionInput = {
  code: string
  quantity: number
  avg_cost: number
  market_price?: number
}

export type PortfolioBootstrapPayload = {
  user_id?: number
  username: string
  email: string
  initial_cash: number
  available_cash: number
  positions: ManualPositionInput[]
}

export type PortfolioBootstrapResponse = {
  user_id: number
  username: string
  email: string
  initial_cash: number
  available_cash: number
  market_value: number
  total_equity: number
  positions: Position[]
}

export type Quote = {
  code: string
  name?: string
  quote_time: string | null
  price_as_of: string | null
  observed_at: string | null
  snapshot_time: string | null
  freshness_checked_at: string | null
  price_age_seconds: number | null
  freshness_status: 'fresh' | 'stale' | 'unknown_time' | 'future_time' | 'unavailable'
  is_stale: boolean
  executable: boolean
  freshness_reason: string
  freshness_policy: { id: string; max_age_seconds: number }
  latest_trade_price?: number
  latest_trade_price_available: boolean
  latest_trade_price_source: 'realtime' | 'cache' | 'unavailable'
  warning_message?: string | null
  reference_price?: number
  open_price?: number
  high_price?: number
  low_price?: number
  accumulate_trade_volume?: number
  best_bid_price: number[]
  best_ask_price: number[]
  best_bid_volume: number[]
  best_ask_volume: number[]
}

export type HistoricalPrice = {
  trade_date: string
  open_price: number | null
  high_price: number | null
  low_price: number | null
  close_price: number | null
  volume: number | null
  turnover: number | null
  transaction_count: number | null
}

export type HistoricalRange = {
  code: string
  start_date: string
  end_date: string
  prices: HistoricalPrice[]
}

export type BacktestTrade = {
  date: string
  signal_date?: string
  side: 'BUY' | 'SELL'
  price: number
  quantity: number
  stock_code?: string
  stock_name?: string
  reason?: string
  pnl?: number
  return?: number
}

export type BacktestSkippedOrder = {
  date: string
  stock_code: string
  stock_name: string
  side: 'BUY' | 'SELL'
  price: number | null
  available_cash: number
  reason_code: string
  reason: string
}

export type StrategyDefinition = {
  version: string
  analysis_context: string
  paper_execution_policy?: { label: string; execution_timing: string; comparison_note: string }
  name: string
  title: string
  description: string
  trade_frequency: string
  execution_timing: string
  is_long_only: boolean
}

export type DailyDataReadiness = {
  status: 'ready' | 'pending' | 'stale' | 'missing' | 'incomplete' | 'insufficient_history' | 'calendar_unavailable' | 'signal_stale' | 'unknown' | 'not_tradable'
  ready: boolean
  latest_data_date: string | null
  expected_data_date: string | null
  checked_at: string
  source_fetched_at?: string | null
  retryable: boolean
  reason: string
  missing_dates: string[]
  policy_version: string
}

export type ExecutionIdentity = {
  key: string
  attempt: number
  disposition: 'new' | 'replayed' | 'retry'
  original_signal_id: number
  retry_of_id: number | null
  replay_count: number
}

export type StrategySignal = {
  execution_identity?: ExecutionIdentity | null
  scope: 'market' | 'personal'
  strategy_version: string
  analysis_context: string
  analysis_batch_id: string
  portfolio_context: { position: { quantity: number; entry_price: number } | null } | null
  data_readiness?: DailyDataReadiness | null
  actionable?: boolean
  id: number
  strategy_name: string
  stock_code: string
  stock_name: string
  industry?: string | null
  signal: string
  signal_reason?: string
  signal_time: string
  created_at?: string | null
  snapshot: Record<string, number | string | null>
  execution?: {
    order_id?: number | null
    rejection_code?: string | null
    applied: boolean
    action: string
    quantity: number
    status: string
    message: string
    available_cash?: number
    market_value?: number
    total_equity?: number
  } | null
}

export type ListSignalsOptions = {
  scope?: 'market' | 'personal'
  analysisContext?: 'after_close' | 'intraday'
  strategyVersion?: string
  limit?: number
  strategyName?: string
  latestOnly?: boolean
  industry?: string
}

export type StrategyRunPayload = {
  scope?: 'market' | 'personal'
  user_id?: number
  code: string
  strategy_name: string
  execute_trade?: boolean
  position_sizing_mode?: 'fixed_shares' | 'cash_percent'
  buy_quantity?: number
  cash_allocation_pct?: number
}

export type PaperExecutionPolicy = {
  id: string
  version: number
  label: string
  fee_rate?: number
  minimum_fee?: number
  tax_rate?: number
  slippage_bps?: number
  comparison_note: string
}

export type PaperAllocationPolicy = {
  id: string
  version: number
  strategy_version: string
  notice: string
  entry_ranking: { version: string; notice: string }
}

export type AutomationConfig = {
  policy_compatible: boolean
  current_policies?: { execution_policy: PaperExecutionPolicy; allocation_policy: PaperAllocationPolicy } | null
  execution_policy?: PaperExecutionPolicy | null
  allocation_policy?: PaperAllocationPolicy | null
  version: number
  lot_size: number
  user_id: number
  enabled: boolean
  strategy_name: string
  position_sizing_mode: 'fixed_shares' | 'cash_percent'
  buy_quantity: number
  cash_allocation_pct: number
  max_open_positions: number
  updated_at?: string | null
}

export type AutomationConfigUpdatePayload = {
  expected_version: number
  enabled: boolean
  strategy_name: string
  position_sizing_mode: 'fixed_shares' | 'cash_percent'
  buy_quantity: number
  cash_allocation_pct: number
  max_open_positions: number
}

export type AutomationRunResult = {
  run_id: string
  started_at: string
  finished_at: string | null
  status: 'running' | 'completed' | 'partial' | 'failed' | 'skipped'
  counts: { evaluated: number; eligible: number; applied: number; skipped: number; failed: number }
  skipped: boolean
  reason?: string | null
  processed_users: number
  applied_users: number
  failed_users: number[]
  execution_details: Array<{
    execution_policy?: PaperExecutionPolicy | null
    allocation?: {
      phase: 'holding' | 'entry' | 'plan'
      policy?: PaperAllocationPolicy | null
      ranking?: { rank: number | null; score: number | null; reason: string | null }
    }
    execution_identity?: ExecutionIdentity | null
    evaluation_scope?: 'holding' | 'entry' | 'plan'
    assessment?: PositionAssessment
    user_id?: number
    code?: string | null
    strategy_name?: string
    execution?: {
      applied: boolean
      action: string
      quantity: number
      status: string
      message: string
    }
  }>
}

export type PerformanceMetric = {
  value: number | null
  status: 'ok' | 'no_trades' | 'no_closed_trades' | 'no_losses' | 'insufficient_sample' | 'zero_variance'
}

export type PaperOrder = {
  id: number
  stock_code: string
  stock_name: string
  side: string
  quantity: number
  status: string
  filled_quantity: number
  avg_fill_price: number | null
  rejection_code: string | null
  rejection_reason: string | null
  created_at: string
}

export type BacktestPerformance = {
  version: number
  definitions: Record<'total_return' | 'max_drawdown' | 'win_rate' | 'profit_factor' | 'sharpe_ratio', string>
  metrics: Record<'total_return' | 'max_drawdown' | 'win_rate' | 'profit_factor' | 'sharpe_ratio', PerformanceMetric>
  return_sample_count: number
  drawdown_curve: Array<{ date: string; phase: string; drawdown: number }>
  costs: { fees: number; taxes: number; total: number }
  realized_pnl: number
  unrealized_pnl: number
  closed_trade_count: number
  open_positions: Array<{ stock_code: string; stock_name: string; quantity: number; entry_cost: number; market_value: number; unrealized_pnl: number }>
  notes: string[]
}

export type BacktestJob = {
  source_candidate?: CandidateBacktestContext
  id: string
  source_job_id: string | null
  submission_key: string | null
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  request: { strategy_name: string; codes: string[]; start_date: string; end_date: string }
  result_id: number | null
  error_code: string | null
  error_message: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export type BacktestDataPreflight = {
  source_candidate?: CandidateBacktestContext
  can_run: boolean
  strategy_name: string
  strategy_version: string
  requested_start: string
  requested_end: string
  effective_start: string | null
  effective_end: string | null
  completed_through: string | null
  universe_notice: string
  stocks: Array<{
    code: string; name: string | null; status: 'ready' | 'limited' | 'unavailable'
    required_history: number; available_history: number; warmup_rows_before_start: number
    data_start: string | null; data_end: string | null; effective_start: string | null; effective_end: string | null
    reason_codes: string[]; reasons: string[]; missing_dates: string[]; invalid_price_dates: string[]
    excluded_unfinished_dates: string[]; unconfirmed_dates: string[]
    liquidity_gaps?: Array<{ date: string; fields: Array<'volume' | 'turnover'> }>
    nontradable_dates?: string[]
  }>
}

export type BacktestExperiment = {
  source_candidate?: CandidateBacktestContext
  data_preflight?: BacktestDataPreflight
  schema_version: number
  request: Omit<BacktestRunPayload, 'code' | 'user_id'> & { codes: string[]; initial_cash: number; cash_source?: CashSource }
  strategy: { name: string; title: string; description: string; version: string; analysis_context: string; parameters: Record<string, string | number | boolean> }
  settings: { default_fee_rate: number; default_tax_rate: number; default_lot_size: number }
  universe_notice: string
  market_summary: Record<string, { row_count: number; first_date: string | null; last_date: string | null; adjustment: string }>
}

export type BacktestSnapshot = {
  market: Record<string, { prices: HistoricalPrice[] }>
}

export type BacktestResult = {
  experiment: BacktestExperiment | null
  source_result_id: number | null
  rerun_available: boolean
  rerun_unavailable_reason: string | null
  engine_version: string | null
  data_version: string | null
  version_status: 'recorded' | 'unknown'
  performance_status?: 'recorded' | 'unknown'
  execution_policy_status?: 'recorded' | 'legacy_same_close' | 'unknown'
  execution_policy_notice?: string | null
  id: number
  strategy_name: string
  stock_code: string
  stock_name: string
  portfolio_codes: string[]
  is_portfolio: boolean
  start_date: string
  end_date: string
  total_return: number
  max_drawdown: number
  win_rate: number | null
  profit_factor: number | null
  sharpe_ratio: number | null
  result: {
    benchmark?: BacktestBenchmark
    effective_ranges?: Array<{ code: string; effective_start: string | null; effective_end: string | null }>
    performance?: BacktestPerformance
    initial_cash: number
    final_equity: number
    final_cash?: number
    execution_timing?: string
    execution_policy?: {
      rules?: string[]
      limitations?: string[]
      id: string
      version: number
      label: string
      signal_cutoff: string
      execution_timing: string
      price_basis: string
      missing_open: string
      missing_session: string
      order_priority: string
      fee_rate: number
      minimum_fee: number
      tax_rate: number
      slippage_bps: number
      comparison_note: string
    }
    timeline_version?: number
    realized_pnl: number
    open_position_quantity: number
    open_position_count?: number
    trade_count: number
    closed_trade_count: number
    position_sizing_mode?: 'fixed_shares' | 'cash_percent'
    lot_size?: number
    cash_allocation_pct?: number
    max_open_positions?: number
    portfolio_codes?: string[]
    is_portfolio?: boolean
    equity_curve: Array<{
      date: string
      phase?: 'initial' | 'close'
      equity: number
      signal?: string
      close?: number
      cash?: number
      holdings_value?: number
      open_positions?: number
    }>
    trades: BacktestTrade[]
    skipped_orders?: BacktestSkippedOrder[]
    open_positions?: Array<{
      stock_code: string
      stock_name: string
      quantity: number
      entry_price: number
      market_price: number
      market_value: number
      entry_date?: string | null
    }>
  }
  created_at: string
}

export type CashSource = {
  scope: 'CCC' | 'YA' | 'both'
  currency: 'TWD' | 'USD'
  imported_at: string
  sheet_modified_at: string | null
  stale: boolean
}

export type BacktestRunPayload = {
  source_candidate_batch_id?: string
  portfolio_mode?: boolean
  user_id?: number
  code: string
  strategy_name: string
  start_date: string
  end_date: string
  initial_cash?: number
  cash_scope?: CashSource['scope']
  expected_cash?: number
  position_sizing_mode: 'fixed_shares' | 'cash_percent'
  lot_size: number
  cash_allocation_pct: number
  max_open_positions: number
}

export type BacktestBenchmark = {
  policy: { id: string; version: number; label: string; notice: string; rules: string[]; entry_date: string; allocation_per_stock: number }
  data_version: string
  final_cash: number
  final_equity: number
  performance: BacktestPerformance
  equity_curve: BacktestResult['result']['equity_curve']
  trades: BacktestTrade[]
  skipped_orders: BacktestSkippedOrder[]
}

export type BacktestComparison = {
  results: BacktestResult[]
  compatibility: {
    status: 'compatible' | 'different' | 'unknown'
    notice: string
    differences: Array<{ field: string; label: string; reason: 'unknown' | 'different'; values: Array<{ result_id: number; value: unknown }> }>
  }
}

export type CandidateBacktestContext = {
  batch_id: string
  strategy_name?: string
  analysis_context?: string
  stock_code: string
  stock_name: string | null
  generated_at: string
  data_version: string | null
  strategy: BacktestExperiment['strategy'] | null
  available_start: string | null
  available_end: string | null
  unavailable_reason: string | null
}

export type TradeExecution = {
  id: number
  order_id: number
  stock_code: string
  stock_name: string
  side: 'BUY' | 'SELL'
  fill_price: number
  fill_quantity: number
  fee: number
  tax: number
  executed_at: string
}

export type HistoryRangeSyncPayload = {
  codes?: string[]
  user_id?: number
  start_date: string
  end_date: string
  run_id?: string
}

export type SyncTargetPreview = {
  holding_codes: string[]
  entry_candidate_codes: string[]
  selection_mode: string
  codes: string[]
  watchlist_codes: string[]
  default_pool_codes: string[]
  default_pool_industries: string[]
  default_pool_items: Array<{
    code: string
    name: string
    industry?: string | null
  }>
  tradable_pool_codes: string[]
  tradable_pool_items: Array<{
    code: string
    name: string
    industry?: string | null
  }>
}

export type StockUniverseSyncResult = {
  synced_count: number
}

export type SyncProgress = {
  run_id: string
  job_name: string
  status: 'running' | 'completed' | 'partial' | 'failed' | 'skipped'
  results: Array<{ code: string | null; status: string; synced_rows: number; reason: string | null }>
  total_codes: number
  completed_codes: number
  synced_codes: number
  synced_rows: number
  skipped_codes: string[]
  failed_codes: string[]
  pending_codes: string[]
  current_code?: string | null
  started_at: string
  finished_at?: string | null
  error_message?: string | null
}

export type HistoryRangeSyncResult = SyncTargetPreview & {
  readiness?: Record<string, DailyDataReadiness>
  retry_codes?: string[]
  start_date: string
  end_date: string
  synced_codes: number
  synced_rows: number
  skipped_codes: string[]
  failed_codes: string[]
}

export type MarketLeaderItem = {
  code: string
  name: string
  close_price: number
  change_percent: number
  volume: number
  turnover?: number | null
}

export type MarketOverview = {
  as_of_date: string
  top_gainers: MarketLeaderItem[]
  top_losers: MarketLeaderItem[]
  top_volume: MarketLeaderItem[]
}

export type WatchQuote = {
  market: 'TW' | 'US'
  code: string
  as_of: string | null
  close: number | null
  change_pct: number | null
  closes: number[]
  source: string
  issue: string | null
}

export type WatchlistItem = {
  id: number
  user_id: number
  code: string
  name: string
  market: string
  industry?: string | null
  note?: string | null
  created_at: string
}

export type ResearchCondition = {
  key: string; label: string; value: number | boolean; comparison: string
  threshold: number | boolean; unit: string; passed: boolean
}

export type CandidateResult = {
  qualification?: { eligible: boolean; reason: string; instrument_type: string; classification_source: string }
  stock_code: string; stock_name: string | null; industry: string | null
  status: 'candidate' | 'excluded' | 'blocked' | 'failed'; signal: string | null
  signal_id: number | null; reason: string | null; data_readiness: DailyDataReadiness | null
  indicators: Record<string, unknown>
  evidence: { version: string; conditions: ResearchCondition[]; invalidation: string; risks: string[]; limitations: string[] } | null
  ranking?: {
    status: 'ranked' | 'not_candidate' | 'unavailable'; score: number | null; rank: number | null; reason: string | null
    components: (ResearchCondition & { weight: number; normalized_margin: number; points: number; contribution: number })[]
  }
}

export type CandidateBatchSummary = {
  shortlist?: { version: string; limit: number; codes: string[]; qualified_candidates: number; notice: string }
  id: string; strategy_name: string; strategy_version: string; strategy_title: string
  analysis_context: 'after_close' | 'intraday'; generated_at: string; data_version: string
  data_timing?: Record<string, ResearchDataTiming>
  universe: { selection: string; codes: string[]; notice: string }
  ranking_policy?: {
    version: string; supported: boolean; component_keys: string[]; formula: string
    score_decimals: number; tie_breaker: string; notice: string
  }
}

export type ResearchDataTiming = {
  granularity: '1d'; price_as_of: string | null; time_precision: 'trading_date'; delay_status: string
}

export type ResearchCapabilities = Record<'after_close' | 'intraday', {
  label: string; data_granularity: string; candidate_available: boolean; backtest_available: boolean
  quote_observation_available: boolean; reason_code: string | null; reason: string
}>

export type MinuteSourceCapabilities = {
  status: 'not_configured' | 'permission_missing' | 'insufficient_data' | 'available'
  selected_source: string | null; ready_for_retention: boolean; reason: string
  sources: {
    id: string; name: string; verification: 'documentation_only'; checked_on: string
    fields: Record<string, { value: string; source_url: string }>
  }[]
}

export type MinutePreflightReport = {
  id: string; report_version: number; created_at: string
  status: MinuteSourceCapabilities['status']; selected_source: string | null
  ready_for_retention: boolean; reason: string; external_check_performed: boolean
  request: { codes: string[]; dates: string[] }
  permission_declaration: {
    reference?: string | null; reference_recorded: boolean
    retention_confirmed: boolean; member_sharing_confirmed: boolean; cost_confirmed: boolean
  }
  contract?: { basis: string; reference: string | null; timestamp_label: string; adjustment: string }
  availability_scope?: string
  source_documentation?: MinuteSourceCapabilities['sources'][number] | null
  observations: {
    code: string; date: string; status: MinuteSourceCapabilities['status']; error_code: string | null
    reason: string; retryable: boolean
    quality?: MinuteSampleQuality
  }[]
}

export type MinuteSampleQuality = {
  granularity: string | null; bar_count: number; first_price_time: string | null; last_price_time: string | null
  timezone: string; timestamp_label: string; adjustment: string; volume_unit: string; zero_volume_bars: number
  session_boundaries_covered: boolean; content_hash: string; issues: string[]
  gaps: { after: string; before: string; missing_labels: number; cause: string }[]
}

export type MinuteSyncJob = {
  id: string; preflight_id: string; status: 'running' | 'succeeded' | 'partial' | 'failed'
  created_at: string; finished_at: string | null; snapshot_id: string | null
  request: MinutePreflightReport['request']; observations: { code: string; date: string; quality: MinuteSampleQuality }[]
  error_code: string | null; reason: string; retry_of: string | null
  failed_sample: { code: string; date: string; retryable: boolean } | null
}

export type MinuteSnapshot = {
  id: string; schema_version: number; source: string; granularity: string; created_at: string; sync_id: string
  request: MinutePreflightReport['request']; permission_declaration: MinutePreflightReport['permission_declaration']
  contract: NonNullable<MinutePreflightReport['contract']>; content_hash: string
  samples: { code: string; date: string; received_at: string; payload: unknown; quality: MinuteSampleQuality }[]
}

export type CandidateBatch = CandidateBatchSummary & {
  results: CandidateResult[]
  current_validity?: Record<string, { usable: boolean; reason: string }>
}
