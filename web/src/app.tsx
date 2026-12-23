import { useEffect, useRef, useState } from 'react'
import {
  BookOpenText,
  Bookmark,
  CheckCircle2,
  CircleAlert,
  Compass,
  LayoutDashboard,
  LoaderCircle,
  Menu,
  Moon,
  PanelLeft,
  Radio,
  Rss,
  Search,
  Settings2,
  Sun,
  X,
} from 'lucide-react'
import { Dashboard } from './dashboard'
import { Digests } from './digests'
import { Detail, Library } from './library'
import { Topics, Sources } from './manage'
import { Preferences } from './settings'
import { ShutdownScreen } from './shutdown'
import { api, errorMessage, useData } from './api'
import { Context, Loading, Modal, type Runtime } from './shared'
import type { Digest, Feedback, Item, Status, Topic } from './domain'

const pages = {
  home: ['情報總覽', LayoutDashboard],
  digests: ['每週週報', BookOpenText],
  explore: ['情報探索', Compass],
  library: ['收藏與待讀', Bookmark],
  topics: ['追蹤主題', Radio],
  sources: ['來源管理', Rss],
  settings: ['系統設定', Settings2],
} as const
type Page = keyof typeof pages
function route() {
  const [path, query = ''] = location.hash.slice(1).split('?')
  const [name, id] = path.split('/')
  const page = Object.hasOwn(pages, name) ? (name as Page) : 'home'
  return { page, id, query }
}

export function App() {
  const [stopping, stop] = useState(false)
  // Unmount the full workspace, including its pollers and unsaved-change handlers.
  return stopping ? <ShutdownScreen /> : <Workspace onShutdown={() => stop(true)} />
}

function unsaved() {
  return !!document.querySelector('form[data-unsaved="true"]')
}

