import { create } from 'zustand'
import api from '../api/client'
import { useChatStore } from './chat'

interface User {
  id: number
  username: string
  role: 'admin' | 'dev' | 'readonly'
}

interface AuthState {
  user: User | null
  token: string | null
  login: (username: string, password: string) => Promise<void>
  logout: () => void
  fetchMe: () => Promise<void>
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  token: localStorage.getItem('token'),
  login: async (username, password) => {
    const res: any = await api.post('/auth/login', { username, password })
    localStorage.setItem('token', res.access_token)
    set({ token: res.access_token, user: { id: res.user_id, username: res.username, role: res.role } })
  },
  // 在移除凭证前终止会话并清空工程引用，防止下一位用户看到之前的聊天内容。
  logout: () => {
    useChatStore.getState().clear()
    localStorage.removeItem('token')
    set({ user: null, token: null })
  },
  // 页面刷新后只保留令牌，从服务端重新获取当前角色。请求失败时回到未登录状态。
  fetchMe: async () => {
    try {
      const res: any = await api.get('/auth/me')
      set({ user: res })
    } catch {
      localStorage.removeItem('token')
      set({ token: null, user: null })
    }
  },
}))
