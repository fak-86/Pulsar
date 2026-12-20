# Pulsar ｜ 個人情報系統

Pulsar 取名自脈衝星。它規律傳來的訊號，呼應這套個人情報系統每天追蹤、每週匯報的節奏。

Pulsar 依你的興趣篩選 AI 技術消息、arXiv 論文與 GitHub 開源專案，每週整理成最多十則的繁體中文週報。你可以在本機網頁搜尋、收藏和回顧歷期內容，也能透過 Gmail 或 Discord 接收週報。

## Windows 快速啟動

### 第一次安裝或依賴更新

先安裝 [uv](https://docs.astral.sh/uv/) 和 [Node.js](https://nodejs.org/)（建議 22.12 以上或 24 LTS）。把專案放在日後要使用的資料夾，在含有 `scripts` 和 `pyproject.toml` 的專案根目錄開啟 PowerShell，執行一行指令。

```powershell
.\scripts\start.ps1 -Setup
```

安裝程式會依序完成以下工作。

1. 使用 Python 3.12，依 `uv.lock` 和 `web/package-lock.json` 還原依賴，安裝離線英中翻譯模型並建置網頁。
2. 首次安裝時，在目前 Windows 帳號的桌面建立 **Pulsar** 捷徑。**Windows 登入時自動啟動預設關閉**。
3. 在背景啟動後端與內建排程，等服務就緒後用預設瀏覽器開啟[情報總覽](http://127.0.0.1:8765/)。看到「Pulsar 已就緒」後即可關閉 PowerShell。

**日後使用**　雙擊桌面上的 Pulsar 即可。若後端已在執行，會沿用同一個服務。關掉瀏覽器後，後端和已開啟的排程仍會運作。要結束整個程式，請到[系統設定](http://127.0.0.1:8765/#settings/rules) 按「[關閉 Pulsar](#停止服務)」。若希望登入時自動在背景啟動，請另行開啟[登入自啟](#後端常駐與登入自動啟動)。

**更新版本**　先等工作完成並[停止服務](#停止服務)，在原位置更新專案檔案，再執行同一行 `.\scripts\start.ps1 -Setup`。更新會保留登入自啟設定，沿用既有桌面捷徑。首次設定完成後，即使自行刪除了捷徑，後續更新也不會補建。要恢復捷徑可執行 `.\scripts\startup.ps1 desktop`。

### 安裝選項

- 若想先檢查來源與預算，可用 `.\scripts\start.ps1 -Setup -NoSchedule`。這次新啟動的後端會暫停排程，仍會建立捷徑並開啟網頁。之後可從網頁開啟排程。已在執行的服務會沿用原狀。第一次同步時，GitHub Search 會使用啟用主題的部分英文搜尋詞。
- `-Setup -SkipTranslator` 可跳過約 71 MB 的翻譯模型。下載失敗時仍可用中文主題與已知欄位閱讀。
- 若使用 `PULSAR_DATA` 指定其他資料目錄，腳本會在前景執行，請自行開啟[網頁](http://127.0.0.1:8765/)。此模式不建立捷徑。

若 PowerShell 執行原則不允許載入腳本，使用預設資料目錄時，可依序執行以下指令，無須變更系統設定。

```powershell
uv sync --frozen --python 3.12
.\.venv\Scripts\python.exe -X utf8 -m pids install-translator
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe -X utf8 -m pids.startup setup
```

## 第一次閱讀

1. 在「追蹤主題」檢查 AI Agent、電腦視覺、Physical AI、開源工具。電腦視覺另偏好 Physical AI。可自行增修搜尋詞、必要詞、排除詞及專案背景。
2. 到「來源管理」確認 13 個預設來源的最後成功時間。包括 OpenAI、Anthropic、Google DeepMind、Meta AI、Microsoft Research、Hugging Face、Qwen、Mistral AI、arXiv、GitHub Search、GitHub Releases、Show HN 和 GitHub 近期熱門。詳見[來源手冊](docs/來源.md)。
3. 在「來源管理 → arXiv → 編輯」查看六個預設分類。機器人學（`cs.RO`）用來補足 Physical AI 論文。搜尋時可用 Physical AI 主題篩選，或直接搜尋 `cs.RO` 查看機器人學候選。
4. 有資料後按「預覽週報」查看近七天的結果。**預覽不寄送、不推進截止時間**。正式週報依台灣時間結算，初次使用時最近已截止的一期可能僅涵蓋部分資料。
5. 看完可收藏、加入稍後試用、留下筆記或評價。`Ctrl+K` 搜尋資料庫，未刊登項目也能找回。操作細節見[介面手冊](docs/介面.md)。

### 中文閱讀與選配整合

| 功能 | 預設與開啟方式 |
|---|---|
| 繁體中文 | 清單先提供中文主題說明。閱讀詳情、產生週報時，使用本機翻譯節錄或已完成的摘要。保留英文原題和技術名詞。翻譯與原文可能有落差，引用前請查閱連結。 |
| 生成式摘要 | 預設停用。到「系統設定 → AI 摘要」選擇 Ollama、OpenAI、Anthropic、Gemini 或自訂相容服務。雲端需要模型單價與月預算。Mock 僅用於流程驗證。 |
| X 專家分享 | 選配，未指定任何帳號。到「系統設定 → 連線與金鑰」輸入 `X_BEARER_TOKEN`，再於來源管理新增 `https://x.com/帳號`。逐一啟用後才會查詢。**測試、手動同步與排程均可能收費**，不計入摘要預算。保留原貼連結、命中詞與相關來源，詳見[使用限制](docs/來源.md)。 |
| Gmail、Discord Bot | 兩者預設關閉。設定收件人或頻道與金鑰，再由本人測試。手動發送或測試會真的寄出。可分開啟用排程通知。 |

Windows 網頁輸入的金鑰由 DPAPI 保護。也可參照 [.env.example](.env.example) 自行建立明文 `.env`。不要提交金鑰、`data/`、設定匯出檔或個人筆記。啟用前請讀[模型、費用與通知](docs/整合.md)。

## 自動排程

### 後端常駐與登入自動啟動

到[系統設定](http://127.0.0.1:8765/#settings/rules) →「排程與排序」→「後端常駐模式」，可以結束程式、調整本次排程，或設定下次登入是否啟動。操作確認後立即生效，無須再按一般設定的「儲存」。

| 想做的事 | 網頁操作 | 生效範圍 |
|---|---|---|
| 現在結束整個程式 | 按「關閉 Pulsar」並確認 | 後端程序退出，所有分頁的網頁服務、API 與排程一起停止。保留下次登入的啟動設定 |
| 暫停自動同步、出刊及排程通知 | 關閉「本次執行的內建排程」 | 保留網頁、API 與手動操作，已開始的工作會跑完 |
| 恢復自動作業 | 開啟「本次執行的內建排程」 | 立即檢查是否有到期工作，可能補刊及發送通知 |
| 啟用或恢復登入自啟 | 開啟「Windows 登入時自動啟動」 | 下次以目前帳號登入時，背景啟動後端和內建排程 |
| 停用登入自啟 | 關閉「Windows 登入時自動啟動」 | 保留登入捷徑供日後恢復，下次登入時不會啟動 |
| 移除登入自啟 | 按「移除自動啟動」並確認 | 刪除已啟用或停用的登入捷徑，桌面捷徑、資料和金鑰都保留 |

**暫停本次排程只影響目前程序。** 登入或桌面捷徑啟動新後端時，預設開啟內建排程。若只想手動操作，可用 `.\scripts\start.ps1 -NoSchedule` 在前景啟動。若曾從 PowerShell 調整登入自啟，回到網頁按「重新讀取狀態」即可確認。

### 指令速查

在專案根目錄執行。每列都是獨立指令。Windows 捷徑功能適用於目前使用者、預設資料目錄 `data/` 和連接埠 `8765`。

| 目的 | 指令 |
|---|---|
| 查看登入自啟設定 | `.\scripts\startup.ps1 status` |
| 啟用或恢復登入自啟 | `.\scripts\startup.ps1 enable` |
| 停用登入自啟 | `.\scripts\startup.ps1 disable` |
| 移除登入自啟 | `.\scripts\startup.ps1 remove` |
| 首次安裝或更新，啟動背景服務並開啟網頁 | `.\scripts\start.ps1 -Setup` |
| 建立桌面捷徑 | `.\scripts\startup.ps1 desktop` |
| 移除桌面捷徑 | `.\scripts\startup.ps1 remove-desktop` |
| 立即啟動並開啟網頁 | `.\scripts\startup.ps1 open` |
| 已安裝時，在前景啟動後端與內建排程 | `.\scripts\start.ps1` |
| 已安裝時，在前景啟動並暫停內建排程 | `.\scripts\start.ps1 -NoSchedule` |
| 停止背景後端 | `.\scripts\stop.ps1` |

登入自啟和桌面各有自己的 `Pulsar.lnk`。停用登入自啟會將登入捷徑從目前帳號的 `shell:startup` 移到 `%APPDATA%\Pulsar`。重新啟用會移回原位。移除登入自啟可刪除這份已啟用或已停用的捷徑。

若 PowerShell 執行原則不允許載入 `startup.ps1`，可把此腳本的指令換成 `.\.venv\Scripts\python.exe -X utf8 -m pids.startup` 並保留最後的動作名稱，例如 `.\.venv\Scripts\python.exe -X utf8 -m pids.startup status`。

### 停止服務

1. 先儲存各分頁的變更。到[系統設定 → 排程與排序](http://127.0.0.1:8765/#settings/rules)，找到「後端常駐模式」。
2. 若希望 Pulsar **一直關閉到你手動開啟**，先確認「Windows 登入時自動啟動」已關閉。若保留開啟，下次登入 Windows 時會重新啟動。
3. 按「**關閉 Pulsar**」並確認。同步、出刊或儲存進行中時，請等工作完成再試。關閉後，這個後端不再於背景執行。
4. 看到「Pulsar 已離線」就可以關掉分頁。要再使用，雙擊桌面的 **Pulsar** 捷徑。舊分頁可在服務啟動後按「重新連線」。

若網頁顯示「尚未確認 Pulsar 已關閉」，可按「重新連線」檢查。也可在專案根目錄執行 `.\scripts\stop.ps1`。腳本會核對專案與資料目錄，再透過相同流程關閉後端。若有工作進行中，請稍後重試。用 `start.ps1` 在前景啟動時，亦可等工作完成後在該視窗按 `Ctrl+C`。Docker 版本請用 `docker compose stop pulsar`。

### 同步與出刊時間

- 內建排程啟用時約每 30 秒檢查一次，工作到期才執行。預設台灣時間每天 09:00 同步，週日 20:00 再同步、結算並歸檔。Gmail 和 Discord 預設關閉。
- 要準時蒐集及送出週報，需電腦開機、清醒、連網、使用者已登入且後端正在執行。鎖定畫面或關閉螢幕仍可運作。程式不會喚醒睡眠或休眠中的電腦。
- 初次自動執行會回查七天，等待下一期截止。日後若錯過出刊，恢復時會依序補刊並依設定通知。來源保留期限和取樣上限可能造成缺漏。若使用付費模型或 X，恢復前可先檢查預算。使用 Ollama 時，推論主機需在產生摘要時可用。

### 調整一般設定

| 想調整的內容 | 網頁位置 |
|---|---|
| 每日同步、每週出刊日、週報截止時間、評分權重 | 系統設定 → 排程與排序 |
| 個別來源的同步間隔、啟用或停用 | 來源管理 → 編輯 → 同步間隔（小時）或啟用來源 |
| 興趣、關鍵字和偏好 | 追蹤主題 → 編輯 |
| 摘要模型、單價和預算 | 系統設定 → AI 摘要 |
| API Key 及連線資料 | 系統設定 → 連線與金鑰 |
| Gmail、Discord 自動寄送或推送 | 系統設定 → 通知 |

上述一般設定按「儲存」後，排程會在下一次檢查時讀取。若新截止時間已過且晚於上次結算，下一次檢查可能立即出刊。

### 檢查與排除問題

- **登入後沒有跳出網頁**　登入時只在背景啟動。先用瀏覽器開啟[情報總覽](http://127.0.0.1:8765/)，再到「系統設定」確認兩個開關。若網頁無回應，執行 `.\scripts\startup.ps1 status`，並按 `Win+R` 輸入 `shell:startup` 查看目前帳號的登入捷徑。請一併確認 [Windows 啟動應用程式設定](https://support.microsoft.com/en-us/windows/experience/startup-boot/configure-startup-applications-in-windows)未停用 Pulsar。
- **無法啟動**　確認已完成首次安裝。可用 `Get-NetTCPConnection -LocalPort 8765 -State Listen` 查詢占用連接埠的程序。若另一個專案占用了 8765，捷徑會停止啟動，請先核對該程序的身分。
- **同名捷徑衝突**　若桌面已有其他專案的 `Pulsar.lnk`，安裝程式會保留原檔、顯示警告並繼續嘗試啟動服務。請檢查捷徑內容，確認用途後手動更名或移走，再執行 `.\scripts\startup.ps1 desktop`。
- **沒有收到週報**　確認內建排程和通知開關，在「來源管理」檢查各來源的最後成功時間及錯誤。用 `Get-Content -LiteralPath .\data\pulsar.log -Tail 30` 檢查最近紀錄。
- **準備搬移專案**　先移除登入及桌面捷徑並停止伺服器。搬移後在新位置執行 `.\scripts\start.ps1 -Setup`，確認新捷徑可用後再依需要啟用登入自啟。若另設 `PULSAR_DATA` 或使用其他連接埠，請用前景命令啟動。

若電腦經常關機，又希望週報準時送達，可在另一台常開主機或支援 Docker 的 NAS 使用下方 Compose 設定。請選一台主機負責出刊，避免兩份資料庫各自送出週報。

## CLI

下表指令接在 `.\.venv\Scripts\python.exe -X utf8 -m pids` 後方，也可用 `uv run --frozen python -m pids`。

| 子命令 | 效果 |
|---|---|
| `init` | 建立或更新資料庫 |
| `sync` | 立即同步所有啟用來源，包含已啟用的 X |
| `preview` | 將近七天預覽輸出至終端機，可能使用已設定的付費模型 |
| `publish`、`publish --regenerate` | 依現有資料歸檔最近已截止的一期，或另建版本。手動出刊不自動通知 |
| `backup` | 使用 SQLite 備份並檢查完整性 |
| `export data/profile.json` | 匯出一般設定、主題、專案與來源，不含金鑰 |
| `import data/profile.json` | 備份後整批替換設定。請先確認檔案可信、寄件對象、X 來源與付費開關 |
| `install-translator` | 取得並校驗離線英中模型 |
| `serve` | 在前景啟動本機 API、網頁和內建排程 |
| `serve --no-schedule --port 8765` | 啟動本機 API 和網頁，先暫停內建排程 |

## Docker

```powershell
docker compose up -d --build
docker compose exec pulsar .venv/bin/python -m pids install-translator
docker compose logs --tail 50 pulsar
docker compose down
```

Compose 僅將主機的 `127.0.0.1:8765` 轉送到容器，使用獨立的 `pulsar` 具名磁碟區。容器內的金鑰以 Linux 私有檔案儲存。Windows 既有資料不會自動搬入，請參考備份與交接。若本機服務已啟動，請先停止，避免搶占同一埠。未實作多使用者驗證，請勿公開到網際網路。

## 開發、測試與交接

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check pids tests
.\.venv\Scripts\python.exe -m ruff format --check pids tests
npm.cmd --prefix web run format:check
npm.cmd --prefix web test
npm.cmd --prefix web run build
```

開發時後端用 `serve --no-schedule`，第二個終端機執行 `npm.cmd --prefix web run dev`。Vite 透過同源代理連到 8765。正式版由 FastAPI 直接提供 `web/dist`。

- [系統架構與設計決策](ARCHITECTURE.md)
- [REST API 與未來 MCP 交接](docs/API.md) · [本機 OpenAPI](http://127.0.0.1:8765/docs)
