import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { useSession } from '../../shared/session/session'
import { useDeskPositions } from '../../workspace/scope'
import { Link } from 'react-router-dom'

export function WatchButton({ code }: { code: string }) {
  const { user } = useSession()
  const { watching, watch } = useDeskPositions()
  const client = useQueryClient()
  const add = useMutation({
    mutationFn: (symbol: string) => api.addWatchlist(user!.id, symbol),
    onSuccess: () => Promise.all(['watchlist', 'daily-selection', 'research-exclusions'].map(key =>
      client.invalidateQueries({ queryKey: [key, user?.id] }))),
  })
  if (watching.has(code)) return <Link to="/research?view=watchlist">已關注 →</Link>
  return <div><button type="button" disabled={!watch.isSuccess || add.isPending}
    onClick={() => add.mutate(code)}>{add.isPending ? '加入中…' : '加入關注'}</button>
    {add.isError && <p role="alert">{add.error.message}</p>}</div>
}
