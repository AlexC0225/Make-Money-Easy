import { request } from './client'
import type {
  MinuteSourceCapabilities,
  MinutePreflightReport,
  MinuteSyncJob,
  MinuteSnapshot,
  ResearchCapabilities,
  AutomationConfig,
  CandidateBatch,
  CandidateBacktestContext,
  CandidateBatchSummary,
  DailyDataReadiness,
  AutomationConfigUpdatePayload,
  AutomationRunResult,
  BacktestResult,
  BacktestJob,
  BacktestComparison,
  BacktestRunPayload,
  BacktestSnapshot,
  BacktestDataPreflight,
  HistoricalRange,
  HistoryRangeSyncPayload,
  HistoryRangeSyncResult,
  LoginPayload,
  LoginResponse,
  MarketOverview,
  Member,
  MemberCreatePayload,
  ListSignalsOptions,
  PortfolioBootstrapPayload,
  PortfolioBootstrapResponse,
  PortfolioSummary,
  Position,
  PaperOrder,
  Quote,
  SingleUserResponse,
  TradeExecution,
  StockUniverseSyncResult,
  StockLookupItem,
  StrategyDefinition,
  StrategyRunPayload,
  StrategySignal,
  SyncProgress,
  SyncTargetPreview,
  UserProfile,
  WatchlistItem,
  WatchQuote,
} from './contracts'