function Workspace({ onShutdown }: { onShutdown: () => void }) {
  const [view, navigate] = useState(route)
  const { page, id, query } = view
  const [collapsed, fold] = useState(false)
  const [mobile, menu] = useState(false)
  const [dark, theme] = useState(document.documentElement.dataset.theme === 'dark')
  const [revision, refresh] = useState(0)
  const [tick, poll] = useState(0)
  const [active, setActive] = useState<Item>()
  const [preview, setPreview] = useState<Digest>()
  const [search, open] = useState(false)
  const [task, start] = useState('')
  const [closing, setClosing] = useState(false)
  const [toast, show] = useState<{ message: string; error?: boolean }>()
  const lock = useRef(false)
  const feedbackQueue = useRef(Promise.resolve(true))
  const state = useData<Status>('/status', revision + tick)
  const topics = useData<Topic[]>('/topics', revision)
  const status = state.data
  const busy = closing ? '正在準備關閉 Pulsar' : task || (status?.busy ? '背景工作進行中' : '')
  const last = useRef(status)
  const changed = () => refresh((v) => v + 1)

  useEffect(() => {
    let accepted = location.href
    function beforeUnload(e: BeforeUnloadEvent) {
      if (unsaved()) {
        e.preventDefault()
        e.returnValue = true
      }
    }
    function change() {
      if (unsaved() && !confirm('設定尚未儲存，確定捨棄變更並離開嗎？')) {
        history.replaceState(null, '', accepted)
        return
      }
      accepted = location.href
      navigate(route())
      menu(false)
      open(false)
      setActive(undefined)
      window.scrollTo(0, 0)
    }
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape') menu(false)
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === 'k' &&
        !document.querySelector('dialog[open]')
      ) {
        e.preventDefault()
        open(true)
      }
    }
    window.addEventListener('hashchange', change)
    window.addEventListener('beforeunload', beforeUnload)
    window.addEventListener('keydown', key)
    return () => {
      window.removeEventListener('hashchange', change)
      window.removeEventListener('beforeunload', beforeUnload)
      window.removeEventListener('keydown', key)
    }
  }, [])
  useEffect(() => {
    document.title = pages[page][0] + ' · Pulsar'
  }, [page])
  useEffect(() => {
    const timer = window.setInterval(() => poll((t) => t + 1), busy ? 5000 : 45000)
    return () => clearInterval(timer)
  }, [busy])
  useEffect(() => {
    if (
      status &&
      last.current &&
      !status.busy &&
      (last.current.busy ||
        last.current.last_sync !== status.last_sync ||
        last.current.next_digest !== status.next_digest)
    )
      changed()
    last.current = status
  }, [status])
  useEffect(() => {
    if (!toast || toast.error) return
    const timer = setTimeout(() => show(undefined), 6000)
    return () => clearTimeout(timer)
  }, [toast])

  const notice: Runtime['notice'] = (message, error) => show({ message, error })
  const run: Runtime['run'] = async (label, action) => {
    if (lock.current) return false
    lock.current = true
    start(label)
    show(undefined)
    try {
      const message = await action()
      if (message) notice(message)
      return true
    } catch (e) {
      notice(errorMessage(e), true)
      return false
    } finally {
      lock.current = false
      start('')
      changed()
    }
  }
  function markPreview(item: Item, feedback: Feedback) {
    setPreview(
      (prev) =>
        prev && {
          ...prev,
          items: prev.items.map((i) => (i.id === item.id ? { ...i, feedback } : i)),
        },
    )
    setActive((prev) => (prev?.id === item.id ? { ...prev, feedback } : prev))
  }
  // Preserve click order if opening an unread item races a save or rating.
  const mark: Runtime['mark'] = (item, value) =>
    (feedbackQueue.current = feedbackQueue.current.then(async () => {
      try {
        const feedback = await api<Feedback>('/items/' + item.id + '/feedback', 'PUT', value)
        markPreview(item, feedback)
        changed()
        if ('note' in value) notice('已儲存筆記')
        return true
      } catch (e) {
        notice(errorMessage(e), true)
        return false
      }
    }))
  const app: Runtime = {
    status,
    revision,
    topics: topics.data || [],
    busy,
    notice,
    run,
    mark,
    async shutdown() {
      if (lock.current || busy) return
      if (unsaved()) {
        notice('設定尚未儲存，請先儲存變更再關閉 Pulsar。', true)
        return
      }
      lock.current = true
      setClosing(true)
      try {
        const saved = await feedbackQueue.current
        const warning = saved ? '' : '上次的筆記或回饋未能儲存。\n\n'
        if (
          !confirm(
            warning +
              '確定關閉 Pulsar？\n\n這會結束本機後端，停止所有分頁的網頁服務、API 與自動排程。Windows 登入自動啟動設定會保留。',
          )
        )
          return
        await api('/shutdown', 'POST', { confirm: true }, AbortSignal.timeout(10000), 202)
        onShutdown()
      } catch (error) {
        const expired = error instanceof Error && error.name === 'TimeoutError'
        notice(expired ? '關閉要求逾時，請確認本機服務狀態。' : errorMessage(error), true)
      } finally {
        lock.current = false
        setClosing(false)
      }
    },
    error: toast?.error ? toast.message : undefined,
    inspect(item) {
      show(undefined)
      setActive(item)
      if (!item.feedback.read) mark(item, { read: true })
    },
    sync(source_id) {
      if (
        !source_id &&
        status?.x_accounts &&
        !confirm(`這次會同步 ${status.x_accounts} 個 X 公開帳號，可能產生 X API 費用。要繼續嗎？`)
      )
        return
      run('同步來源', async () => {
        const res = await api<{ success: number; failures: string[]; count: number }>(
          '/sync',
          'POST',
          { source_id },
        )
        const count = res.failures.length
        const message = '成功同步 ' + res.success + ' 個來源，新增 ' + res.count + ' 筆'
        if (count) notice(message + '。' + count + ' 個來源失敗，請查看來源管理。', true)
        else return message
      })
    },
    preview(filters = {}) {
      run('產生週報預覽', async () => {
        const report = await api<Digest>('/reports', 'POST', filters)
        setPreview(report)
        location.hash = 'digests/preview'
      })
    },
    publish(regenerate = false) {
      run('建立正式週報', async () => {
        const report = await api<Digest>('/publish', 'POST', { regenerate })
        location.hash = 'digests/' + report.id
      })
    },
  }
  const nav = (keys: Page[]) =>
    keys.map((key) => {
      const [name, Icon] = pages[key]
      const count = key === 'library' ? status?.saved : key === 'explore' ? status?.unread : 0
      return (
        <a
          key={key}
          href={'#' + key}
          onClick={() => menu(false)}
          title={name}
          aria-current={key === page ? 'page' : undefined}
        >
          <Icon />
          <span>{name}</span>
          {!!count && (
            <small title={key === 'explore' ? '未讀情報' : '收藏總數'}>
              {count.toLocaleString()}
            </small>
          )}
        </a>
      )
    })
  return (
    <Context.Provider value={app}>
      <div
        className={'shell' + (collapsed ? ' folded' : '') + (mobile ? ' mobile' : '')}
        inert={closing}
      >
        {mobile && <button className="overlay" aria-label="關閉選單" onClick={() => menu(false)} />}
        <aside className="rail">
          <a
            href="#home"
            className="brand"
            aria-label="Pulsar 個人情報"
            onClick={() => menu(false)}
          >
            <img src="/pulsar.svg" width={35} height={35} alt="Pulsar" />
            <span>
              Pulsar<small>個人情報</small>
            </span>
          </a>
          <nav aria-label="閱讀">{nav(['home', 'digests', 'explore', 'library'])}</nav>
          <nav aria-label="管理">
            <h4>管理</h4>
            {nav(['topics', 'sources', 'settings'])}
          </nav>
          <div className="local">
            <i className={state.error ? 'down' : ''} />
            {state.error ? '服務未連線' : status ? '本機已連線' : '正在連線'}
          </div>
        </aside>
        <div className="workspace">
          <header className="topbar">
            <button aria-label="開啟選單" className="icon mobileOnly" onClick={() => menu(true)}>
              <Menu />
            </button>
            <button
              aria-label="收合側欄"
              className="icon desktopOnly"
              onClick={() => fold(!collapsed)}
            >
              <PanelLeft />
            </button>
            <span className="crumb">{pages[page][0]}</span>
            <button className="searchButton" aria-label="搜尋所有情報" onClick={() => open(true)}>
              <Search />
              <span>搜尋情報</span>
              <kbd>Ctrl K</kbd>
            </button>
            <button
              aria-label={dark ? '切換淺色' : '切換深色'}
              title={dark ? '切換淺色' : '切換深色'}
              className="icon"
              onClick={() => {
                const next = dark ? 'light' : 'dark'
                localStorage.setItem('pulsar-theme', next)
                document.documentElement.dataset.theme = next
                theme(!dark)
              }}
            >
              {dark ? <Sun /> : <Moon />}
            </button>
          </header>
          <main>
            {busy && (
              <div className="prompt" role="status">
                <LoaderCircle className="spin" />
                {busy}，請稍候…
              </div>
            )}
            {state.error && <Loading {...state} />}
            {topics.error && <Loading {...topics} />}
            {page === 'home' ? (
              <Dashboard />
            ) : page === 'digests' ? (
              <Digests id={id} preview={preview} />
            ) : page === 'topics' ? (
              <Topics />
            ) : page === 'sources' ? (
              <Sources />
            ) : page === 'settings' ? (
              <Preferences tab={id} />
            ) : (
              <Library key={page} library={page === 'library'} query={query} />
            )}
          </main>
        </div>
      </div>
      {search && (
        <Modal close={() => open(false)} title="搜尋所有情報">
          <form
            className="searchBar"
            onSubmit={(e) => {
              e.preventDefault()
              const q = String(new FormData(e.currentTarget).get('q')).trim()
              location.hash = 'explore?q=' + encodeURIComponent(q)
              open(false)
            }}
          >
            <label>
              <Search />
              <input
                name="q"
                type="search"
                autoFocus
                placeholder="輸入關鍵詞…"
                aria-label="輸入關鍵詞"
              />
            </label>
            <button className="primary">搜尋</button>
          </form>
        </Modal>
      )}
      {active && (
        <Detail item={active} snapshot={page === 'digests'} close={() => setActive(undefined)} />
      )}
      {toast && (
        <div
          className={'toast' + (toast.error ? ' warn' : '')}
          role={toast.error ? 'alert' : 'status'}
        >
          {toast.error ? <CircleAlert /> : <CheckCircle2 />}
          {toast.message}
          <button className="icon" aria-label="關閉提示" onClick={() => show(undefined)}>
            <X />
          </button>
        </div>
      )}
    </Context.Provider>
  )
}
