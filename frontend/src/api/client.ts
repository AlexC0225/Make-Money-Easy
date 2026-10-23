const API_PREFIX = '/api/v1'

type RequestOptions = RequestInit & {
  params?: Record<string, string | number | boolean | undefined>
}

export class ApiError extends Error {
  status: number
  detail: unknown

  constructor(message: string, status: number, detail?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError
}

function errorMessage(detail: unknown, status: number) {
  if (status >= 500) return '服務暫時無法使用，請稍後重試。'
  if (status === 401) return typeof detail === 'string' && /[\u3400-\u9fff]/.test(detail) ? detail : '登入已失效，請重新登入。'
  if (status === 403) return '沒有權限執行此操作。'
  if (status === 429) return '請求過於頻繁，請稍後重試。'
  if (status === 422) return '請修正欄位後再儲存。'
  if (status === 409) return '資料已更新，請檢視目前內容後重試。'
  if (typeof detail === 'string' && /[\u3400-\u9fff]/.test(detail)) return detail
  if (status === 404) return '找不到要求的資料，請重新整理後重試。'
  return '無法完成此操作，請檢查輸入後重試。'
}

export function fieldValidationMessage(error: { type?: string; msg?: string; ctx?: Record<string, unknown> }) {
  if (error.type === 'round_lot') return `股數須為 ${error.ctx?.lot_size} 的倍數。`
  if (error.type === 'missing') return '請填寫此欄位。'
  if (error.type?.startsWith('int_')) return '請輸入有效整數。'
  if (error.type?.startsWith('float_')) return '請輸入有效數值。'
  if (error.type === 'greater_than') return `數值必須大於 ${error.ctx?.gt}。`
  if (error.type === 'less_than_equal') return `數值不可超過 ${error.ctx?.le}。`
  if (error.msg && /[\u3400-\u9fff]/.test(error.msg)) return error.msg
  return '請檢查此欄位的輸入。'
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { params, headers, ...rest } = options
  const search = new URLSearchParams()

  if (params) {
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined) {
        search.set(key, String(value))
      }
    })
  }

  const response = await fetch(`${API_PREFIX}${path}${search.size ? `?${search}` : ''}`, {
    headers: {
      'Content-Type': 'application/json',
      'X-MME-Request': '1',
      ...headers,
    },
    ...rest,
    credentials: 'same-origin',
  }).catch((error: unknown) => {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError('連線失敗，請檢查網路後重試。', 0)
  })

  if (!response.ok) {
    if (response.status === 401 && path !== '/users/login' && path !== '/users/me') {
      window.dispatchEvent(new Event('mme-session-expired'))
    }
    const payload = (await response.json().catch(() => null)) as { detail?: unknown } | null
    const detail = payload?.detail
    throw new ApiError(errorMessage(detail, response.status), response.status, detail)
  }

  if (response.status === 204) {
    return undefined as T
  }

  return response.json() as Promise<T>
}

export { request }
