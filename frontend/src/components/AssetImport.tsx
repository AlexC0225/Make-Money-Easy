import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { isApiError, request } from '../api/client'
import type { PersonalAssetsResponse } from '../types/personalAssets'

export function AssetImport() {
  const queryClient = useQueryClient()
  const [file, setFile] = useState<File>()
  const update = useMutation({
    mutationFn: (workbook: File) => request<PersonalAssetsResponse>('/personal-assets/import', {
      method: 'POST', headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' },
      body: workbook,
    }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['personal-assets'] })
    },
  })
  const error = isApiError(update.error) && typeof update.error.detail === 'string' ? update.error.detail : update.error?.message
  return <details className="record-decision">
    <summary>手動更新試算表資產</summary>
    <p>可在本機 Codex 請它「同步我的試算表資產」。也可從 Google 試算表下載 Microsoft Excel 檔，在此匯入最新一份。</p>
    <p>匯入會取代本機的兩人資產快照。只讀取檔內已計算的價格與匯率，不執行公式，不會修改雲端文件或模擬持倉。</p>
    <form onSubmit={event => {
      event.preventDefault()
      if (file && !update.isPending) update.mutate(file)
    }}>
      <label>選擇試算表檔案<input type="file" accept=".xlsx" disabled={update.isPending} onChange={event => {
        setFile(event.target.files?.[0])
        update.reset()
      }} /></label>
      <button type="submit" className="primary-button" disabled={!file || update.isPending || update.isSuccess || file.size > 5 * 1024 * 1024}>
        {update.isPending ? '檢查中…' : '匯入並更新兩人資產'}
      </button>
    </form>
    {file && file.size > 5 * 1024 * 1024 && <p role="alert">檔案須小於或等於 5 MB。</p>}
    {error && <p role="alert">{error}</p>}
    {update.isSuccess && <p role="status">已從 Excel 檔更新兩人資產。</p>}
  </details>
}
