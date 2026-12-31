export type AssetOwner = 'CCC' | 'YA'
export type Currency = 'TWD' | 'USD'

export type AssetPosition = {
  symbol: string
  currency: Currency
  shares: number
  price: number
  value: number  // Original currency
  value_twd: number
  weight: number  // Fraction of total assets, including cash
  owners: AssetOwner[]
}

export type AssetSummary = {
  owner: AssetOwner
  cash: { TWD: number; USD: number } // Original currencies, all accounts
  cash_twd: number
  cash_ratio: number | null
  tw_stocks_twd: number
  us_stocks_twd: number
  usd_ratio: number | null  // USD stocks and USD cash, as a fraction of total assets
  total_twd: number
  positions: AssetPosition[]  // Descending by market value
}

export type PersonalAssetsResponse = {
  snapshot: null | {
    source: 'google_sheets' | 'xlsx'
    imported_at: string
    sheet_modified_at: string | null
    usd_twd: number
    summaries: Record<AssetOwner, AssetSummary>
  }
  stale: boolean
  sync?: {
    status: 'ok' | 'error' | 'unknown'
    checked_at: string | null
    failed: boolean
  }
}
