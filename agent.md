# 修改前端前先提供 Mockup

凡涉及前端畫面、導覽或操作流程的調整，先提供使用者可以預覽的獨立 Mockup，說明變動範圍並等使用者確認。確認前保留正式前端原樣。原型使用示意資料，不連接真實寫入、下單或同步操作。確認後只實作使用者同意的範圍。

# 用預設設定驗收

日常功能應可直接使用，額外設定只用來啟用選配能力。交付前以未填選配設定的環境測試本次變更，並在重啟後從實際使用入口確認結果。涉及外部資料時，也要測試來源不可用的處理方式和來源標示。驗收不自動消耗模型額度或送出委託。若仍有無法驗證的部分，交付時清楚說明。

# 每次調整後重啟服務

每次完成一批專案調整後，在回覆使用者前主動重啟本機前端、後端與排程服務，包含只改設定或文件的情況。即使開發伺服器已自動重新載入，也要執行重啟。純討論或唯讀檢查無須重啟。

1. 在專案根目錄執行 `docker compose config --quiet`。若變更 Dockerfile、依賴或其他需要重新建置的內容，先執行 `docker compose build backend scheduler frontend`。
2. 執行 `docker compose up -d --wait postgres`，沿用既有資料庫。若有回填、同步或回測正在執行，先確認工作完成，避免中斷。
3. 執行 `docker compose up -d --wait --no-deps --force-recreate backend scheduler frontend`。服務原先已停止時也要啟動。保留既有資料卷與 `data/private`，不得使用 `docker compose down -v`。
4. 執行 `docker compose ps`，確認四個服務都在執行且 PostgreSQL 健康。確認本次啟動的排程日誌包含 `Scheduler started`、`http://127.0.0.1:8000/health` 回傳 `status=ok`，以及 `http://127.0.0.1:5173/` 回傳 HTTP 200。服務初始化期間可短暫重試。
5. 回覆時簡短說明重啟與驗證結果。若失敗，先檢查日誌並嘗試修復。仍無法恢復時，說明受影響的服務與原因。
