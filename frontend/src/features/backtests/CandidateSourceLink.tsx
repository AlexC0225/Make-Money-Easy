import { Link } from 'react-router-dom'
import type { CandidateBacktestContext } from '../../api/contracts'

export function CandidateSourceLink({ source }: { source: CandidateBacktestContext }) {
  const query = new URLSearchParams({ candidate_batch: source.batch_id })
  const strategy = source.strategy_name ?? source.strategy?.name
  const context = source.analysis_context ?? source.strategy?.analysis_context
  if (strategy) query.set('candidate_strategy', strategy)
  if (context) query.set('candidate_context', context)
  return <Link to={`/signals?${query}`}>查看來源候選批次</Link>
}
