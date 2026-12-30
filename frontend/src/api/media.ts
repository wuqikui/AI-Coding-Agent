/** 浏览器负责解码和缩放。视频原件与音轨不离开浏览器。 */
import api, { type ConnectionMode } from './client'

function snapshot(source: CanvasImageSource, width: number, height: number) {
  // 统一尺寸和编码，控制多帧请求体积，同时保留截图中小字号代码。
  const scale = Math.min(1, 1600 / Math.max(width, height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(width * scale))
  canvas.height = Math.max(1, Math.round(height * scale))
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height)
  return canvas.toDataURL('image/jpeg', 0.85).split(',')[1]
}

// 先注册事件再加载或跳转，避免短视频同步完成时错过通知。
function ready(video: HTMLVideoElement, event: 'loadeddata' | 'seeked') {
  return new Promise<void>((resolve, reject) => {
    const timer = setTimeout(fail, 15000)
    function cleanup() {
      clearTimeout(timer)
      video.removeEventListener(event, done)
      video.removeEventListener('error', fail)
    }
    function done() { cleanup(); resolve() }
    function fail() { cleanup(); reject(new Error('视频无法解码或定位，请换用浏览器支持的视频')) }
    video.addEventListener(event, done)
    video.addEventListener('error', fail)
  })
}

export async function framesOf(file: File) {
  if (!file.type.startsWith('video/')) {
    const image = await createImageBitmap(file)
    try { return [snapshot(image, image.width, image.height)] }
    finally { image.close() }
  }
  const video = document.createElement('video')
  const url = URL.createObjectURL(file)
  try {
    video.muted = true
    const loaded = ready(video, 'loadeddata')
    video.src = url
    await loaded
    if (!Number.isFinite(video.duration) || video.duration <= 0) throw new Error('无法读取视频时长')
    const frames = []
    // 取六个等长时间区间的中点，按时间顺序一次送入视觉模型。
    for (let i = 0; i < 6; i++) {
      const sought = ready(video, 'seeked')
      video.currentTime = video.duration * (i + 0.5) / 6
      await sought
      frames.push(snapshot(video, video.videoWidth, video.videoHeight))
    }
    return frames
  } finally {
    URL.revokeObjectURL(url)
  }
}

export async function extractFile(file: File, mode: ConnectionMode) {
  const visual = /^(image|video)\//.test(file.type)
  const kind = visual ? 'vision' : file.name.split('.').pop()?.toLowerCase()
  const body = visual ? new Blob([JSON.stringify(await framesOf(file))]) : file
  if (body.size > 12 * 1024 ** 2) throw new Error('处理后的附件超过 12 MiB，请缩小或分段导入')
  const result = await api.post<unknown, { text: string }>('/media/extract', body, {
    params: { mode, kind }, headers: { 'Content-Type': 'application/octet-stream' }, timeout: 310000,
  })
  return result.text
}
