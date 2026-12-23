import { useState, type ReactNode } from 'react'
import { Archive, FlaskConical, Power, RefreshCw, Trash2 } from 'lucide-react'
import { api, errorMessage, stamp, useData } from './api'
import { Heading, Loading, Save, Switch, TextField, useApp } from './shared'
import { AISources } from './aisources'
import type { Settings, Startup, Usage } from './domain'

const names = {
  rules: '排程與排序',
  ai: 'AI 來源',
  send: '通知',
  secrets: '連線與金鑰',
  data: '資料管理',
}
const week = ['一', '二', '三', '四', '五', '六', '日']
const secretFields = {
  DISCORD_BOT_TOKEN: 'Discord Bot Token',
  GITHUB_TOKEN: 'GitHub Token（選填）',
  X_BEARER_TOKEN: 'X Bearer Token（選填）',
}
function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="panel stack">
      <h3>{title}</h3>
      {children}
    </section>
  )
}

function StartupPanel() {
  const state = useData<Startup>('/startup')
  return (
    <Section title="後端常駐模式">
      {state.data ? (
        <StartupControls initial={state.data} refresh={state.retry} />
      ) : (
        <Loading {...state} />
      )}
    </Section>
  )
}

const startupActions = {
  start: {
    body: { resident: true },
    question: '啟用本次執行的內建排程？系統會立即檢查到期工作，可能補發週報或使用付費服務。',
    message: '已啟用內建排程',
  },
  pause: {
    body: { resident: false },
    question: '暫停本次執行的內建排程？執行中的工作會繼續，網頁和 API 仍可使用。',
    message: '已暫停內建排程',
  },
  enable: {
    body: { enabled: true },
    question: '每次登入這個 Windows 帳號時，在背景啟動 Pulsar 和內建排程？',
    message: '已啟用 Windows 登入時自動啟動',
  },
  disable: {
    body: { enabled: false },
    question: '停用 Windows 登入時自動啟動？目前的服務和排程會維持原狀。',
    message: '已停用 Windows 登入時自動啟動',
  },
  remove: {
    body: null,
    question: '移除這個 Windows 帳號的自動啟動設定？目前服務、桌面捷徑和資料都會保留。',
    message: '已移除 Windows 自動啟動設定',
  },
}

function StartupControls({ initial, refresh }: { initial: Startup; refresh: () => void }) {
  const { notice, busy, shutdown } = useApp()
  const [startup, setStartup] = useState(initial)
  const [pending, setPending] = useState(false)
  const { can_shutdown, resident, supported, installed, enabled, detail } = startup
  async function change(action: keyof typeof startupActions) {
    const { body, question, message } = startupActions[action]
    if (pending || !confirm(question)) return
    setPending(true)
    try {
      const updated = body
        ? await api<Startup>('/startup', 'PUT', body)
        : await api<Startup>('/startup', 'DELETE')
      setStartup(updated)
      notice(message)
    } catch (error) {
      notice(errorMessage(error), true)
      refresh()
    } finally {
      setPending(false)
    }
  }
  return (
    <>
      <div className="startupRow">
        <div className="between shutdownRow">
          <div>
            <strong>常駐後端</strong>
            <p id="shutdownHint">
              {can_shutdown
                ? '關閉瀏覽器後，Pulsar 仍會在背景執行。關閉 Pulsar 才會停止網頁服務、API 與自動排程。'
                : '此環境不支援從網頁關閉後端，請在啟動服務的主機上停止程式。'}
            </p>
          </div>
          <button
            className="shutdownButton"
            type="button"
            disabled={!can_shutdown || pending || !!busy}
            aria-describedby="shutdownHint"
            onClick={shutdown}
          >
            <Power />
            關閉 Pulsar
          </button>
        </div>
        {can_shutdown && busy && <small>請等目前的工作完成後再關閉。</small>}
      </div>
      <div className="startupRow">
        <div className="actions">
          <Switch
            label="本次執行的內建排程"
            checked={resident}
            disabled={pending}
            onChange={(next) => change(next ? 'start' : 'pause')}
          />
          <span className={resident ? 'pill green' : 'pill'}>{resident ? '執行中' : '已暫停'}</span>
        </div>
        <p>控制自動同步和出刊。暫停後仍可使用網頁與 API。此開關只影響本次執行。</p>
      </div>
      <div className="startupRow">
        <div className="between">
          <div className="actions">
            <Switch
              label="Windows 登入時自動啟動"
              checked={enabled}
              disabled={pending || !supported}
              onChange={(next) => change(next ? 'enable' : 'disable')}
            />
            <span className={enabled ? 'pill green' : 'pill'}>
              {!supported ? '無法管理' : enabled ? '已啟用' : installed ? '已停用' : '尚未安裝'}
            </span>
          </div>
          {supported && installed && (
            <button
              className="text danger"
              type="button"
              disabled={pending}
              onClick={() => change('remove')}
            >
              <Trash2 />
              移除自動啟動
            </button>
          )}
        </div>
        {supported && <p>登入後在背景啟動 Pulsar 和內建排程。此設定不影響目前的服務。</p>}
        {detail && <p>{detail}</p>}
        {!supported && !detail && <p>請在 Windows 本機執行 Pulsar 以管理登入設定。</p>}
      </div>
      <div className="between">
        <small role="status">
          {pending ? '正在套用變更…' : '本區操作確認後立即套用，無須另行儲存。'}
        </small>
        <button type="button" className="text" onClick={refresh} disabled={pending}>
          <RefreshCw />
          重新讀取狀態
        </button>
      </div>
    </>
  )
}

