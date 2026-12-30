import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../../api'
import { isApiError, request } from '../../api/client'
import { useSession } from '../../shared/session/session'
import { usePublicResearch, type PublicReport } from '../holdings/holdingResearch'
import type { SelectionBatch, SelectionResponse } from './selection'
import type { AssetOwner } from '../portfolio/assetTypes'
import { PublicResearch } from '../holdings/ResearchReport'
import { SelectionView } from './SelectionView'

const classicUrl = '/research?view=candidates&mode=classic'

function message(error: Error) {
  return isApiError(error) && [409, 503].includes(error.status) && typeof error.detail === 'string'
    ? error.detail : error.message
}

function CompanyEvidence({ code, batch }: { code: string; batch: SelectionBatch }) {
  async function read(revision?: string) {
    const data = await request<PublicReport & { batch_id: string }>('/selection/research', {
      method: 'POST', cache: 'no-store',
      body: JSON.stringify({ code, owner: batch.owner, batch_id: batch.batch_id,
        generate: !!revision, expected_revision: revision }),
    })
    if (data.symbol !== code || data.batch_id !== batch.batch_id) throw new Error('選股批次已變動。')
    return data
  }
  const research = usePublicResearch('TWD', code, batch.owner, ['selection', batch.batch_id], read, false)
  return <div className="rr rr-drawer">
    {!research.data && !research.error && !research.loading
      ? <button type="button" className="rr-button" onClick={research.refresh}>查閱公開資料</button>
      : <PublicResearch research={research} us={false} wide={false} />}
  </div>
}

export function SelectionWorkspace() {
  const { user } = useSession()
  const [params, setParams] = useSearchParams()
  const owner = params.get('owner') === 'YA' ? 'YA' : 'CCC'
  const client = useQueryClient()
  const key = ['daily-selection', user?.id, owner]
  const current = useQuery({
    queryKey: key, enabled: !!user, retry: false, gcTime: 0, refetchOnWindowFocus: true,
    queryFn: ({ signal }) => request<SelectionResponse>('/selection', { params: { owner }, cache: 'no-store', signal }),
  })
  const run = useMutation({
    mutationFn: (action: 'refresh' | 'validate') =>
      request<SelectionBatch>('/selection/' + action, { params: { owner }, method: 'POST' }),
    retry: false, gcTime: 0, networkMode: 'always',
    onSuccess: async data => {
      const target = ['daily-selection', user?.id, data.owner]
      await client.cancelQueries({ queryKey: target })
      client.setQueryData(target, data)
      if (owner !== data.owner) await current.refetch()
    },
  })
  const watch = useMutation({
    mutationFn: (code: string) => api.addWatchlist(user!.id, code),
    retry: false, gcTime: 0,
    onSuccess: () => Promise.all([
      client.invalidateQueries({ queryKey: ['watchlist', user?.id] }),
      client.invalidateQueries({ queryKey: ['daily-selection', user?.id] }),
    ]),
  })
  function changeOwner(next: AssetOwner) {
    if (next === owner || run.isPending || watch.isPending) return
    watch.reset()
    run.reset()
    const query = new URLSearchParams(params)
    query.set('owner', next)
    setParams(query, { replace: true })
  }
  const batch = current.data
  const error = run.error ?? watch.error ?? current.error
  const busy = run.isPending ? run.variables : null
  return <>
    {error && <div role="alert">{message(error)}{' '}
      <button onClick={() => {
        run.reset()
        watch.reset()
        void current.refetch()
      }}>重新讀取選股</button></div>}
    {busy && <div role="status">{busy === 'validate' ? '正在逐日驗證五條路線…' : '正在更新公開報表、選股及驗證…'}</div>}
    {batch?.batch_id != null
      ? <SelectionView key={owner} owner={owner} data={batch} classicUrl={classicUrl}
        busy={busy} onOwner={changeOwner}
        onRefresh={() => run.mutate('refresh')} onValidate={() => run.mutate('validate')}
        onWatch={code => watch.mutate(code)} watching={watch.isPending ? watch.variables : null}
        renderResearch={code => <CompanyEvidence key={batch.batch_id + code} code={code} batch={batch} />} />
      : current.isLoading ? <p role="status">讀取選股清單…</p>
        : <section className="panel">
          <h2>精選股票</h2>
          <p>{batch?.message ?? '尚未取得選股資料。'} 更新時會讀取本機日線及證交所報表，不使用 ChatGPT。</p>
          <div className="inline-actions">
            <button type="button" className="primary-button" disabled={!!busy}
              onClick={() => run.mutate('refresh')}>更新選股</button>
            <Link to={classicUrl}>原有技術策略</Link>
          </div>
        </section>}
  </>
}
