# REST API 與 MCP 交接

Base URL 為 `http://127.0.0.1:8765/api/v1`。可讀取 [OpenAPI JSON](http://127.0.0.1:8765/openapi.json) 或 [互動文件](http://127.0.0.1:8765/docs)。此 API 適用於可信任的本機單人環境，沒有對外帳號驗證。前端與 API 共用來源。純 HTTP 客戶端僅在呼叫 `POST /shutdown` 時必須傳入同源的 `Origin`。

## 可直接測試的查詢

```powershell
$base = 'http://127.0.0.1:8765/api/v1'
Invoke-RestMethod "$base/status"
Invoke-RestMethod "$base/topics"
$items = Invoke-RestMethod "$base/items?kind=paper&q=tracking&size=5"
$items.items | Select-Object id,title,summary,reason
if ($items.total) {
    $id = $items.items[0].id
    Invoke-RestMethod "$base/items/$id"
}
```

日期參數以台灣日曆解讀，`start`、`end` 都包含該日。時間戳以 ISO 8601 回傳。正式週報的 `end` 是下一期的起點，與搜尋表單的結束日期語意不同。

| 方法與路徑 | 用途和參數 |
|---|---|
| `GET /status` | 項目數、已收藏、待讀、未讀、啟用來源數、上次同步與下次截止、忙碌狀態 |
| `GET /health` | 本機啟動器以 `service` 和 `instance` 核對服務及專案。回應不含原始資料夾路徑 |
| `GET /startup` | 讀取本次內建排程與目前 Windows 帳號的登入自啟狀態 |
| `PUT /startup` | 每次僅接受 `{"resident":true}` 或 `{"enabled":true}` 其中一種，以布林值開關目前排程或登入自啟 |
| `DELETE /startup` | 移除目前帳號已啟用或停用的登入捷徑。保留桌面捷徑、執行中的後端與資料 |
| `POST /shutdown` | 本機使用者確認後，結束當前 Pulsar 伺服器及內建排程，保留 Windows 登入設定 |
| `GET /items` | `q` 空白分隔的詞採 AND，最多 12 詞。`kind` 接受 news、paper、repo、discovery。另有 `topic` 主題名稱、`start`、`end`、`saved`、`later`、`read`、`page` 從 1 起、`size` 1 至 100 |
| `GET /items/{id}` | 目前最新事件、可追溯連結、命中理由與 `events` 版本紀錄。可使用本機翻譯並保存譯文，無雲端呼叫。`writable` 表示可再由模型撰寫解讀 |
| `POST /items/{id}/brief` | 由模型撰寫這一則的完整解讀並保存。已有解讀、未啟用 AI 或 X 貼文時直接回傳現有內容，失敗時附 `error` 且不保存 |
| `GET /cleanup`、`POST /cleanup` | 查詢可清理的則數與上次時間，或立即清理 |
| `GET /inbox`、`POST /inbox` | Discord 讀取狀態，或立即讀取表符與訊息 |
| `PUT /items/{id}/feedback` | 部分更新。`saved`、`later`、`read` 為布林，`note` 為私人筆記。`rating` 接受 useful、irrelevant、duplicate、missed 或空字串 |
| `GET /digests`、`GET /digests/latest`、`GET /digests/{id}` | 清單依截止與版本倒序。最新一期可能為 `null`。單期附結構化 `items` 和 `markdown` |
| `POST /reports` | 以 `{}` 預覽近七天，亦可指定 `start`、`end`、`topic`。回應 `id=0`、`version=0`。只使用本機已收錄的項目，可消耗模型額度 |
| `POST /publish` | 使用最近已截止時段，`{"regenerate":true}` 額外建立版本。未要求重製時傳回既有版本 |
| `GET /misses`、`POST /misses` | 外部漏報清單。新增傳入 `url`、`note` |
| `GET /topics`、`/sources`、`/projects` | 各自回傳陣列。用 `POST` 新增，`PUT /集合/{id}` 部分更新，`DELETE /集合/{id}` 刪除 |
| `POST /sync` | `{}` 同步啟用來源，`{"source_id":5}` 指定一個來源。回應 `success` 成功來源數、`failures` 失敗來源名稱、`count` 新增事件數。請給足同步時間 |
| `POST /sources/{id}/test` | 測試下載與解析，回傳 `count`。不寫事件，但 X 仍有讀取費用 |
| `GET /settings`、`PUT /settings` | 讀取或部分更新全域設定，`weekday` 為 0 至 6，星期一為 0 |
| `POST /backup` | 建立資料庫備份 |
| `GET /usage`、`POST /models` | 當月模型呼叫量與費用；`POST /models` 以一張來源卡片的內容（`id`、`kind`、`base_url`，可尚未儲存）列出可用模型，使用已儲存的金鑰，不計費 |
| `GET /secrets`、`PUT /secrets` | 只回傳布林狀態。寫入名稱和值的映射，空字串停用指定值。禁止將此端點暴露給 Agent |
| `GET /deliveries` | 最近 100 筆寄送狀態與錯誤 |
| `POST /test/{ai或discord}` | 立即測試，會發起真實的模型請求或通知，請確認對象及費用。`/test/ai` 依備援順序測試，加上 `?source=<來源代號>` 只測單一來源 |
| `POST /digests/{id}/send/discord` | 確認後送出已歸檔的週報。呼叫前核對設定中的頻道，伺服器按管道及截止時間防重 |

### 後端常駐與登入自啟

`/startup` 的三種操作成功時均回傳以下欄位。這個介面會改變本機啟動行為，僅供使用者操作，請勿提供給 Agent。

| 欄位 | 語意 |
|---|---|
| `resident` | 目前伺服器的內建排程是否啟用。開啟時立即檢查到期工作，可能補刊、計費或對外通知。關閉會讓進行中的工作完成並保留網頁。下次啟動依啟動參數決定 |
| `can_shutdown` | 當前後端是否提供關閉操作。容器、未提供退出函式的 ASGI 主機及正在關閉的服務回傳 `false`。支援此操作的服務仍會在執行前檢查是否忙碌 |
| `supported` | 能否在這個環境管理 Windows 登入捷徑。即使不支援，仍可調整 `resident` |
| `installed` | 登入捷徑是否已建立，包含已停用但保留的捷徑 |
| `enabled` | 目前帳號下次登入時是否自動啟動。`true` 可新增或恢復捷徑，`false` 停用並保留。兩者均不會啟停目前的伺服器 |
| `detail` | 供介面顯示的狀態說明，無補充資訊時為空字串 |

兩個開關需分開操作。輸入僅接受對應的布林欄位，不可指定命令、執行檔或檔案位置。一般設定不包含這兩項狀態。命令列操作和桌面捷徑見 [README](../使用指南/常駐與排程.md)。

### 關閉本機服務

`POST /shutdown` 僅接受本機回環連線、與服務同源的 `Origin`、`Content-Type: application/json` 及 `{"confirm":true}`。無法指定程序編號或其他命令。此操作僅供使用者確認後執行，請勿開放給 Agent。

- `202` 表示服務已接受關閉要求。伺服器停止接收新寫入，完成既有請求後退出。此時尚無法保證程序已結束。
- `403` 表示來源、連線或執行環境不允許操作。`422` 表示缺少有效確認或有額外欄位。
- `409` 表示已有工作、寫入或關閉程序進行中。若有工作在執行，請等工作完成再試，系統不會自動重送關閉要求。

### 查無結果範例

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "size": 20,
  "scope": "僅搜尋已蒐集的資料"
}
```

### 新增主題範例

```json
{
  "name": "影片事件定位",
  "description": "如何找出影片中事件發生的時間點？",
  "keywords": ["action spotting", "temporal localization"],
  "related": ["event detection"],
  "preferences": ["open source"],
  "exclude": ["audio only"],
  "required": [],
  "priority": 4,
  "enabled": true
}
```

### 搜尋結果節錄

以下是合成資料。進過週報的項目另有 `why`，是模型寫的一句「有趣在哪」，可能是空字串。完整欄位另有 `event_id`、`meta`、`tags`、`details`、`feedback` 等，型別對照見 [domain.ts](../../web/src/domain.ts)。

```json
{
  "id": 1,
  "kind": "paper",
  "title": "Object tracking",
  "summary": "論文涉及物件追蹤。實驗條件與成果仍須參閱原文。",
  "published": "2026-12-15T05:00:00+00:00",
  "url": "https://example.org/paper",
  "links": [],
  "topics": ["電腦視覺"],
  "reason": "屬於你追蹤的「電腦視覺」，提到 object tracking。",
  "score": 11
}
```

## 失敗處理與 Agent 分工

- 403 表示瀏覽器跨來源操作受阻，404 表示記錄不存在，409 表示工作衝突或名稱重複，422 表示輸入、來源或整合設定有問題。查看 `detail`。同步有個別來源失敗時仍會傳回 200 和缺漏清單。週報的 `status` 為 `ok`、`partial`、`failed` 或 `empty`。
- MCP 建議先只提供 `get_weekly_digest`、`search_items`、`get_item` 和 `list_topics`。回傳前選取必要欄位，特別留意 `feedback.note`。將搜尋不到解讀為「本機尚未收錄」。回覆推薦理由時，若使用者指定某一期，請讀取該期快照。
- 手動控制 `add_interest`、`submit_feedback` 以及可能計費的 `generate_report`。不要對通知、憑證提供無限制轉送。計費查詢和寄送逾時後先查紀錄，避免重複執行。
- `tests/test_core.py` 與 `tests/test_reading.py` 提供可離線重現的資料、日期邊界與請求範例。