function UsagePanel() {
  const { revision } = useApp()
  const { data, ...state } = useData<Usage>('/usage', revision)
  return (
    <Section title="模型用量">
      {data ? (
        <div className="statList">
          <div>
            <span>月份</span>
            <b>{data.month}</b>
          </div>
          <div>
            <span>呼叫次數</span>
            <b>
              {data.calls} 次（含 {data.estimated_calls} 次估算）
            </b>
          </div>
          <div>
            <span>輸入 / 輸出 tokens</span>
            <b>
              {data.input_tokens.toLocaleString()} / {data.output_tokens.toLocaleString()}
            </b>
          </div>
          <div>
            <span>預估成本</span>
            <b>US$ {data.cost_usd.toFixed(6)}</b>
          </div>
        </div>
      ) : (
        <Loading {...state} />
      )}
    </Section>
  )
}

function Deliveries() {
  const { revision } = useApp()
  const labels = { sent: '已送出', failed: '發送失敗', sending: '發送中或尚未確認' }
  const { data, ...state } = useData<
    {
      period: string
      channel: string
      state: keyof typeof labels
      updated: string
      message: string
    }[]
  >('/deliveries', revision)
  return (
    <Section title="近期通知紀錄">
      {data ? (
        !data.length ? (
          <p>尚無發送紀錄。測試訊息不會列在這裡。</p>
        ) : (
          data.map((row) => (
            <div key={row.period + row.channel}>
              <b>
                {row.channel === 'gmail' ? 'Gmail' : 'Discord'} · {labels[row.state]}
              </b>
              <p>
                {row.period.startsWith('error-') ? '同步異常' : '截止 ' + stamp(row.period)} ·
                更新於 {stamp(row.updated)}
              </p>
              {row.message && <div className="error">{row.message}</div>}
            </div>
          ))
        )
      ) : (
        <Loading {...state} />
      )}
    </Section>
  )
}

function Inbox() {
  const { run, revision, busy } = useApp()
  const { data } = useData<{ checked: string | null; error: string }>('/inbox', revision)
  if (!data) return null
  return (
    <div className="stack">
      {data.error && <div className="error">{data.error}</div>}
      <div className="between">
        <small>{data.checked ? '上次讀取 ' + stamp(data.checked) : '尚未讀取過頻道'}</small>
        <button
          type="button"
          className="text"
          disabled={!!busy}
          onClick={() =>
            run('讀取 Discord', async () => {
              const result = await api<{ saved: number; queued: number; error: string }>(
                '/inbox',
                'POST',
                {},
              )
              if (result.error) throw new Error(result.error)
              return `已讀取頻道，新增收藏 ${result.saved} 則、待查 ${result.queued} 項`
            })
          }
        >
          <RefreshCw />
          立即讀取
        </button>
      </div>
    </div>
  )
}

function Cleanup() {
  const { run, revision, busy } = useApp()
  const { data, ...state } = useData<{ removable: number; last: string | null }>(
    '/cleanup',
    revision,
  )
  return (
    <Section title="清理舊情報">
      {data ? (
        <>
          <p>
            依「排程與排序 → 定期清理」的規則，目前有 {data.removable.toLocaleString()} 則可以清理。
            {data.last && ' 上次清理 ' + stamp(data.last) + '。'}
          </p>
          <div>
            <button
              disabled={!!busy || !data.removable}
              onClick={() => {
                if (!confirm('刪除 ' + data.removable + ' 則舊情報？刪除後只能從備份還原。')) return
                run('清理舊情報', async () => {
                  const { removed } = await api<{ removed: number }>('/cleanup', 'POST', {})
                  return '已清理 ' + removed + ' 則舊情報'
                })
              }}
            >
              <Trash2 />
              立即清理
            </button>
          </div>
        </>
      ) : (
        <Loading {...state} />
      )}
    </Section>
  )
}

