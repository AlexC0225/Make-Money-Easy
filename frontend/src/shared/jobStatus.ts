export function jobStatusLabel(status?: string) {
  switch (status) {
    case 'completed': return '已完成'
    case 'partial': return '部分完成'
    case 'failed': return '失敗'
    case 'skipped': return '已略過'
    case 'running': return '進行中'
    case 'pending': return '資料待補'
    default: return '狀態未知'
  }
}

export function jobTime(value: string) {
  return new Date(value).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false }) + '（台灣時間）'
}
