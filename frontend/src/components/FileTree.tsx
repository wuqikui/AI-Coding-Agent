import { useEffect, useState } from 'react'
import { Tree, Spin, Empty, Typography, theme } from 'antd'
import type { DataNode } from 'antd/es/tree'
import { FolderOutlined, FileOutlined } from '@ant-design/icons'
import api from '../api/client'

const { Text } = Typography

interface FileEntry {
  name: string
  path: string
  is_dir: boolean
}

// 把工程文件条目整理为树节点，保留完整路径以区分不同目录中的同名文件。
function toTreeNodes(entries: FileEntry[]): DataNode[] {
  const nodes = new Map<string, DataNode>()
  for (const entry of entries) {
    nodes.set(entry.path, {
      key: entry.path,
      title: entry.name,
      isLeaf: !entry.is_dir,
      selectable: !entry.is_dir,
      icon: entry.is_dir ? <FolderOutlined /> : <FileOutlined />,
      children: entry.is_dir ? [] : undefined,
    })
  }
  const roots: DataNode[] = []
  for (const [path, node] of nodes) {
    const parent = nodes.get(path.slice(0, Math.max(0, path.lastIndexOf('/'))))
    if (parent?.children) parent.children.push(node)
    else roots.push(node)
  }
  return roots
}

interface Props {
  projectId: string | null
  revision: number
  onSelectFile: (path: string) => void
}

export default function FileTree({ projectId, revision, onSelectFile }: Props) {
  const [tree, setTree] = useState<DataNode[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const { token: themeToken } = theme.useToken()

  // 写盘和任务结束都会更新版本号，即使工程标识不变也要刷新列表。
  useEffect(() => {
    if (!projectId) return
    const request = new AbortController()
    setLoading(true)
    setError('')
    api
      .get(`/agent/projects/${projectId}/files`, { signal: request.signal })
      .then((res: any) => {
        const entries: FileEntry[] = res?.entries || res || []
        if (!request.signal.aborted) setTree(toTreeNodes(entries))
      })
      .catch(() => {
        if (!request.signal.aborted) setError('读取项目文件失败')
      })
      .finally(() => {
        if (!request.signal.aborted) setLoading(false)
      })
    return () => request.abort()
  }, [projectId, revision])

  if (!projectId) {
    return (
      <div style={{ padding: 16, textAlign: 'center' }}>
        <Empty description="尚未关联项目" />
      </div>
    )
  }

  if (error) return <Empty description={error} />

  if (loading) {
    return (
      <div style={{ padding: 16, textAlign: 'center' }}>
        <Spin />
      </div>
    )
  }

  return (
    <div style={{ height: '100%', overflow: 'auto', background: themeToken.colorBgContainer }}>
      <div style={{ padding: '8px 12px', borderBottom: `1px solid ${themeToken.colorBorderSecondary}` }}>
        <Text strong>文件树</Text>
      </div>
      <Tree
        showIcon
        treeData={tree}
        defaultExpandAll
        onSelect={(keys) => {
          if (keys.length > 0) onSelectFile(String(keys[0]))
        }}
      />
    </div>
  )
}
