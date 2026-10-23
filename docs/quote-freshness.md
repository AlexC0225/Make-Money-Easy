# 報價時間與模擬成交時效

#6 使用 `paper_quote_age_v1` 政策。`MME_QUOTE_MAX_AGE_SECONDS` 預設 120 秒，可設 1–3600 秒；這是本系統的模擬成交限制，不是供應商即時性或成交保證。價格必須為有效正數，來源時間可驗證、不晚於檢查時間，且年齡不超過門檻。近期快取也受相同檢查；未知、未來或過期時間均拒絕成交。

- `price_as_of`：目前所顯示價格所屬的來源快照時間；`quote_time` 保留為此欄位的相容別名。
- `observed_at`：本系統實際取得這份來源回應的時間。讀取記憶體快取不更新它。
- `snapshot_time`：最近回應的來源快照時間，可與 fallback 價格所屬時間不同。
- `price_time_basis`：`source_snapshot_timestamp` 表示來源快照時間證據；不宣稱是每筆成交的精確事件時間。
- `freshness_checked_at`、`price_age_seconds`、`freshness_status`、`is_stale`、`executable`：此次檢查結果。`executable` 只代表報價時效通過，仍須通過其他交易條件。

已檢查安裝的 twstock 實作：`timestamp` 來自來源 `tlong`，`info.time` 則由伺服器本地時區格式化。因此只接受有效 Unix timestamp，轉 UTC 後保存；不將無時區文字、缺失時間或解析失敗替換成現在。來源無成交價時可沿用先前價格，但價格時間與來源依據也一起沿用。

API 每次讀取快取重新計算時效，成交入口再次驗證。拒絕結果保存當次報價與政策，成功訂單也保存相同證據，可透過交易列表 `quote_evidence` 查閱。策略執行 snapshot 保留政策與證據；舊紀錄沒有證據時為 null，不倒推歷史可信度。成交政策識別更新為 `paper_current_quote_v2`，仍明確揭露其與日線開盤回測的時點差異。

行情畫面以台灣時間呈現價格與取得時間，顯示來源與價格年齡。暫停刷新仍以經過時間更新過期狀態；真正成交以後端重新檢查為準。這些規則不將快照價當成撮合深度或可成交數量證明。成交窗口與回測一致性另由 #26／#27 處理。

遷移 0004／0005 增加 nullable JSON 證據，0006 允許未知報價時間。SQLite 在遷移交易內重建報價子表並複製所有反射欄位、資料與索引；PostgreSQL 使用 DROP NOT NULL。SQLite 舊資料與新未知時間寫入已測試，PostgreSQL 尚未實跑。
