// @vitest-environment jsdom
import { afterEach, beforeEach, describe, test, expect, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { App } from '../src/app'
import { day, stamp } from '../src/api'
import { terms } from '../src/manage'
import type { DigestAnswer, Feedback, Item, Startup, Watch } from '../src/domain'

const feedback: Feedback = { saved: false, later: false, read: false, rating: '', note: '' }
const sample: Item = {
  id: 15,
  event_id: 123,
  kind: 'paper',
  source: 'arXiv',
  title: 'Player tracking in volleyball',
  url: 'https://arxiv.org/abs/example',
  published: '2026-08-10T16:10:00Z',
  excerpt: 'Using visual cues.',
  version: 'v1',
  event_type: 'published',
  links: ['javascript:alert(1)'],
  tags: ['cs.CV'],
  meta: {},
  topics: ['電腦視覺'],
  reason: '命中 volleyball',
  score: 10,
  summary: 'Using visual cues.',
  basis: '僅根據摘要整理',
  details: {},
  feedback,
}

const watchSample: Watch = {
  id: 1,
  term: 'gaussian splatting',
  created: '2026-08-10T16:10:00Z',
  status: 'pending',
  runs: 0,
  last_run: null,
  found: 0,
  error: '',
}

function backend(
  options: {
    populated?: boolean
    fail?: string
    newEvent?: boolean
    item?: Partial<Item>
    brief?: () => Response | Promise<Response>
    startup?: Partial<Startup>
    failStartupWrite?: boolean
    shutdownStatus?: number
    health?: () => Response
    watches?: Watch[]
    answers?: DigestAnswer[]
  } = {},
) {
  let flags = { ...feedback }
  let startup: Startup = {
    can_shutdown: true,
    supported: true,
    installed: false,
    enabled: false,
    resident: true,
    detail: '',
    ...options.startup,
  }
  let settings = {
    daily_time: '09:00',
    weekly_time: '20:00',
    weekday: 6,
    min_score: 8,
    topic_limit: 3,
    news_limit: 5,
    repo_min_stars: 20,
    fork_min_stars: 1000,
    weight_relevance: 1,
    weight_priority: 1,
    weight_code: 1,
    weight_evidence: 1,
    learn: true,
    ai_mode: 'disabled',
    ai_sources: [] as unknown[],
    ai_order: [] as string[],
    monthly_budget_usd: 0,
    fulltext: true,
    discord_enabled: false,
    discord_channel: '',
    discord_inbox: true,
    notify_errors: false,
    cleanup_enabled: true,
    cleanup_days: 14,
    cleanup_keep: 100,
  }
  let watches: Watch[] = options.watches ?? []
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url, 'http://localhost').pathname.slice('/api/v1'.length)
    const results = options.populated ? [{ ...sample, ...options.item, feedback: flags }] : []
    if (path === options.fail) return Response.json({ detail: '測試服務暫停' }, { status: 503 })
    switch (path) {
      case '/status':
        return Response.json({
          items: results.length,
          saved: Number(flags.saved),
          unread: 0,
          next_digest: '2026-08-16T12:00:00Z',
          busy: false,
        })
      case '/topics':
      case '/digests':
      case '/sources':
      case '/projects':
      case '/deliveries':
        return Response.json([])
      case '/settings':
        if (init?.method === 'PUT') settings = { ...settings, ...JSON.parse(String(init.body)) }
        return Response.json(settings)
      case '/shutdown':
        if (options.shutdownStatus === 409) {
          return Response.json({ detail: '已有工作正在執行，請稍後再試' }, { status: 409 })
        }
        return Response.json(
          { message: '已收到關閉要求' },
          { status: options.shutdownStatus ?? 202 },
        )
      case '/health':
        if (!options.health) throw new TypeError('Failed to fetch')
        return options.health()
      case '/startup':
        if (options.failStartupWrite && init?.method !== 'GET') {
          return Response.json({ detail: '無法修改登入設定' }, { status: 409 })
        }
        if (init?.method === 'PUT') {
          const patch = JSON.parse(String(init.body))
          startup = { ...startup, ...patch }
          if (patch.enabled) startup.installed = true
        } else if (init?.method === 'DELETE') {
          startup = { ...startup, installed: false, enabled: false }
        }
        return Response.json(startup)
      case '/secrets':
        return Response.json({ OPENAI_API_KEY: true, GITHUB_TOKEN: true })
      case '/inbox':
        return Response.json({ checked: null, error: '請開啟 Message Content Intent' })
      case '/cleanup':
        return Response.json({ removable: 12, last: null, removed: 12 })
      case '/models':
        return Response.json(['gpt-example', 'gpt-other'])
      case '/usage':
        return Response.json({
          month: '2026-08',
          calls: 0,
          input_tokens: 0,
          output_tokens: 0,
          cost_usd: 0,
          estimated_calls: 0,
        })
      case '/test/ai':
        return Response.json({ message: '摘要測試成功' })
      case '/watches':
        if (init?.method === 'POST') {
          const { term } = JSON.parse(String(init.body))
          watches = [...watches, { ...watchSample, id: watches.length + 1, term }]
          return Response.json(watches.at(-1), { status: 201 })
        }
        return Response.json(watches)
      case '/watches/1/dismiss':
        watches = watches.map((w) => (w.id === 1 ? { ...w, dismissed: true } : w))
        return new Response(null, { status: 204 })
      case '/watches/1':
        watches = watches.filter((w) => w.id !== 1)
        return new Response(null, { status: 204 })
      case '/digests/latest':
        return Response.json(null)
      case '/items':
        return Response.json({ items: results, total: results.length })
      case '/items/15':
        return Response.json({
          ...sample,
          event_id: options.newEvent ? 124 : 123,
          display_title: '排球球員追蹤',
          summary: '利用視覺線索追蹤球員。',
          writable: !!options.brief,
          events: [],
        })
      case '/items/15/brief':
        return options.brief!()
      case '/items/15/feedback':
        flags = { ...flags, ...JSON.parse(String(init?.body)) }
        return Response.json(flags)
      case '/sync':
        return Response.json({ success: 2, failures: [], count: 0 })
      case '/reports':
        return Response.json({
          id: 0,
          start: '2026-08-08T12:00:00Z',
          end: '2026-08-15T12:00:00Z',
          items: results,
          status: 'partial',
          count: results.length,
          failures: ['測試來源'],
          markdown: 'test',
          answers: options.answers ?? [],
        })
      default:
        throw Error('Unexpected request ' + path)
    }
  })
  vi.stubGlobal('fetch', fetcher)
  return fetcher
}
beforeEach(() => {
  vi.stubGlobal('scrollTo', vi.fn())
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close = function () {
    this.open = false
  }
})
afterEach(() => {
  cleanup()
  history.replaceState({}, '', '/')
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
describe('台灣時間與關鍵詞', () => {
  test('不受使用者瀏覽器時區影響', () => {
    expect(day('2026-09-30T16:01:00Z')).toBe('2026-10-01')
    expect(stamp('2026-09-30T16:01:00Z')).toBe('2026/10/01 00:01')
    expect(stamp(null)).toBe('尚無紀錄')
  })
  test('接受中英文分隔符號，保留片語和輸入順序', () => {
    expect(terms('AI Agent、volleyball ,\n電腦視覺，AI Agent')).toEqual([
      'AI Agent',
      'volleyball',
      '電腦視覺',
    ])
  })
})
describe('關閉常駐後端', () => {
  async function openSettings(options?: Parameters<typeof backend>[0]) {
    const confirm = vi.fn(() => true)
    vi.stubGlobal('confirm', confirm)
    const requests = backend(options)
    history.replaceState({}, '', '/#settings/rules')
    render(<App />)
    const close = await screen.findByRole('button', { name: '關閉 Pulsar' })
    return { close, requests, confirm }
  }
  test('只允許可受控的本機服務從網頁關閉', async () => {
    const { close, confirm, requests } = await openSettings({ startup: { can_shutdown: false } })
    expect(close.hasAttribute('disabled')).toBe(true)
    expect(screen.getByText(/不支援從網頁關閉/)).toBeTruthy()
    fireEvent.click(close)
    expect(confirm).not.toHaveBeenCalled()
    expect(requests.mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true)
  })
  test('取消或有未儲存設定時保留畫面且不送出要求', async () => {
    const { close, confirm, requests } = await openSettings()
    confirm.mockReturnValueOnce(false)
    await userEvent.click(close)
    expect(confirm).toHaveBeenCalledTimes(1)
    const daily = screen.getByLabelText('每日同步') as HTMLInputElement
    fireEvent.change(daily, { target: { value: '07:45' } })
    await userEvent.click(close)
    expect((await screen.findByRole('alert')).textContent).toContain('設定尚未儲存')
    expect(daily.value).toBe('07:45')
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(requests.mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true)
  })
  test.each([
    [409, '已有工作正在執行'],
    [200, '本機服務回應異常'],
  ] as const)('伺服器回傳 %i 時保留操作介面且不誤報已關閉', async (status, message) => {
    const { close, requests } = await openSettings({ shutdownStatus: status })
    await userEvent.click(close)
    expect((await screen.findByRole('alert')).textContent).toContain(message)
    expect(screen.getByRole('button', { name: '關閉 Pulsar' }).hasAttribute('disabled')).toBe(false)
    expect(requests.mock.calls.some(([url]) => url.endsWith('/health'))).toBe(false)
  })
  test('確認後停止背景輪詢，連續兩次連線失敗才顯示離線，保留登入設定', async () => {
    const { close, requests } = await openSettings({ startup: { enabled: true, installed: true } })
    vi.useFakeTimers()
    await act(async () => fireEvent.click(close))
    expect(screen.getByText('正在關閉 Pulsar…')).toBeTruthy()
    expect(screen.queryByRole('navigation')).toBeNull()
    const commands = requests.mock.calls.filter(([, init]) => init?.method === 'POST')
    expect(commands).toHaveLength(1)
    expect(commands[0][0]).toBe('/api/v1/shutdown')
    expect(JSON.parse(String(commands[0][1]?.body))).toEqual({ confirm: true })
    expect(
      requests.mock.calls.some(([, init]) => ['PUT', 'DELETE'].includes(String(init?.method))),
    ).toBe(false)
    await act(async () => vi.advanceTimersByTimeAsync(250))
    expect(screen.getByText('正在關閉 Pulsar…')).toBeTruthy()
    await act(async () => vi.advanceTimersByTimeAsync(500))
    expect(screen.getByText('Pulsar 已離線')).toBeTruthy()
    expect(screen.getByText(/雙擊桌面/)).toBeTruthy()
    const previous = requests.mock.calls.length
    await act(async () => vi.advanceTimersByTimeAsync(50000))
    expect(requests).toHaveBeenCalledTimes(previous)
    await act(async () => fireEvent.click(screen.getByRole('button', { name: '重新連線' })))
    expect(screen.getByRole('alert').textContent).toContain('請確認 Pulsar 已啟動')
  })
  test('服務仍可回應時停止查詢並顯示尚未確認', async () => {
    const { close, requests } = await openSettings({
      health: () => Response.json({ service: 'Pulsar', instance: 'test' }),
    })
    vi.useFakeTimers()
    await act(async () => fireEvent.click(close))
    await act(async () => vi.advanceTimersByTimeAsync(10000))
    expect(screen.getByText('尚未確認 Pulsar 已關閉')).toBeTruthy()
    const previous = requests.mock.calls.length
    await act(async () => vi.advanceTimersByTimeAsync(50000))
    expect(requests).toHaveBeenCalledTimes(previous)
  })
})

describe('主要操作流程', () => {
  test('首頁、側欄和週報使用同一品牌', async () => {
    backend()
    render(<App />)
    await screen.findByRole('button', { name: '開始同步' })
    expect(document.title).toBe('情報總覽 · Pulsar')
    const home = screen.getByRole('link', { name: 'Pulsar 個人情報' })
    expect(home.querySelector('img')?.getAttribute('src')).toBe('/pulsar.svg')
    expect(home.textContent).toContain('Pulsar')
    expect(screen.getByText(/PULSAR WEEKLY/)).toBeTruthy()
  })

  test('登入自啟可安裝、停用、重新啟用和移除，保留未儲存的排程時間', async () => {
    vi.stubGlobal(
      'confirm',
      vi.fn(() => true),
    )
    const fn = backend()
    history.replaceState({}, '', '/#settings/rules')
    render(<App />)
    const user = userEvent.setup()
    const login = (await screen.findByRole('switch', {
      name: 'Windows 登入時自動啟動',
    })) as HTMLInputElement
    expect(login.checked).toBe(false)
    const daily = (await screen.findByLabelText('每日同步')) as HTMLInputElement
    fireEvent.change(daily, { target: { value: '08:20' } })
    expect(screen.getByRole('button', { name: '儲存' }).hasAttribute('disabled')).toBe(false)
    await user.click(login)
    await screen.findByText('已啟用 Windows 登入時自動啟動')
    expect(login.checked).toBe(true)
    await user.click(login)
    await screen.findByText('已停用')
    expect(login.checked).toBe(false)
    expect(screen.getByRole('button', { name: '移除自動啟動' })).toBeTruthy()
    await user.click(login)
    await screen.findByText('已啟用')
    await user.click(screen.getByRole('button', { name: '移除自動啟動' }))
    await screen.findByText('尚未安裝')
    expect(screen.queryByRole('button', { name: '移除自動啟動' })).toBeNull()
    expect((screen.getByLabelText('每日同步') as HTMLInputElement).value).toBe('08:20')
    expect(screen.getByText('執行中')).toBeTruthy()
    expect(
      fn.mock.calls
        .filter(([, init]) => init?.method !== 'GET')
        .map(([url, init]) => [url, init?.method, init?.body && JSON.parse(String(init.body))]),
    ).toEqual([
      ['/api/v1/startup', 'PUT', { enabled: true }],
      ['/api/v1/startup', 'PUT', { enabled: false }],
      ['/api/v1/startup', 'PUT', { enabled: true }],
      ['/api/v1/startup', 'DELETE', undefined],
    ])
  })
  test('取消調整啟動和排程時不送出請求', async () => {
    const confirm = vi.fn(() => false)
    vi.stubGlobal('confirm', confirm)
    const fn = backend({ startup: { installed: true, enabled: true } })
    history.replaceState({}, '', '/#settings')
    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('switch', { name: '本次執行的內建排程' }))
    await user.click(screen.getByRole('switch', { name: 'Windows 登入時自動啟動' }))
    await user.click(screen.getByRole('button', { name: '移除自動啟動' }))
    expect(confirm).toHaveBeenCalledTimes(3)
    expect(fn.mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true)
    expect(screen.getByText('已啟用')).toBeTruthy()
    expect(screen.getByText('執行中')).toBeTruthy()
  })
  test('非 Windows 仍可切換本次內建排程，且停用登入管理', async () => {
    vi.stubGlobal(
      'confirm',
      vi.fn(() => true),
    )
    const fn = backend({ startup: { supported: false, detail: '僅適用於 Windows' } })
    history.replaceState({}, '', '/#settings')
    render(<App />)
    const user = userEvent.setup()
    await screen.findByText('僅適用於 Windows')
    expect(
      screen.getByRole('switch', { name: 'Windows 登入時自動啟動' }).hasAttribute('disabled'),
    ).toBe(true)
    expect(screen.queryByRole('button', { name: '移除自動啟動' })).toBeNull()
    const resident = screen.getByRole('switch', { name: '本次執行的內建排程' })
    await user.click(resident)
    await screen.findByText('已暫停')
    await user.click(resident)
    await screen.findByText('執行中')
    expect(
      fn.mock.calls
        .filter(([url, init]) => url.endsWith('/startup') && init?.method === 'PUT')
        .map(([, init]) => JSON.parse(String(init?.body))),
    ).toEqual([{ resident: false }, { resident: true }])
  })
  test('登入設定更新失敗時顯示錯誤，重新查詢實際狀態', async () => {
    vi.stubGlobal(
      'confirm',
      vi.fn(() => true),
    )
    const fn = backend({ failStartupWrite: true })
    history.replaceState({}, '', '/#settings')
    render(<App />)
    await userEvent.click(await screen.findByRole('switch', { name: 'Windows 登入時自動啟動' }))
    await screen.findByText('無法修改登入設定')
    await screen.findByText('尚未安裝')
    expect(
      fn.mock.calls.filter(([url, init]) => url.endsWith('/startup') && init?.method === 'GET'),
    ).toHaveLength(2)
  })
  test('無法讀取啟動狀態時可重試，不影響一般排程設定', async () => {
    const fn = backend({ fail: '/startup' })
    history.replaceState({}, '', '/#settings')
    render(<App />)
    await screen.findByText('測試服務暫停')
    await userEvent.click(screen.getByRole('button', { name: '重試' }))
    await screen.findByText('測試服務暫停')
    expect(screen.getByLabelText('每日同步')).toBeTruthy()
    expect(fn.mock.calls.filter(([url]) => url.endsWith('/startup'))).toHaveLength(2)
    expect(fn.mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true)
  })
  test('X 每個帳號個別追蹤，預設停用且顯示費用說明', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#sources')
    render(<App />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '新增來源' }))
    await user.type(screen.getByLabelText('名稱'), 'X test')
    await user.selectOptions(screen.getByRole('combobox'), 'x')
    expect(screen.getByText(/使用 X 官方 API/)).toBeTruthy()
    const toggle = screen.getByRole('switch', { name: '啟用來源' }) as HTMLInputElement
    expect(toggle.checked).toBe(false)
    await user.type(screen.getByLabelText('網址'), 'https://x.com/example')
    await user.click(screen.getByRole('button', { name: '儲存' }))
    await screen.findByText('儲存情報來源完成')
    const req = fn.mock.calls.find(
      ([url, init]) => url.endsWith('/sources') && init?.method === 'POST',
    )
    expect(JSON.parse(String(req?.[1]?.body))).toEqual({
      name: 'X test',
      enabled: false,
      kind: 'x',
      url: 'https://x.com/example',
      interval_hours: 24,
      query: '',
    })
  })
  test('展開時取得相同事件的繁中內容，收合原文', async () => {
    backend({ populated: true })
    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: sample.title }))
    await screen.findByRole('heading', { name: '排球球員追蹤' })
    expect(screen.getByText('利用視覺線索追蹤球員。')).toBeTruthy()
    expect(screen.getByText(sample.excerpt).closest('details')?.open).toBe(false)
  })
  test('查詢舊版時不顯示另一事件的翻譯', async () => {
    backend({ populated: true, newEvent: true })
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: sample.title }))
    await screen.findByText(/尚未取得繁體中文摘要/)
    expect(screen.queryByText('排球球員追蹤')).toBeNull()
  })
  test('列表先放原文摘錄，再換成翻譯，不顯示空泛的固定句', async () => {
    const summary = '論文涉及追蹤技術。實驗條件與成果仍須參閱原文。'
    const basis = '依來源欄位整理，未生成中文摘要'
    const fn = backend({ populated: true, item: { summary, basis } })
    render(<App />)
    await screen.findByText('利用視覺線索追蹤球員。')
    expect(screen.queryByText(summary)).toBeNull()
    expect(fn.mock.calls.some(([url]) => url.endsWith('/brief'))).toBe(false)
  })
  test('點開時才由 AI 寫完整解讀，失敗時保留摘錄', async () => {
    let answer!: (response: Response) => void
    const brief = vi.fn(() => new Promise<Response>((resolve) => (answer = resolve)))
    backend({ populated: true, brief })
    render(<App />)
    const user = userEvent.setup()
    const title = await screen.findByRole('button', { name: sample.title })
    expect(brief).not.toHaveBeenCalled()
    await user.click(title)
    await screen.findByText(/AI 正在讀原文/)
    answer(
      Response.json({
        ...sample,
        event_id: 123,
        summary: '研究團隊讓電腦跟得上排球員。',
        details: { 這次有什麼不同: '擋住時也認得出是誰。' },
      }),
    )
    await screen.findByText('擋住時也認得出是誰。')
    expect(screen.getByRole('heading', { name: '這次有什麼不同' })).toBeTruthy()
    expect(screen.queryByText(/AI 正在讀原文/)).toBeNull()
    expect(brief).toHaveBeenCalledTimes(1)
    cleanup()
    backend({
      populated: true,
      brief: () => Response.json({ detail: '測試額度不足' }, { status: 503 }),
    })
    render(<App />)
    await user.click(await screen.findByRole('button', { name: sample.title }))
    await screen.findByText('測試額度不足')
    expect(screen.getByText('利用視覺線索追蹤球員。')).toBeTruthy()
  })
  test('週報不呼叫即時翻譯，不改動快照', async () => {
    const fn = backend({ populated: true })
    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: '預覽週報' }))
    await screen.findByText(/部分缺漏/)
    await user.click((await screen.findAllByRole('button', { name: new RegExp(sample.title) }))[0])
    await screen.findByRole('dialog')
    expect(fn.mock.calls.some(([url]) => url.endsWith('/items/15'))).toBe(false)
  })
  test('推薦理由用一句話說明，不顯示分數', async () => {
    const why = '讓 AI 在沒看過的地圖認路。'
    backend({ populated: true, newEvent: true, item: { why, reason: why } })
    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: sample.title }))
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByText('為什麼推薦')).toBeTruthy()
    expect(dialog.getByText(why)).toBeTruthy()
    expect(dialog.queryByText(/10 分/)).toBeNull()
  })
  test('首次開啟無虛構資料，不會主動同步，確認後只同步一次', async () => {
    const fn = backend()
    render(<App />)
    const button = await screen.findByRole('button', { name: '開始同步' })
    expect(fn.mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true)
    await userEvent.click(button)
    await screen.findByText(/成功同步 2 個來源/)
    expect(fn.mock.calls.filter(([url]) => url.endsWith('/sync'))).toHaveLength(1)
  })
  test('展開即標記已讀，收藏和筆記採部分更新，阻擋危險連結', async () => {
    const fn = backend({ populated: true })
    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: sample.title }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog.querySelectorAll('a')).toHaveLength(1)
    await user.click(dialog.querySelector('button[aria-label="標記為收藏"]')!)
    await user.type(screen.getByLabelText('私人筆記'), '檢查遮擋')
    await user.click(screen.getByRole('button', { name: '儲存筆記' }))
    await screen.findByText('已儲存筆記')
    expect(
      fn.mock.calls
        .filter(([url]) => url.endsWith('/feedback'))
        .map(([, req]) => JSON.parse(String(req?.body))),
    ).toEqual([{ read: true }, { saved: true }, { note: '檢查遮擋' }])
  })
  test('待讀清單與收藏分開，不感興趣只需按一下', async () => {
    const fetcher = backend({ populated: true })
    render(<App />)
    const user = userEvent.setup()
    const patches = () =>
      fetcher.mock.calls
        .filter(([, init]) => init?.method === 'PUT')
        .map(([, init]) => JSON.parse(String(init!.body)))
    await user.click(await screen.findByRole('button', { name: '加入待讀清單' }))
    await user.click(await screen.findByText(sample.title))
    await user.click(await screen.findByRole('button', { name: '不感興趣' }))
    await waitFor(() => expect(patches()).toContainEqual({ rating: 'irrelevant' }))
    expect(patches()).toContainEqual({ later: true })
    expect(patches().some((patch) => 'saved' in patch)).toBe(false)
  })
  test('搜尋與篩選會保留查詢條件', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#explore?topic=' + encodeURIComponent('電腦視覺'))
    render(<App />)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('搜尋情報'), 'ball tracking{Enter}')
    await waitFor(() => expect(location.hash).toContain('q=ball+tracking'))
    await user.click(screen.getByRole('button', { name: '研究論文' }))
    await waitFor(() =>
      expect(
        fn.mock.calls.some(([url]) => {
          const p = new URL(url, 'http://localhost').searchParams
          return (
            p.get('kind') === 'paper' &&
            p.get('topic') === '電腦視覺' &&
            p.get('q') === 'ball tracking'
          )
        }),
      ).toBe(true),
    )
  })
  test('查無結果時按一下才列入補搜，可再取消', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#explore?q=' + encodeURIComponent('gaussian splatting'))
    render(<App />)
    const user = userEvent.setup()
    await screen.findByText('查無符合的情報')
    expect(fn.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
    await user.click(await screen.findByRole('button', { name: '列入下一輪補搜' }))
    await screen.findByText(/將在下一輪同步時搜尋/)
    expect(
      fn.mock.calls
        .filter(([url, init]) => url.endsWith('/watches') && init?.method === 'POST')
        .map(([, init]) => JSON.parse(String(init?.body))),
    ).toEqual([{ term: 'gaussian splatting' }])
    await user.click(screen.getByRole('button', { name: '取消' }))
    await screen.findByRole('button', { name: '列入下一輪補搜' })
  })
  test('首頁提示補搜已找到的關鍵字', async () => {
    const fn = backend({ watches: [{ ...watchSample, status: 'found', found: 4 }] })
    render(<App />)
    const link = await screen.findByRole('link', { name: /gaussian splatting/ })
    expect(link.getAttribute('href')).toBe('#explore?q=gaussian%20splatting')
    await screen.findByText(/4 筆/)
    await userEvent.click(screen.getByRole('button', { name: '知道了' }))
    await waitFor(() => expect(screen.queryByText('補搜找到了')).toBeNull())
    expect(
      fn.mock.calls.filter(([, init]) => init?.method === 'DELETE').map(([path]) => path),
    ).toEqual([])
  })
  test('週報回覆使用者列入補搜的關鍵字，找到與未找到都交代', async () => {
    backend({
      populated: true,
      answers: [
        {
          term: 'gaussian splatting',
          status: 'found',
          found: 2,
          runs: 1,
          items: [{ title: 'SplatKit', url: 'https://example.org/splat' }],
        },
        { term: 'nowhere', status: 'given_up', found: 0, runs: 3, items: [] },
        { term: 'waiting', status: 'pending', found: 0, runs: 0, items: [] },
      ],
    })
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: '預覽週報' }))
    await screen.findByRole('heading', { name: '你搜尋過的關鍵字' })
    expect(screen.getByRole('link', { name: 'SplatKit' }).getAttribute('href')).toBe(
      'https://example.org/splat',
    )
    expect(screen.getByRole('link', { name: '查看全部' }).getAttribute('href')).toBe(
      '#explore?q=gaussian%20splatting',
    )
    screen.getByText(/補搜 3 輪仍未找到/)
    screen.getByText(/下一輪同步時開始補搜/)
  })
  test('預覽標示缺漏來源，沒有寄送與正式發佈的副作用', async () => {
    const fn = backend({ populated: true })
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: '預覽週報' }))
    await screen.findByText(/部分缺漏/)
    expect(screen.queryByRole('button', { name: 'Discord' })).toBeNull()
    expect(
      fn.mock.calls.filter(([, init]) => init?.method === 'POST').map(([path]) => path),
    ).toEqual(['/api/v1/reports'])
  })
  test('同步失敗時明確回報錯誤', async () => {
    backend({ fail: '/sync' })
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: '開始同步' }))
    await screen.findByText('測試服務暫停')
  })
  test('新增主題時保留完整片語並去除空白與重複詞', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#topics')
    render(<App />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '新增主題' }))
    await user.type(screen.getByLabelText('主題名稱'), '運動分析')
    await user.type(screen.getByLabelText('直接搜尋詞'), 'player tracking、tracking、tracking')
    await user.click(screen.getByRole('button', { name: '儲存' }))
    await screen.findByText('儲存追蹤主題完成')
    const req = fn.mock.calls.find(
      ([url, init]) => url.endsWith('/topics') && init?.method === 'POST',
    )
    expect(JSON.parse(String(req?.[1]?.body))).toMatchObject({
      name: '運動分析',
      keywords: ['player tracking', 'tracking'],
    })
  })
  test('GitHub Releases 只傳送可編輯的欄位', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#sources')
    render(<App />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '新增來源' }))
    await user.type(screen.getByLabelText('名稱'), 'Test')
    await user.selectOptions(screen.getByRole('combobox'), 'releases')
    await user.type(screen.getByLabelText('網址'), 'https://github.com/owner/repo')
    await user.click(screen.getByRole('button', { name: '儲存' }))
    await screen.findByText('儲存情報來源完成')
    const req = fn.mock.calls.find(
      ([url, init]) => url.endsWith('/sources') && init?.method === 'POST',
    )
    expect(JSON.parse(String(req?.[1]?.body))).toEqual({
      name: 'Test',
      enabled: true,
      kind: 'releases',
      url: 'https://github.com/owner/repo',
      interval_hours: 24,
      query: '',
    })
  })
  test('未儲存前不測試模型，儲存後可主動測試', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#settings/ai')
    render(<App />)
    const user = userEvent.setup()
    await user.selectOptions(await screen.findByLabelText('AI 摘要'), 'mock')
    expect(screen.getByRole('button', { name: '測試摘要' }).hasAttribute('disabled')).toBe(true)
    await user.click(screen.getByRole('button', { name: '儲存' }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '測試摘要' }).hasAttribute('disabled')).toBe(false),
    )
    expect(fn.mock.calls.filter(([url]) => url.endsWith('/test/ai'))).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: '測試摘要' }))
    await screen.findByText('摘要測試成功')
  })
  test('Discord 讀取失敗的原因顯示在通知設定，清理前需確認', async () => {
    const fetcher = backend()
    location.hash = 'settings/send'
    render(<App />)
    const user = userEvent.setup()
    expect(await screen.findByText('請開啟 Message Content Intent')).toBeTruthy()
    act(() => {
      location.hash = 'settings/data'
    })
    vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
    await user.click(await screen.findByRole('button', { name: '立即清理' }))
    const cleaned = () =>
      fetcher.mock.calls.some(([url, init]) => url.endsWith('/cleanup') && init?.method === 'POST')
    expect(cleaned()).toBe(false)
    await user.click(screen.getByRole('button', { name: '立即清理' }))
    await waitFor(() => expect(cleaned()).toBe(true))
  })
  test('取消測試寄送不觸發任何外部通知', async () => {
    const confirm = vi.fn(() => false)
    vi.stubGlobal('confirm', confirm)
    const fn = backend()
    history.replaceState({}, '', '/#settings/send')
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: '發送測試訊息' }))
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('發送真實測試訊息'))
    expect(fn.mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true)
  })
  test('金鑰輸入留空時不清除既有欄位', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#settings/secrets')
    render(<App />)
    const user = userEvent.setup()
    const existing = (await screen.findByLabelText('GitHub Token（選填）')) as HTMLInputElement
    expect(existing.value).toBe('')
    const field = screen.getByLabelText('Discord Bot Token') as HTMLInputElement
    await user.type(field, 'sample')
    await user.click(screen.getByRole('button', { name: '儲存連線設定' }))
    await screen.findByText('已更新連線設定')
    expect(field.value).toBe('')
    const req = fn.mock.calls.find(
      ([url, init]) => url.endsWith('/secrets') && init?.method === 'PUT',
    )
    expect(JSON.parse(String(req?.[1]?.body))).toEqual({ DISCORD_BOT_TOKEN: 'sample' })
  })
  test('清除金鑰需確認，且只傳送單筆空值', async () => {
    const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
    vi.stubGlobal('confirm', confirm)
    const fn = backend()
    history.replaceState({}, '', '/#settings/secrets')
    render(<App />)
    const button = await screen.findByRole('button', { name: '清除 GitHub Token（選填）' })
    await userEvent.click(button)
    expect(fn.mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true)
    await userEvent.click(button)
    await screen.findByText('已清除 GitHub Token（選填）')
    const req = fn.mock.calls.find(
      ([url, init]) => url.endsWith('/secrets') && init?.method === 'PUT',
    )
    expect(JSON.parse(String(req?.[1]?.body))).toEqual({ GITHUB_TOKEN: '' })
  })
  test('切換設定頁籤前提示未儲存，取消切換時保留編輯內容', async () => {
    const confirm = vi.fn(() => false)
    vi.stubGlobal('confirm', confirm)
    backend()
    history.replaceState({}, '', '/#settings/send')
    render(<App />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Discord 頻道 ID'), '123')
    await user.click(screen.getByRole('link', { name: 'AI 來源' }))
    await waitFor(() => expect(confirm).toHaveBeenCalledOnce())
    expect(location.hash).toBe('#settings/send')
    expect((screen.getByLabelText('Discord 頻道 ID') as HTMLInputElement).value).toBe('123')
  })
  test('AI 來源卡片可選模型、排定備援順序並一起儲存', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#settings/ai')
    render(<App />)
    const user = userEvent.setup()
    await user.selectOptions(await screen.findByLabelText('AI 摘要'), 'enabled')
    await screen.findByText('尚未加入來源，請在下方卡片按「加入備援順序」。')
    expect(screen.queryByLabelText('OpenAI API Key')).not.toBeNull()
    const lists = screen.getAllByRole('button', { name: '取得模型清單' })
    await user.click(lists[1])
    await screen.findByText('OpenAI：可在模型欄位選取或搜尋 2 個模型')
    const listing = fn.mock.calls.find(([url]) => url.endsWith('/models'))
    expect(JSON.parse(String(listing?.[1]?.body))).toMatchObject({ id: 'openai', kind: 'openai' })
    const models = screen.getAllByLabelText('模型')
    await user.type(models[1], 'gpt-example')
    await user.type(models[0], 'llama3')
    const add = screen.getAllByRole('button', { name: '加入備援順序' })
    await user.click(add[1])
    await user.click(screen.getAllByRole('button', { name: '加入備援順序' })[0])
    await user.click(screen.getByRole('button', { name: '提前 Ollama' }))
    await user.click(screen.getByRole('button', { name: '儲存' }))
    await screen.findByText('已儲存設定')
    const save = fn.mock.calls.find(
      ([url, init]) => url.endsWith('/settings') && init?.method === 'PUT',
    )
    const body = JSON.parse(String(save?.[1]?.body))
    expect(body.ai_mode).toBe('enabled')
    expect(body.ai_order).toEqual(['ollama', 'openai'])
    expect(body.ai_sources.map((s: { id: string; model: string }) => [s.id, s.model])).toEqual([
      ['openai', 'gpt-example'],
      ['ollama', 'llama3'],
    ])
  })
  test('新增自訂來源時金鑰以來源代號另存', async () => {
    const fn = backend()
    history.replaceState({}, '', '/#settings/ai')
    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: '新增自訂來源' }))
    await user.type(screen.getByLabelText('來源名稱'), 'Lab')
    await user.type(screen.getByLabelText('Lab API Key'), 'secret')
    const saves = screen.getAllByRole('button', { name: '儲存金鑰' })
    await user.click(saves[saves.length - 1])
    await screen.findByText('已儲存 Lab 金鑰')
    const req = fn.mock.calls.find(
      ([url, init]) => url.endsWith('/secrets') && init?.method === 'PUT',
    )
    const [[name, value]] = Object.entries(JSON.parse(String(req?.[1]?.body)))
    expect(name).toMatch(/^AI_KEY_CUSTOM_[A-Z0-9]+$/)
    expect(value).toBe('secret')
  })
})