function Keys() {
  const { run, revision, busy } = useApp()
  const keys = useData<Record<string, boolean>>('/secrets', revision)
  const [draft, set] = useState<Record<string, string>>({})
  const edits = Object.fromEntries(Object.entries(draft).filter(([, s]) => s.trim()))
  function clear(key: string, label: string) {
    if (!confirm('確定清除「' + label + '」？這會立即用空值覆蓋同名環境變數，其他設定不變。'))
      return
    run('清除連線設定', async () => {
      await api('/secrets', 'PUT', { [key]: '' })
      set((previous) => ({ ...previous, [key]: '' }))
      return '已清除 ' + label
    })
  }
  return (
    <form
      className="stack"
      data-unsaved={!!Object.keys(edits).length}
      autoComplete="off"
      onSubmit={(e) => {
        e.preventDefault()
        run('更新連線設定', async () => {
          await api('/secrets', 'PUT', edits)
          set({})
          return '已更新連線設定'
        })
      }}
    >
      <Section title="通知與情報來源金鑰">
        <p>
          只填寫需要更換的欄位。既有的值不回傳至瀏覽器。AI 模型的網址與金鑰請到
          <a className="more" href="#settings/ai">
            AI 來源
          </a>
          的各來源卡片設定。
        </p>
        {keys.data ? (
          <div className="grid">
            {Object.entries(secretFields).map(([key, label]) => (
              <div key={key}>
                <TextField
                  label={label}
                  value={draft[key] || ''}
                  set={(v) => set({ ...draft, [key]: v })}
                  type={key.endsWith('URL') ? 'url' : 'password'}
                  placeholder={
                    keys.data?.[key]
                      ? '已設定，留空保留'
                      : key === 'OLLAMA_BASE_URL'
                        ? 'http://127.0.0.1:11434'
                        : '尚未設定'
                  }
                />
                {keys.data?.[key] && (
                  <button
                    type="button"
                    className="text danger"
                    disabled={!!busy}
                    aria-label={'清除 ' + label}
                    onClick={() => clear(key, label)}
                  >
                    清除已儲存的值
                  </button>
                )}
              </div>
            ))}
          </div>
        ) : (
          <Loading {...keys} />
        )}
        <Save label="儲存連線設定" disabled={!Object.keys(edits).length} />
      </Section>
    </form>
  )
}
function Data() {
  const { run, busy } = useApp()
  return (
    <div className="stack">
      <Section title="資料庫備份">
        <p>在本機建立包含歷史週報、情報、回饋與私人筆記的資料庫快照。</p>
        <div>
          <button
            disabled={!!busy}
            onClick={() =>
              run('備份資料庫', async () => {
                const data = await api<{ file: string }>('/backup', 'POST', {})
                return '已備份至 ' + data.file
              })
            }
          >
            <Archive />
            建立備份
          </button>
        </div>
      </Section>
      <Cleanup />
    </div>
  )
}
type Numeric = { [K in keyof Settings]: Settings[K] extends number ? K : never }[keyof Settings]
function ConfigForm({ initial, tab }: { initial: Settings; tab: string }) {
  const { run, busy } = useApp()
  const [cfg, set] = useState(initial)
  const edit = (change: Partial<Settings>) => set({ ...cfg, ...change })
  function num(key: Numeric, label: string, min = 0, max = 10, step = 0.1) {
    return (
      <TextField
        type="number"
        label={label}
        value={Number.isNaN(cfg[key]) ? '' : String(cfg[key])}
        required
        min={min}
        max={max}
        step={step}
        set={(v) => edit({ [key]: v === '' ? NaN : Number(v) })}
      />
    )
  }
  const dirty = Object.keys(initial).filter(
    (k) =>
      JSON.stringify(cfg[k as keyof Settings]) !== JSON.stringify(initial[k as keyof Settings]),
  ) as (keyof Settings)[]
  function test(label: string) {
    return (
      <button
        type="button"
        disabled={!!busy || !!dirty.length}
        title={dirty.length ? '請先儲存變更' : label}
        onClick={() => {
          if (!confirm('發送真實測試訊息至 ' + cfg.discord_channel + '？')) return
          run(
            label,
            async () => (await api<{ message: string }>('/test/discord', 'POST', {})).message,
          )
        }}
      >
        <FlaskConical />
        {label}
      </button>
    )
  }
  return (
    <form
      className="stack"
      data-unsaved={!!dirty.length}
      onSubmit={(e) => {
        e.preventDefault()
        run('儲存設定', async () => {
          await api('/settings', 'PUT', Object.fromEntries(dirty.map((key) => [key, cfg[key]])))
          return '已儲存設定'
        })
      }}
    >
      {tab === 'rules' && (
        <>
          <Section title="排程 · 台灣時間">
            <div className="grid">
              <TextField
                label="每日同步"
                type="time"
                value={cfg.daily_time}
                set={(daily_time) => edit({ daily_time })}
                required
              />
              <label>
                每週出刊日
                <select
                  value={cfg.weekday}
                  onChange={(e) => edit({ weekday: Number(e.target.value) })}
                >
                  {week.map((w, i) => (
                    <option key={i} value={i}>
                      星期{w}
                    </option>
                  ))}
                </select>
              </label>
              <TextField
                label="週報截止時間"
                type="time"
                value={cfg.weekly_time}
                set={(weekly_time) => edit({ weekly_time })}
                required
              />
            </div>
            <small>請保持電腦清醒、帳號登入且網路連線正常，才能準時同步與出刊。</small>
          </Section>
          <Section title="推薦與排序">
            <div className="grid">
              {num('min_score', '最低入選分數', 0, 140)}
              {num('news_limit', '新聞則數', 0, 10, 1)}
              {num('topic_limit', '每個主題的名額上限', 1, 10, 1)}
              {num('repo_min_stars', '開源專案最低星數（0 表示不限）', 0, 10000000, 1)}
              {num('fork_min_stars', '衍生專案保留門檻（星數）', 0, 10000000, 1)}
              {num('weight_relevance', '主題相關性權重')}
              {num('weight_priority', '個人優先度權重')}
              {num('weight_code', '可實作性權重')}
              {num('weight_evidence', '可查證性權重')}
            </div>
            <Switch
              label="依收藏與不感興趣微調推薦排序（累積越多越明顯）"
              checked={cfg.learn}
              onChange={(learn) => edit({ learn })}
            />
          </Section>
          <Section title="定期清理">
            <Switch
              label="每天自動清理舊情報"
              checked={cfg.cleanup_enabled}
              onChange={(cleanup_enabled) => edit({ cleanup_enabled })}
            />
            <div className="grid">
              {num('cleanup_days', '保留最近幾天的全部情報', 7, 3650, 1)}
              {num('cleanup_keep', '更早的情報每週保留幾則', 0, 100000, 1)}
            </div>
            <small>
              超過天數後，每週只留下符合追蹤主題、分數最高的情報。收藏、待讀、寫過筆記或評價的，以及上過週報的，一定保留。第一次清理前會自動備份資料庫。
            </small>
          </Section>
        </>
      )}
      {tab === 'ai' && <AISources cfg={cfg} edit={edit} dirty={!!dirty.length} num={num} />}
      {tab === 'send' && (
        <>
          <Section title="Discord Bot">
            <Switch
              label="排程出刊後推送週報"
              checked={cfg.discord_enabled}
              onChange={(discord_enabled) => edit({ discord_enabled })}
            />
            <TextField
              label="Discord 頻道 ID"
              value={cfg.discord_channel}
              set={(discord_channel) => edit({ discord_channel })}
              required={cfg.discord_enabled}
            />
            <Switch
              label="讀取頻道：按表符收藏、傳關鍵字列入補搜清單"
              checked={cfg.discord_inbox}
              onChange={(discord_inbox) => edit({ discord_inbox })}
            />
            <small>
              電腦關機時的表符和訊息會留在 Discord，下次啟動後補上。Bot
              需要「讀取訊息歷史」權限，並在 Developer Portal 開啟 Message Content Intent。
            </small>
            {cfg.discord_inbox && <Inbox />}
            <div>{test('發送測試訊息')}</div>
          </Section>
          <Switch
            label="同步失敗時通知我"
            checked={cfg.notify_errors}
            onChange={(notify_errors) => edit({ notify_errors })}
          />
          <small>
            先儲存變更，再進行測試。
            <a className="more" href="#settings/secrets">
              設定 Discord Bot Token
            </a>
          </small>
        </>
      )}
      <Save disabled={!dirty.length} />
      {tab === 'ai' && <UsagePanel />}
      {tab === 'send' && <Deliveries />}
    </form>
  )
}

export function Preferences({ tab }: { tab?: string }) {
  const { revision } = useApp()
  const active = tab && Object.hasOwn(names, tab) ? tab : 'rules'
  const result = useData<Settings>('/settings', revision)
  return (
    <>
      <Heading title="系統設定" />
      <nav className="tabs spaced">
        {Object.entries(names).map(([k, v]) => (
          <a key={k} href={'#settings/' + k} aria-current={active === k ? 'page' : undefined}>
            {v}
          </a>
        ))}
      </nav>
      <div className="settings">
        {active === 'rules' && <StartupPanel />}
        {active === 'secrets' ? (
          <Keys />
        ) : active === 'data' ? (
          <Data />
        ) : result.data ? (
          <ConfigForm
            key={active + JSON.stringify(result.data)}
            initial={result.data}
            tab={active}
          />
        ) : (
          <Loading {...result} />
        )}
      </div>
    </>
  )
}
