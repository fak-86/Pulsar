# Docker 部署

適合放在常開的主機或 NAS，讓週報在你的電腦關機時也能準時產生。Docker 版本沒有 Windows 捷徑與登入自啟，生命週期交給 Compose 管理。

## 啟動與停止

```powershell
docker compose up -d --build
docker compose exec pulsar .venv/bin/python -m pids install-translator
docker compose logs --tail 50 pulsar
docker compose down
```

Compose 僅將主機的 `127.0.0.1:8765` 轉送到容器，使用獨立的 `pulsar` 具名磁碟區。容器內的金鑰以 Linux 私有檔案儲存。Windows 既有資料不會自動搬入，請參考[備份與還原](備份與還原.md)。若本機服務已啟動，請先停止，避免搶占同一埠。未實作多使用者驗證，請勿公開到網際網路。

停止但保留容器：`docker compose stop pulsar`。

## 從 Windows 搬入既有資料

需要在容器使用時，先停止 Compose 服務，將備份複製到具名磁碟區的 `/app/data/pulsar.sqlite3`，確保容器帳號 UID 10001 可讀寫，再啟動。

容器不會讀取原 Windows 帳號的 DPAPI 檔，搬入後請在網頁重新設定金鑰。完整步驟見[備份與還原](備份與還原.md)。

## 連到主機上的 Ollama

Compose 已將 `host.docker.internal` 指向主機。在「系統設定」把 Ollama 位址設為 `http://host.docker.internal:11434` 即可使用主機上的模型。
