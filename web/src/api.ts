import { useEffect, useState } from 'react'

export function errorMessage(e: unknown) {
  return e instanceof Error ? e.message : '無法完成這個操作，請再試一次。'
}

export async function api<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  signal?: AbortSignal,
  expectedStatus?: number,
): Promise<T> {
  let response: Response
  try {
    response = await fetch('/api/v1' + path, {
      method,
      signal,
      cache: 'no-store',
      // Preserve the local Origin on writes even with the page's no-referrer policy.
      referrerPolicy: 'same-origin',
      headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new Error('無法連線至 Pulsar，請確認本機服務已啟動。')
  }
  if (response.ok && expectedStatus && response.status !== expectedStatus) {
    throw new Error(`本機服務回應異常（${response.status}）`)
  }
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => {
    throw new Error(`本機服務回應異常（${response.status}）`)
  })
  if (!response.ok) {
    const why = data?.detail
    throw new Error(
      typeof why === 'string'
        ? why
        : Array.isArray(why)
          ? why.map((x) => [x.loc?.slice(1).join('.'), x.msg].filter(Boolean).join(' ')).join('、')
          : `操作失敗（${response.status}）`,
    )
  }
  return data as T
}

// Changing a filter clears stale matches, refreshing the same list keeps its scroll position.
export function useData<T>(path: string | null, revision = 0) {
  const [attempt, retry] = useState(0)
  const [result, set] = useState<{ path: string; data?: T; error?: string }>()
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    api<T>(path, 'GET', undefined, controller.signal)
      .then((data) => !controller.signal.aborted && set({ path, data }))
      .catch((e) => !controller.signal.aborted && set({ path, error: errorMessage(e) }))
    return () => controller.abort()
  }, [path, revision, attempt])
  const current = path === result?.path ? result : undefined
  return {
    data: current?.data,
    error: current?.error,
    retry: () => {
      set(undefined)
      retry((v) => v + 1)
    },
  }
}

export function day(iso?: string | null) {
  if (!iso) return ''
  return new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Taipei',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date(iso))
}
export function clock(iso: string) {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Taipei',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(iso))
}
export function stamp(iso?: string | null) {
  return iso ? day(iso).replaceAll('-', '/') + ' ' + clock(iso) : '尚無紀錄'
}
export function shortDay(iso: string) {
  return day(iso).slice(5).replace('-', '/')
}
export function download(filename: string, text: string, type = 'text/markdown') {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type: type + ';charset=utf-8' }))
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 10000)
}
