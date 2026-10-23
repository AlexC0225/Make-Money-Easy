import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useSession } from '../lib/session'

export function LoginPage() {
  const session = useSession()
  const [form, setForm] = useState({ login: '', password: '' })
  const login = useMutation({ mutationFn: session.login })
  return <main className="auth-shell">
    <section className="auth-hero"><div className="auth-hero-copy">
      <h1>登入股票研究工作區</h1>
      <p>查看股票建議、驗證回測，並管理自己的模擬投資組合。</p>
    </div></section>
    <section className="auth-panel"><div className="auth-card">
      <h2>登入</h2>
      <p>使用管理者已啟用的帳號與密碼。首次使用或忘記密碼，請聯絡工作區管理者。</p>
      <form className="stack-form" onSubmit={(event) => { event.preventDefault(); login.mutate(form) }}>
        <label>帳號<input autoComplete="username" required value={form.login}
          onChange={(event) => setForm({ ...form, login: event.target.value })} /></label>
        <label>密碼<input type="password" autoComplete="current-password" required maxLength={128} value={form.password}
          onChange={(event) => setForm({ ...form, password: event.target.value })} /></label>
        {login.error ? <p role="alert">{login.error.message}</p> : null}
        <button className="primary-button" disabled={login.isPending} type="submit">{login.isPending ? '登入中…' : '登入'}</button>
      </form>
    </div></section>
  </main>
}
