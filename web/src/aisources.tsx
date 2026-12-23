import { useState, type ReactNode } from 'react'
import {
  ArrowDown,
  ArrowUp,
  FlaskConical,
  KeyRound,
  ListPlus,
  Plus,
  RefreshCw,
  Trash2,
  X,
} from 'lucide-react'
import { api, useData } from './api'
import { Switch, TextField, useApp } from './shared'
import type { AISource, Settings } from './domain'

type Kind = AISource['kind']
export const kindLabels: Record<Kind, string> = {
  ollama: 'Ollama',
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  gemini: 'Gemini',
  nvidia: 'NVIDIA NIM',
  custom: '自訂來源',
}
const kindHints: Record<Kind, string> = {
  ollama: '本機 · 免費',
  openai: '雲端 · API Key',
  anthropic: '雲端 · API Key',
  gemini: '雲端 · API Key',
  nvidia: '雲端 · nvapi- 金鑰',
  custom: 'OpenAI 相容',
}
const builtins: Kind[] = ['ollama', 'openai', 'anthropic', 'gemini', 'nvidia']
const localHosts = ['localhost', '127.0.0.1', '[::1]', 'host.docker.internal']
const modes = {
  disabled: '停用 · 只產生基本版',
  enabled: '使用 AI 來源（依備援順序）',
  mock: 'Mock · 模擬測試，不呼叫模型',
}

export function keyName(source: AISource) {
  return source.id === source.kind
    ? source.kind.toUpperCase() + '_API_KEY'
    : 'AI_KEY_' + source.id.toUpperCase().replace(/[^A-Z0-9]/g, '_')
}
export function sourceLabel(source: AISource) {
  return source.name.trim() || kindLabels[source.kind]
}
function blank(kind: Kind, id: string = kind): AISource {
  return {
    id,
    kind,
    name: '',
    base_url: '',
    model: '',
    input_usd_per_million: 0,
    output_usd_per_million: 0,
  }
}
function isLocal(source: AISource) {
  if (source.kind === 'ollama') return true
  if (source.kind !== 'custom') return false
  try {
    return localHosts.includes(new URL(source.base_url).hostname)
  } catch {
    return false
  }
}

