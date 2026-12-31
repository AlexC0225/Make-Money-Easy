import { useState } from 'react'

// The router can still be rendering the previous query when the next key arrives.
// Keep the input synchronous without putting a second filter on the results.
export function ResearchSearch({ value, placeholder, onChange }: {
  value: string; placeholder: string; onChange: (text: string) => void
}) {
  const [editing, setEditing] = useState<string | null>(null)
  return <input type="search" aria-label={placeholder} placeholder={placeholder}
    value={editing ?? value} onBlur={() => setEditing(null)}
    onChange={e => {
      setEditing(e.target.value)
      onChange(e.target.value)
    }} />
}
