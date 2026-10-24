const PREFIX = 'mme-backtest-submissions:'

function readSubmissions(ownerId: number): Record<string, string> {
  const raw = window.sessionStorage.getItem(PREFIX + ownerId)
  if (!raw) return {}
  const parsed: unknown = JSON.parse(raw)
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) throw new Error('無法讀取待確認的回測提交識別。')
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => typeof value === 'string'))
}

export async function submitWithIdentity<T>(ownerId: number | null, intent: string, send: (key: string) => Promise<T>): Promise<T> {
  if (ownerId === null) throw new Error('請先登入再提交回測。')
  const submissions = readSubmissions(ownerId)
  const key = submissions[intent] ?? crypto.randomUUID()
  // Save before sending. A lost response or page reload must reuse this key.
  window.sessionStorage.setItem(PREFIX + ownerId, JSON.stringify({ ...submissions, [intent]: key }))
  return send(key)
}

export function startNewBacktestSubmission(ownerId: number | null, intent: string) {
  if (ownerId === null) return
  const submissions = readSubmissions(ownerId)
  delete submissions[intent]
  window.sessionStorage.setItem(PREFIX + ownerId, JSON.stringify(submissions))
}

export function clearBacktestSubmissions() {
  const keys = Object.keys(window.sessionStorage).filter((key) => key.startsWith(PREFIX))
  keys.forEach((key) => window.sessionStorage.removeItem(key))
}
