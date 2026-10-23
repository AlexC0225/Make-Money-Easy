# 回測背景任務

回測設定頁先預檢，再以 `POST /api/v1/backtest-jobs` 提交。身分、輸入與資料驗證失敗不建立任務；成功回傳 202 與持久化的 UUID。提交時已解析股票池並保存完整實驗快照，背景執行使用其中的行情、成本、策略與成交政策；後來修改市場資料或預設設定不改寫這次研究。

`GET /api/v1/backtest-jobs` 列出自己的任務（limit 預設 20、範圍 1–100），以 `before_id` 傳入上一頁最後一筆任務取得較早頁。排序為提交時間與 UUID，游標同樣檢查擁有者；不存在或屬於別人的游標回傳 404。`GET /api/v1/backtest-jobs/{id}` 查詢單筆。別人的任務一律 404；管理者也沒有例外。回應不含其他成員資訊。三個任務時間均帶 UTC offset，畫面明確換算台灣時間。結果沿用擁有者隔離的回測入口。

`/backtests?job=<id>` 是可重開的任務網址。畫面顯示排隊中、執行中、已完成或失敗，自動更新並連到結果。完成前不捏造百分比或績效；連線失敗保留錯誤與最後資料，不能當成任務成功。任務清單每頁 20 筆，可使用「較早任務／最新任務」翻頁，游標放在網址的 `jobs_before`，重整後仍保持該頁。

## 單次執行模型

此階段只支援**單一 API 程序、一個回測 worker**。預設 `MME_BACKTEST_WORKER_ENABLED=true`，API lifespan 啟動一個背景執行緒；市場排程開關不控制此 worker。不要用多個 Uvicorn workers 或多個啟用 worker 的 API 副本，也不要同時啟動手動 worker。現有 scheduler 程序不啟動回測 worker。

任務狀態依序是 queued → running → succeeded 或 failed。領取採 queued 條件更新，running 先提交；結果與 succeeded 在同一交易提交。執行失敗回滾部分結果，再保存可讀錯誤；不將原始資料庫錯誤放入成員回應。已停用成員的排隊任務執行前會失敗。原策略／引擎版本不可用時明確失敗，不換成現在版本。

正常關閉等待當前執行結束。若程序被強制終止，下一次 worker 啟動會把留下的 running 標示 failed、`worker_interrupted`，保留原快照；queued 任務仍可開始。這不是自動重試：失敗任務不重新排隊。重試、租約及去重由 #19 處理。

若需人工逐筆執行，先以 `MME_BACKTEST_WORKER_ENABLED=false` 重啟 API，確認原 worker 已停止，再執行：

```powershell
python -m app.jobs.backtests --once --recover-interrupted
python -m app.jobs.backtests --once
```

第一個命令在確認原 worker 結束後清理中斷狀態並領取最多一筆排隊任務；後續 `--once` 各處理最多一筆。它們使用同一環境中的資料庫設定。成功啟動命令不代表研究成功，實際結果以任務 API 為準。不要在其他 worker 還活著時使用 `--recover-interrupted`。

既有 `/backtests/run` 與 `/backtests/{id}/rerun` 同步 API 保留相容；歷史頁的「依原快照重跑」仍使用後者。本票將主要設定頁的新提交改為背景任務，沒有刪除舊結果或改寫既有快照。

API 測試以 SQLite／PostgreSQL 真實資料庫、獨立 Python worker 程序驗證提交、行情變動後仍使用原內容、成員隔離、中斷及失敗。瀏覽器使用真實 API／worker，驗證離開、從清單重開、重整與完成結果；不以假的任務狀態取代核心流程。