export const api = {
  listMinuteSyncs: () => request<MinuteSyncJob[]>('/minute-data/syncs'),
  syncMinuteHistory: (preflightId: string) => request<MinuteSyncJob>('/minute-data/syncs', {
    method: 'POST', body: JSON.stringify({ preflight_id: preflightId }),
  }),
  retryMinuteSync: (id: string) => request<MinuteSyncJob>(`/minute-data/syncs/${encodeURIComponent(id)}/retry`, { method: 'POST' }),
  getMinuteSnapshot: (id: string) => request<MinuteSnapshot>(`/minute-data/snapshots/${encodeURIComponent(id)}`),
  getMinuteSourceCapabilities: () => request<MinuteSourceCapabilities>('/minute-data/capabilities'),
  listMinutePreflights: () => request<MinutePreflightReport[]>('/minute-data/preflights'),
  runMinutePreflight: (payload: { codes: string[]; dates: string[] }) => request<MinutePreflightReport>('/minute-data/preflights', {
    method: 'POST', body: JSON.stringify(payload),
  }),
  getResearchCapabilities: () => request<ResearchCapabilities>('/strategies/research-capabilities'),
  createCandidateBatch: (strategyName: string, codes?: string[]) => request<CandidateBatch>('/strategies/candidate-batches', {
    method: 'POST', body: JSON.stringify({ strategy_name: strategyName, analysis_context: 'after_close', codes }),
  }),
  listCandidateBatches: (strategyName: string, context: string, offset = 0) => request<CandidateBatchSummary[]>('/strategies/candidate-batches', {
    params: { strategy_name: strategyName, analysis_context: context, limit: 20, offset },
  }),
  getCandidateBatch: (id: string) => request<CandidateBatch>(`/strategies/candidate-batches/${encodeURIComponent(id)}`),
  getResearchExclusions: () => request<string[]>('/watchlist/exclusions'),
  excludeResearchStock: (code: string) => request<void>(`/watchlist/exclusions/${encodeURIComponent(code)}`, { method: 'PUT' }),
  restoreResearchStock: (code: string) => request<void>(`/watchlist/exclusions/${encodeURIComponent(code)}`, { method: 'DELETE' }),
  compareBacktests: (ids: number[]) => request<BacktestComparison>(`/backtests/compare?${new URLSearchParams(ids.map((id) => ['result_ids', String(id)]))}`),
  getCandidateBacktestContext: (id: string, code: string) => request<CandidateBacktestContext>(
    `/strategies/candidate-batches/${encodeURIComponent(id)}/backtest-context`, { params: { code } }),
  submitBacktestJob: (payload: BacktestRunPayload, submissionKey: string) => request<BacktestJob>('/backtest-jobs', {
    method: 'POST', headers: { 'Idempotency-Key': submissionKey }, body: JSON.stringify(payload),
  }),
  retryBacktestJob: (id: string, submissionKey: string) => request<BacktestJob>(`/backtest-jobs/${encodeURIComponent(id)}/retry`, {
    method: 'POST', headers: { 'Idempotency-Key': submissionKey },
  }),
  listBacktestJobs: (limit = 20, beforeId?: string) => request<BacktestJob[]>('/backtest-jobs', { params: { limit, before_id: beforeId } }),
  getBacktestJob: (id: string) => request<BacktestJob>(`/backtest-jobs/${encodeURIComponent(id)}`),
  preflightBacktest: (payload: BacktestRunPayload) => request<BacktestDataPreflight>('/backtests/preflight', {
    method: 'POST', body: JSON.stringify(payload),
  }),
  listMembers: () => request<Member[]>('/members'),
  createMember: (payload: MemberCreatePayload) => request<Member>('/members', {
    method: 'POST', body: JSON.stringify(payload),
  }),
  setMemberEnabled: (memberId: number, enabled: boolean) => request<Member>(`/members/${memberId}`, {
    method: 'PATCH', body: JSON.stringify({ login_enabled: enabled }),
  }),
  getOrders: (userId: number, limit = 30) => request<PaperOrder[]>('/portfolio/orders', { params: { user_id: userId, limit } }),
  getDailyReadiness: (code: string) => request<DailyDataReadiness>(`/stocks/${encodeURIComponent(code)}/readiness`),
  bootstrapPortfolio: (payload: PortfolioBootstrapPayload) =>
    request<PortfolioBootstrapResponse>('/portfolio/bootstrap', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getSingletonUser: () => request<SingleUserResponse>('/users/singleton'),
  getSession: () => request<LoginResponse>('/users/me'),
  logoutUser: () => request<void>('/users/logout', { method: 'POST' }),
  loginUser: (payload: LoginPayload) =>
    request<LoginResponse>('/users/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getUser: (userId: number) => request<UserProfile>(`/users/${userId}`),
  getPortfolioSummary: (userId: number) =>
    request<PortfolioSummary>('/portfolio', { params: { user_id: userId } }),
  getPositions: (userId: number) =>
    request<Position[]>('/portfolio/positions', {
      params: { user_id: userId, include_closed: false },
    }),
  getTrades: (userId: number, limit = 20) =>
    request<TradeExecution[]>('/portfolio/trades', {
      params: { user_id: userId, limit },
    }),
  searchStocks: (query: string, limit = 10) =>
    request<StockLookupItem[]>('/stocks/search', {
      params: { q: query, limit },
    }),
  getQuote: (code: string, options?: { forceRefresh?: boolean }) =>
    request<Quote>(`/stocks/${code}/quote`, {
      params: options?.forceRefresh ? { force_refresh: true } : undefined,
    }),
  getHistoryRange: (code: string, startDate: string, endDate: string) =>
    request<HistoricalRange>(`/stocks/${code}/history-range`, {
      params: { start_date: startDate, end_date: endDate },
    }),
  listStrategies: () => request<StrategyDefinition[]>('/strategies/catalog'),
  getAutomationConfig: (userId: number) => request<AutomationConfig>(`/strategies/automation/${userId}`),
  updateAutomationConfig: (userId: number, payload: AutomationConfigUpdatePayload) =>
    request<AutomationConfig>(`/strategies/automation/${userId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  runAutomationNow: () =>
    request<AutomationRunResult>('/jobs/run/automation', {
      method: 'POST',
    }),
  runStrategy: (payload: StrategyRunPayload) =>
    request<StrategySignal>('/strategies/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listSignals: (options: ListSignalsOptions = {}) =>
    request<StrategySignal[]>('/strategies/signals', {
      params: {
        scope: options.scope ?? 'market',
        analysis_context: options.analysisContext,
        strategy_version: options.strategyVersion,
        limit: options.limit,
        strategy_name: options.strategyName,
        latest_only: options.latestOnly,
        industry: options.industry,
      },
    }),
  listBacktests: (limit = 8, beforeId?: number) =>
    request<BacktestResult[]>('/backtests', { params: { limit, before_id: beforeId } }),
  getBacktest: (id: number) => request<BacktestResult>(`/backtests/${id}`),
  getBacktestSnapshot: (id: number) => request<BacktestSnapshot>(`/backtests/${id}/snapshot`),
  rerunBacktest: (id: number) => request<BacktestResult>(`/backtests/${id}/rerun`, { method: 'POST' }),
  runBacktest: (payload: BacktestRunPayload) =>
    request<BacktestResult>('/backtests/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  syncStocks: (runId?: string) =>
    request<StockUniverseSyncResult>('/jobs/sync/stocks', {
      method: 'POST',
      params: { run_id: runId },
    }),
  getSyncTargets: (userId?: number, strategyName?: string) =>
    request<SyncTargetPreview>('/jobs/sync/targets', {
      params: { user_id: userId, strategy_name: strategyName },
    }),
  getSyncProgress: (runId: string) =>
    request<SyncProgress>(`/jobs/sync/progress/${runId}`),
  listSyncJobs: (offset = 0) => request<SyncProgress[]>('/jobs/sync/progress', { params: { limit: 20, offset } }),
  listAutomationJobs: (offset = 0) => request<AutomationRunResult[]>('/jobs/automation', { params: { limit: 20, offset } }),
  getAutomationJob: (runId: string) => request<AutomationRunResult>(`/jobs/automation/${runId}`),
  syncHistoryRange: (payload: HistoryRangeSyncPayload) =>
    request<HistoryRangeSyncResult>('/jobs/sync/history-range', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getMarketOverview: (limit = 10) =>
    request<MarketOverview>('/market/overview', { params: { limit } }),
  getWatchQuotes: (userId: number, signal: AbortSignal) =>
    request<WatchQuote[]>('/watchlist/quotes', { params: { user_id: userId }, signal, cache: 'no-store' }),
  getWatchlist: (userId: number) =>
    request<WatchlistItem[]>('/watchlist', { params: { user_id: userId } }),
  addWatchlist: (userId: number, code: string, note?: string, market: 'TW' | 'US' = 'TW') =>
    request<WatchlistItem>('/watchlist', {
      method: 'POST',
      body: JSON.stringify({ user_id: userId, code, note, market }),
    }),
  removeWatchlist: (userId: number, code: string) =>
    request<void>(`/watchlist/${code}`, {
      method: 'DELETE',
      params: { user_id: userId },
    }),
}
