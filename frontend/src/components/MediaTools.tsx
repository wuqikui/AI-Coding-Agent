/** 视听素材先转换成草稿，用户确认后才进入工程生成流程。 */
import { useEffect, useRef, useState } from 'react'
import { Button, Space, message } from 'antd'
import { extractFile } from '../api/media'
import type { ConnectionMode } from '../api/client'

type Props = { mode: ConnectionMode; disabled: boolean; append: (text: string) => void }

export function MediaTools({ mode, disabled, append }: Props) {
  const picker = useRef<HTMLInputElement>(null)
  const recorder = useRef<MediaRecorder>()
  const [busy, setBusy] = useState(false)
  const [recording, setRecording] = useState(false)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      // 离开页面即释放麦克风，取消尚未提交的录音。
      if (recorder.current) {
        recorder.current.onstop = null
        recorder.current.stream.getTracks().forEach(track => track.stop())
      }
    }
  }, [])

  async function importFile(file: File) {
    const documentOnly = /\.(pdf|docx)$/i.test(file.name) && !/^(video|image)\//.test(file.type)
    if (!documentOnly && mode === 'mock') return message.warning('演示模式仅支持文档提取')
    if (!documentOnly && !window.confirm('将图片、视频的六帧画面或音频发送至当前' +
        (mode === 'cloud' ? '云端' : '内网') + '模型服务进行提取，继续吗？')) return
    setBusy(true)
    try {
      const text = await extractFile(file, mode)
      if (alive.current) append('【附件参考，内容需核对】\n' + text)
    } catch (error) {
      message.error(error instanceof Error ? error.message : '附件处理失败')
    } finally { setBusy(false) }
  }

  async function record() {
    if (recording) {
      if (recorder.current?.state === 'recording') recorder.current.stop()
      return
    }
    setBusy(true)
    let stream: MediaStream | undefined
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (!alive.current) { stream.getTracks().forEach(t => t.stop()); return }
      const mic = new MediaRecorder(stream)
      recorder.current = mic
      const chunks: Blob[] = []
      mic.ondataavailable = e => chunks.push(e.data)
      // 限制单次录音时长，停止后先释放麦克风再询问是否转写。
      const timer = setTimeout(() => { if (mic.state === 'recording') mic.stop() }, 120000)
      mic.onstop = () => {
        clearTimeout(timer)
        mic.stream.getTracks().forEach(track => track.stop())
        setRecording(false)
        const ext = mic.mimeType.split(';')[0].split('/')[1]
        void importFile(new File(chunks, 'voice.' + ext, { type: mic.mimeType }))
      }
      mic.start()
      setRecording(true)
    } catch {
      stream?.getTracks().forEach(track => track.stop())
      message.error('请在 HTTPS 或本机页面使用支持录音的浏览器并允许麦克风访问')
    } finally { setBusy(false) }
  }

  return <Space wrap style={{ marginBottom: 8 }}>
    <input hidden ref={picker} type="file" accept="image/*,video/*,.pdf,.docx,.mp3,.wav,.m4a,.ogg,audio/webm"
      onChange={e => {
        const file = e.target.files?.[0]
        e.target.value = ''
        if (file) void importFile(file)
      }} />
    <Button disabled={disabled || recording} loading={busy} onClick={() => picker.current?.click()}>导入附件</Button>
    <Button danger={recording} disabled={!recording && (busy || disabled || mode === 'mock')}
      onClick={record}>{recording ? '结束录音' : '语音转文字'}</Button>
  </Space>
}

// 浏览器的合成队列是页面共享资源，切换回复后旧组件不能取消新组件的朗读。
let releaseReader: (() => void) | undefined

/** 仅用本机语音，避免在内网部署中把回复交给浏览器的在线语音服务。 */
export function ReadAloud({ text }: { text: string }) {
  const [playing, setPlaying] = useState(false)
  const synth = window.speechSynthesis
  useEffect(() => {
    if (!playing) return
    const voices = synth.getVoices().filter(v => v.localService)
    const voice = voices.find(v => v.lang.startsWith('zh')) ?? voices[0]
    if (!voice) { message.warning('请安装本机语音包后重试'); setPlaying(false); return }
    releaseReader?.()
    synth.cancel()
    const parts = text.match(/[\s\S]{1,150}/gu) ?? []
    // 长回复逐段排队，停止或卸载后不再追加下一段。
    let active = true
    const release = () => { active = false; setPlaying(false) }
    releaseReader = release
    function next() {
      if (!active) return
      const part = parts.shift()
      if (!part) { setPlaying(false); return }
      const speech = new SpeechSynthesisUtterance(part)
      speech.voice = voice
      speech.lang = voice.lang
      speech.onend = next
      speech.onerror = () => { if (active) setPlaying(false) }
      synth.speak(speech)
    }
    next()
    return () => {
      active = false
      if (releaseReader === release) {
        releaseReader = undefined
        synth.cancel()
      }
    }
  }, [playing, synth, text])
  return <Button size="small" disabled={!synth} onClick={() => setPlaying(!playing)}>
    {playing ? '停止朗读' : '朗读'}
  </Button>
}