export function AISources({
  cfg,
  edit,
  dirty,
  num,
}: {
  cfg: Settings
  edit: (change: Partial<Settings>) => void
  dirty: boolean
  num: (
    key: 'monthly_budget_usd',
    label: string,
    min: number,
    max: number,
    step: number,
  ) => ReactNode
}) {
  const { run, busy, revision } = useApp()
  const keys = useData<Record<string, boolean>>('/secrets', revision)
  if (!Array.isArray(cfg.ai_sources) || !Array.isArray(cfg.ai_order)) {
    return (
      <section className="panel stack">
        <h3>需要重新啟動 Pulsar</h3>
        <p className="error">
          網頁已更新，但背景服務仍是舊版本，讀不到 AI 來源設定。請在「排程與排序」按「關閉
          Pulsar」，再從桌面捷徑或 scripts\start.ps1 重新啟動。
        </p>
      </section>
    )
  }
  const saved = new Set(cfg.ai_sources.map((s) => s.id))
  const cards = [
    ...builtins.map((kind) => cfg.ai_sources.find((s) => s.id === kind) ?? blank(kind)),
    ...cfg.ai_sources.filter((s) => s.kind === 'custom'),
  ]
  const byId = Object.fromEntries(cards.map((s) => [s.id, s]))
  const order = cfg.ai_order.filter((id) => byId[id])
  const cloudInOrder = order.some((id) => !isLocal(byId[id]))

  function update(source: AISource) {
    edit({
      ai_sources: saved.has(source.id)
        ? cfg.ai_sources.map((s) => (s.id === source.id ? source : s))
        : [...cfg.ai_sources, source],
    })
  }
  function setOrder(next: string[], source?: AISource) {
    const sources = source && !saved.has(source.id) ? [...cfg.ai_sources, source] : cfg.ai_sources
    edit({ ai_order: next, ai_sources: sources })
  }
  function move(index: number, step: number) {
    const next = [...order]
    ;[next[index], next[index + step]] = [next[index + step], next[index]]
    setOrder(next)
  }
  function remove(source: AISource) {
    if (!confirm('刪除「' + sourceLabel(source) + '」？儲存設定後生效，已存的金鑰會一併清除。'))
      return
    edit({
      ai_sources: cfg.ai_sources.filter((s) => s.id !== source.id),
      ai_order: cfg.ai_order.filter((id) => id !== source.id),
    })
    if (keys.data?.[keyName(source)]) {
      run('清除來源金鑰', async () => {
        await api('/secrets', 'PUT', { [keyName(source)]: '' })
      })
    }
  }
  function add() {
    const id = 'custom-' + Date.now().toString(36)
    edit({ ai_sources: [...cfg.ai_sources, { ...blank('custom', id), name: '' }] })
  }
  function testChain() {
    if (cloudInOrder && !confirm('依備援順序呼叫模型進行測試？雲端模型會計入使用額度。')) return
    run('測試摘要', async () => (await api<{ message: string }>('/test/ai', 'POST', {})).message)
  }

  return (
    <>
      <section className="panel stack">
        <h3>AI 使用方式</h3>
        <p>
          系統所有需要 AI 的地方都使用同一組設定：依備援順序由上往下嘗試，前一個失敗才改用下一個。
        </p>
        <label>
          AI 摘要
          <select
            value={cfg.ai_mode}
            onChange={(e) => edit({ ai_mode: e.target.value as Settings['ai_mode'] })}
          >
            {Object.entries(modes).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {cfg.ai_mode === 'enabled' && (
          <div className="stack aiOrder">
            <strong>備援順序</strong>
            {order.length ? (
              <ol>
                {order.map((id, index) => (
                  <li key={id} className="between">
                    <span>
                      <b>{sourceLabel(byId[id])}</b>
                      <small> · {byId[id].model || '尚未選擇模型'}</small>
                    </span>
                    <span className="actions">
                      <button
                        type="button"
                        className="icon"
                        aria-label={'提前 ' + sourceLabel(byId[id])}
                        disabled={index === 0}
                        onClick={() => move(index, -1)}
                      >
                        <ArrowUp />
                      </button>
                      <button
                        type="button"
                        className="icon"
                        aria-label={'延後 ' + sourceLabel(byId[id])}
                        disabled={index === order.length - 1}
                        onClick={() => move(index, 1)}
                      >
                        <ArrowDown />
                      </button>
                      <button
                        type="button"
                        className="icon"
                        aria-label={'從備援順序移除 ' + sourceLabel(byId[id])}
                        onClick={() => setOrder(order.filter((x) => x !== id))}
                      >
                        <X />
                      </button>
                    </span>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="error">尚未加入來源，請在下方卡片按「加入備援順序」。</p>
            )}
            <small>
              連不上、金鑰或額度有問題、回傳格式不符時，會改用下一個來源。全部失敗時保留基本版。
            </small>
          </div>
        )}
        {cfg.ai_mode === 'enabled' && cloudInOrder && (
          <div className="grid">
            {num('monthly_budget_usd', '每月預算（美元，所有雲端來源共用）', 0, 1000000, 0.01)}
          </div>
        )}
        <Switch
          label="入選論文優先嘗試分析全文"
          checked={cfg.fulltext}
          onChange={(fulltext) => edit({ fulltext })}
        />
        {cfg.ai_mode !== 'disabled' && (
          <div>
            <button
              type="button"
              disabled={!!busy || dirty}
              title={dirty ? '請先儲存變更' : '測試摘要'}
              onClick={testChain}
            >
              <FlaskConical />
              測試摘要
            </button>
          </div>
        )}
      </section>
      {cards.map((source) => (
        <SourceCard
          key={source.id}
          source={source}
          rank={order.indexOf(source.id)}
          hasKey={keys.data?.[keyName(source)]}
          savedSource={saved.has(source.id)}
          dirty={dirty}
          update={update}
          toggle={() =>
            order.includes(source.id)
              ? setOrder(order.filter((x) => x !== source.id))
              : setOrder([...order, source.id], source)
          }
          remove={source.kind === 'custom' ? () => remove(source) : undefined}
        />
      ))}
      <div>
        <button type="button" onClick={add}>
          <Plus />
          新增自訂來源
        </button>
      </div>
    </>
  )
}

function SourceCard({
  source,
  rank,
  hasKey,
  savedSource,
  dirty,
  update,
  toggle,
  remove,
}: {
  source: AISource
  rank: number
  hasKey?: boolean
  savedSource: boolean
  dirty: boolean
  update: (s: AISource) => void
  toggle: () => void
  remove?: () => void
}) {
  const { run, busy } = useApp()
  const [models, list] = useState<string[]>([])
  const [key, setKey] = useState('')
  const label = sourceLabel(source)
  const local = isLocal(source)
  const needsKey = source.kind !== 'ollama'
  const edit = (change: Partial<AISource>) => update({ ...source, ...change })
  const listId = 'models-' + source.id
  const configured = !!source.model || !!hasKey || rank >= 0 || source.kind === 'custom'
  function price(
    field: 'input_usd_per_million' | 'output_usd_per_million',
    text: string,
    hint: string,
  ) {
    return (
      <TextField
        type="number"
        label={text}
        hint={hint}
        value={Number.isNaN(source[field]) ? '' : String(source[field])}
        min={0}
        max={1000000}
        step={0.000001}
        set={(v) => edit({ [field]: v === '' ? NaN : Number(v) })}
      />
    )
  }
  return (
    <details className="panel aiSource" open={configured}>
      <summary>
        <span className="aiSourceHead">
          <b>{label}</b>
          <span className="pill">
            {source.kind === 'custom' ? kindHints.custom : kindHints[source.kind]}
          </span>
          {rank >= 0 && <span className="pill green">備援第 {rank + 1} 順位</span>}
          {needsKey && !local && (
            <span className={hasKey ? 'pill green' : 'pill'}>
              {hasKey ? '金鑰已設定' : '尚未設定金鑰'}
            </span>
          )}
        </span>
      </summary>
      <div className="stack">
        {source.kind === 'custom' && (
          <TextField
            label="來源名稱"
            value={source.name}
            placeholder="例如 LM Studio、公司 vLLM、自架 NIM"
            set={(name) => edit({ name })}
          />
        )}
        {(source.kind === 'ollama' || source.kind === 'custom') && (
          <TextField
            label={source.kind === 'ollama' ? 'Ollama 服務網址' : '服務網址（含 /v1）'}
            type="url"
            value={source.base_url}
            placeholder={
              source.kind === 'ollama'
                ? '留空使用 http://127.0.0.1:11434'
                : 'https://api.example.com/v1 或 http://localhost:8000/v1'
            }
            hint={
              source.kind === 'custom'
                ? '本機服務（localhost）可用 HTTP，免填金鑰與單價；其他網址需使用 HTTPS。'
                : undefined
            }
            set={(base_url) => edit({ base_url })}
          />
        )}
        {needsKey && (
          <div className="actions keyRow">
            <TextField
              label={label + ' API Key' + (local ? '（選填）' : '')}
              type="password"
              value={key}
              placeholder={
                hasKey ? '已設定，留空保留' : source.kind === 'nvidia' ? 'nvapi-…' : '尚未設定'
              }
              set={setKey}
            />
            <button
              type="button"
              disabled={!!busy || !key.trim()}
              onClick={() =>
                run('儲存金鑰', async () => {
                  await api('/secrets', 'PUT', { [keyName(source)]: key.trim() })
                  setKey('')
                  return '已儲存 ' + label + ' 金鑰'
                })
              }
            >
              <KeyRound />
              儲存金鑰
            </button>
            {hasKey && (
              <button
                type="button"
                className="text danger"
                disabled={!!busy}
                aria-label={'清除 ' + label + ' 金鑰'}
                onClick={() => {
                  if (!confirm('確定清除「' + label + '」的金鑰？')) return
                  run('清除金鑰', async () => {
                    await api('/secrets', 'PUT', { [keyName(source)]: '' })
                    return '已清除 ' + label + ' 金鑰'
                  })
                }}
              >
                清除金鑰
              </button>
            )}
          </div>
        )}
        <div className="actions keyRow">
          <TextField
            label="模型"
            value={source.model}
            list={listId}
            placeholder={
              source.kind === 'nvidia' ? '例如 meta/llama-3.3-70b-instruct' : '先取得清單或直接輸入'
            }
            set={(model) => edit({ model })}
          />
          <datalist id={listId}>
            {models.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
          <button
            type="button"
            disabled={!!busy || (needsKey && !local && !hasKey)}
            title={needsKey && !local && !hasKey ? '請先儲存金鑰' : undefined}
            onClick={() =>
              run('查詢 ' + label + ' 模型', async () => {
                const names = await api<string[]>('/models', 'POST', source)
                list(names)
                return names.length
                  ? label + '：可在模型欄位選取或搜尋 ' + names.length + ' 個模型'
                  : source.kind === 'ollama'
                    ? '本機尚未安裝模型'
                    : '服務未回傳可用的模型'
              })
            }
          >
            <RefreshCw />
            取得模型清單
          </button>
        </div>
        {!local && (
          <div className="grid">
            {price(
              'input_usd_per_million',
              '輸入單價（美元／百萬 tokens）',
              '送給模型的提示與資料，按供應商的 input 價格填寫',
            )}
            {price(
              'output_usd_per_million',
              '輸出單價（美元／百萬 tokens）',
              '模型產生的回答，按供應商的 output 價格填寫',
            )}
          </div>
        )}
        {!local && (
          <small>
            僅傳送公開資料及已允許分享的專案背景。請依實際費率填寫，單價為零時不會呼叫此來源。
          </small>
        )}
        <div className="between">
          <span className="actions">
            <button type="button" onClick={toggle}>
              <ListPlus />
              {rank >= 0 ? '移出備援順序' : '加入備援順序'}
            </button>
            <button
              type="button"
              disabled={!!busy || dirty || !savedSource || !source.model}
              title={dirty || !savedSource ? '請先儲存變更' : undefined}
              onClick={() => {
                if (!local && !confirm('呼叫「' + label + '」進行測試？會計入使用額度。')) return
                run(
                  '測試 ' + label,
                  async () =>
                    (
                      await api<{ message: string }>(
                        '/test/ai?source=' + encodeURIComponent(source.id),
                        'POST',
                        {},
                      )
                    ).message,
                )
              }}
            >
              <FlaskConical />
              測試此來源
            </button>
          </span>
          {remove && (
            <button type="button" className="text danger" onClick={remove}>
              <Trash2 />
              刪除此來源
            </button>
          )}
        </div>
      </div>
    </details>
  )
}
