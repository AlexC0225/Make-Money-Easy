import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ScopePicker } from '../../workspace/ScopePicker'
import { useDeskScope } from '../../workspace/scope'
import { useDecisions, stamp, scopeName } from './ideaFeed'
import { IdeaEvidence, StudyLinks, TestIdea } from './IdeaEvidence'
import './DailyIdeas.css'

function Records() {
  const { scope } = useDeskScope()
  const [pages, setPages] = useState<number[]>([])
  const history = useDecisions(scope, pages.at(-1))
  const rows = history.data?.rows ?? []
  const last = rows.at(-1)
  return <>
    {history.isPending ? <p role="status">讀取決策紀錄…</p>
      : history.isError ? <p role="alert">無法讀取決策紀錄。 <button onClick={() => void history.refetch()}>重試</button></p>
      : !rows.length && <p>{scopeName(scope)} 尚無決策紀錄。 <Link to="/research?view=candidates">查看今日機會 →</Link></p>}
    {rows.map(({ id, evidence, note, action, created_at }) => <details key={id}>
      <summary><small>{created_at.slice(0, 4)} / {stamp(created_at)} {action === 'track' ? '追蹤' : '略過'}</small>
        <b>{evidence.code} {evidence.name}</b>{evidence.reasons.join(' ＋ ')}</summary>
      <article>
        {note && <p>我的理由 {note}</p>}
        <IdeaEvidence idea={evidence} archived />
        <small>保存版本 {evidence.version} · 當時的研究條件，未記為成交。再次驗證使用目前可用行情和本金。</small>
        <StudyLinks idea={evidence} />
        <TestIdea idea={evidence} owner={scope} />
      </article>
    </details>)}
    {(pages.length > 0 || history.data?.more) && <div className="close-actions">
      <button disabled={!pages.length} onClick={() => setPages(pages.slice(0, -1))}>較新</button>
      <button disabled={!history.data?.more || !last} onClick={() => last && setPages([...pages, last.id])}>較早</button>
    </div>}
  </>
}

export function DecisionArchive() {
  const { scope } = useDeskScope()
  return <section className="idea-archive">
    <div className="close-line"><h1>關注與決策</h1><ScopePicker /></div>
    <p>展開查看當時的價量、來源與失效條件。決策依帳戶範圍分開記錄，關注清單則由兩個帳戶共用。</p>
    <Records key={scope} />
  </section>
}
