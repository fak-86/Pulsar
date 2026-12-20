import { useEffect, useState } from 'react'
import { LoaderCircle, RefreshCw } from 'lucide-react'

type Health = 'online' | 'unreachable' | 'unknown'

async function probe(): Promise<Health> {
  // Windows may take over two seconds to report a refused loopback connection.
  const signal = AbortSignal.timeout(3500)
  try {
    const response = await fetch('/api/v1/health', { cache: 'no-store', signal })
    if (!response.ok) return 'unknown'
    const data = await response.json()
    return data?.service === 'Pulsar' ? 'online' : 'unknown'
  } catch (error) {
    // A slow response or invalid JSON cannot confirm that the service has exited.
    return !signal.aborted && error instanceof TypeError ? 'unreachable' : 'unknown'
  }
}

export function ShutdownScreen() {
  const [phase, setPhase] = useState<'waiting' | 'offline' | 'uncertain'>('waiting')
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let disposed = false
    let failures = 0
    const deadline = Date.now() + 7000
    async function check() {
      const result = await probe()
      if (disposed) return
      failures = result === 'unreachable' ? failures + 1 : 0
      if (failures >= 2) setPhase('offline')
      else if (Date.now() >= deadline) setPhase('uncertain')
      else timer = window.setTimeout(check, 400)
    }
    let timer = window.setTimeout(check, 150)
    return () => {
      disposed = true
      window.clearTimeout(timer)
    }
  }, [])
  const title = {
    waiting: '正在關閉 Pulsar…',
    offline: 'Pulsar 已離線',
    uncertain: '尚未確認 Pulsar 已關閉',
  }[phase]
  useEffect(() => {
    document.title = title
  }, [title])
  async function reconnect() {
    setChecking(true)
    setError('')
    if ((await probe()) === 'online') {
      location.reload()
      return
    }
    setChecking(false)
    setError('目前無法連線，請確認 Pulsar 已啟動後再試。')
  }
  return (
    <main className="shutdownPage">
      <div className="stack">
        <img src="/pulsar.svg" width={54} height={54} alt="" />
        <h1 role="status">{title}</h1>
        {phase === 'waiting' ? (
          <LoaderCircle className="spin" aria-hidden="true" />
        ) : (
          <>
            <p>
              {phase === 'offline'
                ? '現在可以關閉這個分頁。若要重新啟動，請雙擊桌面上的 Pulsar 捷徑。'
                : '後端可能仍在執行。請重新連線查看狀態，或到主機上確認。'}
            </p>
            <button type="button" onClick={reconnect} disabled={checking}>
              <RefreshCw className={checking ? 'spin' : ''} />
              {checking ? '正在檢查…' : '重新連線'}
            </button>
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
          </>
        )}
      </div>
    </main>
  )
}
