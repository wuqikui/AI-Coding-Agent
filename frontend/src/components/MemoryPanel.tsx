/** 记忆面板只在打开时加载。项目切换重置会话，不把旧消息重新提交到新项目。 */
import { useEffect, useState } from 'react'
import { Button, Drawer, Input, List, Popconfirm, Select, Space, Spin, Tabs, Typography, message } from 'antd'
import api from '../api/client'
import { useChatStore } from '../store/chat'

type Project = { id: string; name: string }
type Snapshot = {
  categories: Record<string, string>
  preferences: string
  notes: Record<string, string>
  history: { id: number; body: string; category: string; created: string }[]
}

export default function MemoryPanel({ onSwitch }: { onSwitch: () => void }) {
  const { projectId, isStreaming, openProject } = useChatStore()
  const [open, setOpen] = useState(false)
  const [projects, setProjects] = useState<Project[]>([])
  const [data, setData] = useState<Snapshot>()
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState(0)
  const params = { project_id: projectId ?? '' }
  const dirty = Object.keys(draft).length > 0

  useEffect(() => {
    if (!open) return
    const request = new AbortController()
    const config = { signal: request.signal }
    setData(undefined)
    setDraft({})
    Promise.all([
      api.get<unknown, Project[]>('/agent/projects', config),
      api.get<unknown, Snapshot>('/agent/memory', { ...config, params: { project_id: projectId ?? '' } }),
    ]).then(([list, snapshot]) => {
      if (request.signal.aborted) return
      setProjects(list)
      setData(snapshot)
    }).catch(error => {
      if (!request.signal.aborted) {
        message.error(error.message)
        setOpen(false)
      }
    })
    return () => request.abort()
  }, [open, projectId, version])

  async function apply(action: 'save' | 'delete', itemId?: number) {
    setBusy(true)
    try {
      if (action === 'save') {
        // 只提交编辑过的分类，避免一个窗口保存时覆盖另一个窗口编辑的其他分类。
        const { preferences, ...notes } = draft
        await api.patch('/agent/memory', { preferences, notes }, { params })
      } else {
        await api.delete('/agent/memory', { params: { ...params, item_id: itemId } })
      }
      setVersion(v => v + 1)
      message.success('记忆已更新')
    } catch (error) {
      message.error(error instanceof Error ? error.message : '操作失败')
    } finally { setBusy(false) }
  }

  function field(key: string, label: string, initial: string) {
    return <div key={key} style={{ marginBottom: 12 }}>
      <Typography.Text strong>{label}</Typography.Text>
      <Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} disabled={busy}
        maxLength={key === 'preferences' ? 1000 : 1200}
        placeholder="留空并保存可删除此项" value={draft[key] ?? initial}
        onChange={e => setDraft({ ...draft, [key]: e.target.value })} />
    </div>
  }

  return <>
    <Button size="small" disabled={isStreaming} onClick={() => setOpen(true)}>项目与记忆</Button>
    <Drawer title="项目与记忆" width={510} open={open} onClose={() => {
      if (!busy && (!dirty || window.confirm('放弃未保存的修改？'))) setOpen(false)
    }} extra={<Button type="primary" disabled={!dirty || busy} onClick={() => apply('save')}>保存修改</Button>}>
      {!data ? <Spin /> : <>
        <Select style={{ width: '100%' }} placeholder="选择已有项目继续开发" showSearch
          optionFilterProp="label" value={projectId ?? undefined} disabled={busy || dirty}
          options={projects.map(p => ({ value: p.id, label: p.name + ' · ' + p.id }))}
          onChange={id => {
            if (id !== projectId && window.confirm('切换项目将清空当前会话和输入草稿，已保存的文件与记忆会保留。')) {
              openProject(id)
              onSwitch()
              setOpen(false)
            }
          }} />
        <Typography.Paragraph type="secondary" style={{ marginTop: 10 }}>
          个人偏好跨项目使用。人工记录优先于同类自动摘要。开启记忆时，相关内容将随任务发送给当前模型。
        </Typography.Paragraph>
        <Tabs items={[
          { key: 'profile', label: '个人偏好', children: field('preferences', '常用语言、框架、编码与沟通习惯', data.preferences) },
          { key: 'notes', label: '项目记录', disabled: !projectId, children:
            Object.entries(data.categories).map(([key, label]) => field(key, label, data.notes[key] ?? '')) },
          { key: 'history', label: '自动摘要', disabled: !projectId, children:
            <List dataSource={data.history} locale={{ emptyText: '尚无摘要' }} renderItem={item =>
              <List.Item actions={[<Popconfirm key="delete" title="删除此条摘要？" onConfirm={() => apply('delete', item.id)}>
                <Button disabled={dirty || busy} type="link" danger>删除</Button>
              </Popconfirm>]}>
                <List.Item.Meta title={data.categories[item.category] + ' · ' + item.created + ' UTC'} description={item.body} />
              </List.Item>} /> },
        ]} />
        {projectId && <Space>
          <Popconfirm title="清空本项目的人工记录和摘要？" description="保留个人偏好、会话和工程文件。"
            onConfirm={() => apply('delete')}>
            <Button danger disabled={busy || dirty}>清空项目记忆</Button>
          </Popconfirm>
        </Space>}
      </>}
    </Drawer>
  </>
}
