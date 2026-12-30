import { useDeskScope } from './scope'

export function ScopePicker({ disabled }: { disabled?: boolean }) {
  const { scope, setScope } = useDeskScope()
  return <div role="group" className="close-scope" aria-label="帳戶範圍">
    {(['CCC', 'YA', 'both'] as const).map(key => <button key={key} type="button" disabled={disabled}
      aria-pressed={scope === key} onClick={() => setScope(key)}>{key === 'both' ? '一起' : key}</button>)}
  </div>
}
