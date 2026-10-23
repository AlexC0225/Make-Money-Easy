import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import { Panel } from '../components/Panel'
import { QueryStatus } from '../components/QueryStatus'
import { useSession } from '../lib/session'
import type { MemberCreatePayload } from '../types/api'

export function MembersPage() {
  const { user } = useSession()
  const queryClient = useQueryClient()
  const queryKey = ['members', user?.id]
  const members = useQuery({ queryKey, queryFn: api.listMembers })
  const [form, setForm] = useState<MemberCreatePayload>({ username: '', email: '', password: '' })
  const [notice, setNotice] = useState('')
  const create = useMutation({
    mutationFn: api.createMember,
    onSuccess: (member) => {
      setForm({ username: '', email: '', password: '' })
      setNotice(`已新增 ${member.username}，請以私密管道交付初始密碼。`)
      void queryClient.invalidateQueries({ queryKey })
    },
  })
  const update = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) => api.setMemberEnabled(id, enabled),
    onSuccess: (member) => {
      setNotice(member.login_enabled ? `已啟用 ${member.username}，請重新登入。` : `已停用 ${member.username}，既有登入已撤銷。`)
      void queryClient.invalidateQueries({ queryKey })
    },
  })
  return <div className="page-stack">
    <header className="page-header"><h1>成員管理</h1><p>管理固定成員的登入資格。每位成員的持倉、自選與研究紀錄仍由本人存取。</p></header>
    {notice ? <p role="status">{notice}</p> : null}
    <Panel title="新增固定成員">
      <p>新增後即可登入，預設模擬本金為 1,000,000 元；成員可在自己的工作區設定調整。</p>
      <form className="stack-form" onSubmit={(event) => { event.preventDefault(); setNotice(''); create.mutate(form) }}>
        <label htmlFor="member-username">成員帳號</label>
        <input id="member-username" required minLength={3} maxLength={64} autoComplete="off" value={form.username}
          onChange={(event) => setForm({ ...form, username: event.target.value })} />
        <label htmlFor="member-email">電子郵件</label>
        <input id="member-email" type="email" required autoComplete="off" value={form.email}
          onChange={(event) => setForm({ ...form, email: event.target.value })} />
        <label htmlFor="member-password">初始密碼</label>
        <input id="member-password" type="password" required minLength={15} maxLength={128} autoComplete="new-password" value={form.password}
          onChange={(event) => setForm({ ...form, password: event.target.value })} />
        <p>密碼需 15 至 128 個字元，請使用獨立密碼。</p>
        {create.error ? <p role="alert">{create.error.message}</p> : null}
        <button className="primary-button" type="submit" disabled={create.isPending}>{create.isPending ? '新增中…' : '新增成員'}</button>
      </form>
    </Panel>
    <Panel title="固定成員">
      <p>停用會撤銷所有登入並暫停策略計畫；重新啟用後須再次登入，並由成員自行恢復計畫。管理者帳號無法在此停用。</p>
      <QueryStatus query={members} label="成員清單" />
      {update.error ? <p role="alert">{update.error.message}</p> : null}
      {members.data ? <div className="table-wrap"><table><thead><tr><th>帳號</th><th>電子郵件</th><th>角色</th><th>狀態</th><th>操作</th></tr></thead>
        <tbody>{members.data.map((member) => <tr key={member.id}>
          <td>{member.username}</td><td>{member.email}</td><td>{member.is_admin ? '管理者' : '成員'}</td>
          <td>{member.login_enabled ? '已啟用' : '已停用'}</td>
          <td>{member.is_admin ? '管理者保留' : <button type="button" className="ghost-button" disabled={update.isPending || members.isFetching}
            onClick={() => { setNotice(''); update.mutate({ id: member.id, enabled: !member.login_enabled }) }}>{member.login_enabled ? '停用' : '啟用'}</button>}</td>
        </tr>)}</tbody></table></div> : null}
    </Panel>
  </div>
}
