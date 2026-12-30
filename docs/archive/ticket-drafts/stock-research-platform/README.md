# 股票建議與可信回測平台：已發布票單對照

日期：2026-10-23。狀態：使用者已核定拆分與 GitHub 目的地，30 張議題已發布並讀回驗證；全部具有 ready-for-agent 標籤及合計 41 條原生阻擋關係。本目錄保留發布對照，後續工作狀態以 GitHub Issues 為準。

GitHub：[AlexC0225/Make-Money-Easy Issues](https://github.com/AlexC0225/Make-Money-Easy/issues)。本地票號 01–30 對應 GitHub #1–#30；[發布紀錄](github-publication.json)保存實際識別與依賴。

來源：[已核定方向的實作規格](../../../design/specs/stock-research-platform.md)、[術語表](../../../reference/glossary.md)與兩份[架構](../../../design/adr/0001-modular-monolith-and-shared-execution.md)[決策](../../../design/adr/0002-shared-market-private-member-context.md)。

## 拆分原則

- 一票一檔，每票提供可展示或可驗證的完整行為，以及對應使用者故事、驗收案例和直接前置票。
- 30 張票涵蓋規格的 52 個使用者故事與 27 個驗收案例；覆蓋關係不表示測試已實作或通過。
- API、資料與畫面必要變動放在同一行為票內；不建立「先完成所有資料庫、再全部 API、最後全部 UI」的水平工作鏈。
- 01 先收斂成本／資金規則；02 增設事件推進並遷移單股；03 遷移投組及剩餘現行入口後才移除重複分支。這些前置重構附著在可驗收行為上，中間版本維持測試通過。
- Schema 變動必須使用版本化遷移；尚無共同機制時由第一張需要的票建立最小基線，後續沿用。同時修改相同區域需要協調整合，但不因此偽造業務依賴。
- 只列真正直接依賴；階段順序是發布與優先安排，不代表每個 A 票都阻擋所有 B 或 C 票。
- 11–14 完成前不開放新增正式成員；15 驗收現有端點的成員邊界。之後新增任務／研究端點仍須在各自票內驗證授權。
- 28–30 是第二階段盤中資料能力，不能把「已有規格」或「已有預檢報告」當成已取得來源權限／預算。

## 編號拆分清單

1. **[01：回測拒絕超出本金與費用的買入](issues/01-affordable-backtests.md)**
   - **Blocked by:** 無。
   - **What it delivers:** 成員以固定股數或資金比例回測時，只能買入可負擔的部位，並能看到未成交原因。

2. **[02：隔日開盤交易與淨值依正確日期呈現](issues/02-causal-next-open-equity.md)**
   - **Blocked by:** 01。
   - **What it delivers:** 成員執行單股隔日開盤回測時，交易只影響成交日以後的淨值，報告包含最後有效日。

3. **[03：單股與投組共用明確的成交政策](issues/03-portfolio-execution-policy.md)**
   - **Blocked by:** 02。
   - **What it delivers:** 成員用相同條件執行單股或單標的投組會得到相同結果，並知道缺價及不同成交時點如何處理。

4. **[04：績效報告正確計入本金並揭露指標狀態](issues/04-honest-performance-report.md)**
   - **Blocked by:** 03。
   - **What it delivers:** 成員看到完整淨值、回撤與交易脈絡，不會把無資料或無虧損解讀為績效零分。

5. **[05：收盤資料未就緒時阻止過期建議](issues/05-daily-data-readiness.md)**
   - **Blocked by:** 無。
   - **What it delivers:** 成員能知道收盤資料是否涵蓋預期交易日，資料不足時看到原因而非貌似最新的可執行訊號。

6. **[06：報價保留真實時間並拒用過期成交價](issues/06-quote-price-age.md)**
   - **Blocked by:** 無。
   - **What it delivers:** 成員看到即時或 fallback 報價時可判斷價格年齡，模擬成交不把舊價當作新價。

7. **[07：模擬交易失敗不留下假成交](issues/07-atomic-paper-orders.md)**
   - **Blocked by:** 06。
   - **What it delivers:** 成員遇到資金、部位或行情驗證失敗時，訂單、成交紀錄及帳本保持一致並呈現拒絕原因。

8. **[08：持倉退出選股池後仍持續監控](issues/08-held-stock-exit-monitoring.md)**
   - **Blocked by:** 05、07。
   - **What it delivers:** 成員的所有持倉持續取得行情與退出評估，不因離開自選股或流動性池而失去監控。

9. **[09：策略設定完整編輯後才儲存](issues/09-automation-settings-draft.md)**
   - **Blocked by:** 無。
   - **What it delivers:** 成員可正常清空、修改及驗證策略設定，不讓逐鍵輸入的中間值變成生效設定。

10. **[10：資料讀取失敗不再顯示零資產](issues/10-truthful-query-states.md)**
   - **Blocked by:** 無。
   - **What it delivers:** 成員能分辨讀取、錯誤、空資料及過期快取，並以一致繁中訊息重試操作。

11. **[11：既有工作區改用可驗證且可撤銷的登入](issues/11-verified-workspace-session.md)**
   - **Blocked by:** 無。
   - **What it delivers:** 既有成員升級後保留帳本，以真正驗證的身分登入，登出後不能靠修改瀏覽器身分繼續操作。

12. **[12：每位成員的自選股與交易資料獨立](issues/12-private-member-portfolio.md)**
   - **Blocked by:** 11。
   - **What it delivers:** 具有兩個測試身分的成員只能讀寫自己的自選股、持倉、資金、交易及執行設定。

13. **[13：個人回測與歷史研究紀錄隔離](issues/13-private-member-research.md)**
   - **Blocked by:** 11。
   - **What it delivers:** 成員只會看到自己的回測，舊資料可確定歸屬才保留在個人列表。

14. **[14：市場股票候選與個人持倉行動分流](issues/14-market-versus-personal-signals.md)**
   - **Blocked by:** 05、12。
   - **What it delivers:** 成員看到相同的一般市場判斷，同時只看見自己的持倉行動；執行結果不遮住策略理由。

15. **[15：管理固定成員並驗證共用部署邊界](issues/15-fixed-member-administration.md)**
   - **Blocked by:** 13、14。
   - **What it delivers:** 管理者能新增、啟用或停用固定成員，所有成員在同一部署中保有個人資料隔離。

16. **[16：回測保存完整快照並可重跑與查找](issues/16-reproducible-backtest-experiments.md)**
   - **Blocked by:** 03、13。
   - **What it delivers:** 成員能開啟歷史回測，看到當時完整設定，複製重跑並辨認版本差異。

17. **[17：回測前揭露暖機與實際資料區間](issues/17-backtest-data-preflight.md)**
   - **Blocked by:** 05、16。
   - **What it delivers:** 成員執行前即知道每檔股票可用期間及資料缺口，結果不以要求區間冒充有效區間。

18. **[18：回測改為可查詢進度的背景任務](issues/18-durable-backtest-jobs.md)**
   - **Blocked by:** 16。
   - **What it delivers:** 成員送出回測後可離開頁面，再透過任務識別查看進度與結果。

19. **[19：回測重試與程序重啟不產生重複結果](issues/19-recoverable-idempotent-jobs.md)**
   - **Blocked by:** 18。
   - **What it delivers:** 成員能重試失敗研究，程序中斷後有清楚的恢復結果，同一提交不產生重複任務。

20. **[20：同步與執行任務顯示真正的完成情況](issues/20-truthful-sync-execution-jobs.md)**
   - **Blocked by:** 05、07、18。
   - **What it delivers:** 成員看到同步與策略任務的實際評估、成交、跳過及失敗數，能辨識部分成功。

21. **[21：股票候選提供證據、範圍與資料時間](issues/21-explainable-stock-candidates.md)**
   - **Blocked by:** 14、16。
   - **What it delivers:** 成員能從候選清單理解評估範圍、入選指標、風險與資料時效，並加入自己的自選股。

22. **[22：候選排序可解釋且可重現](issues/22-deterministic-candidate-ranking.md)**
   - **Blocked by:** 21。
   - **What it delivers:** 成員可先看符合策略條件程度較高的股票，知道排序依據且不把分數當成獲利機率。

23. **[23：股票建議一鍵帶入相同條件的回測](issues/23-candidate-to-backtest.md)**
   - **Blocked by:** 17、18、21。
   - **What it delivers:** 成員從股票候選開啟回測，保留股票、策略版本與參數，完成預檢後查看背景研究結果。

24. **[24：比較回測與相同條件的持有基準](issues/24-comparable-results-and-benchmark.md)**
   - **Blocked by:** 04、17。
   - **What it delivers:** 成員能並排檢查回測及持有基準，了解哪些結果條件一致、哪些不能直接比較。

25. **[25：重複與並行模擬執行不重複扣款](issues/25-idempotent-concurrent-execution.md)**
   - **Blocked by:** 07、12。
   - **What it delivers:** 成員手動重試或排程重複觸發時，同一交易只生效一次，並行買入也不超用資金。

26. **[26：模擬執行採共用政策並依候選順序配置](issues/26-ranked-paper-execution.md)**
   - **Blocked by:** 08、22、25。
   - **What it delivers:** 成員以已驗證的策略執行模擬交易時，先處理持倉退出，再依清楚排序及資金限制配置入場。

27. **[27：收盤與盤中研究分開且揭露能力限制](issues/27-separate-close-and-intraday.md)**
   - **Blocked by:** 06、21。
   - **What it delivers:** 成員可分開查看收盤分析及盤中資訊，在歷史分鐘資料未建立前清楚知道盤中回測不可用。

28. **[28：分鐘資料來源提供可檢查的能力報告](issues/28-minute-data-capability-preflight.md)**
   - **Blocked by:** 27；另有票內列出的來源／授權前置事項。
   - **What it delivers:** 成員或管理者能檢查分鐘資料候選來源的覆蓋與限制，決定是否具備啟用盤中研究的條件。

29. **[29：保存分鐘行情並顯示覆蓋與缺口](issues/29-retained-minute-history.md)**
   - **Blocked by:** 20、28；另有票內列出的來源／授權前置事項。
   - **What it delivers:** 使用已確認資料來源的成員可同步一段分鐘行情，查看保存的覆蓋範圍，並取得可重跑的資料快照。

30. **[30：以分鐘快照執行可重現的盤中回測](issues/30-reproducible-intraday-backtest.md)**
   - **Blocked by:** 17、29。
   - **What it delivers:** 成員能在獨立盤中情境下選擇受支援策略及分鐘資料，執行可重現的歷史驗證並查看結果。

## 可先開始的工作

拆分已核定，沒有票間阻擋的是 **01、05、06、09、10、11**。建議先處理 01 的資金錯誤，再推進 02–04；05／06 的資料時效及 11 的身分基礎可分開規劃。09／10 是可獨立交付的操作改善，不必等整個平台重構。

這些是發布時沒有票間阻擋的議題。開始實作前仍應以 GitHub 的最新狀態與本票外部前置條件為準；本次僅完成拆分與發布。

## 發布／啟用條件

- 正確性基線：01–08 完成相關驗收；09／10 可提早交付。
- 固定成員共用：階段 B 的 11–16、18–20 與 25 完成，並在部署時驗證已落地功能新增的授權邊界。15 可先驗收成員管理能力，正式共用部署仍須通過完整 B 階段；25 的併發保護也是多人交易啟用前的必要條件。
- 可信研究體驗：16–24、26／27 與其前置票完成；不能省略背景任務重啟、個人結果隔離與資料品質提示。
- 盤中歷史回測：28 的來源條件已滿足、29 有合法可用內容、30 通過獨立分鐘資料驗收。A–C 完成不代表 D 已完成。

## 規格覆蓋

### 使用者故事

| 規格故事 | 負責票單 |
| --- | --- |
| US01 | 11 |
| US02 | 12 |
| US03 | 12 |
| US04 | 13 |
| US05 | 14 |
| US06 | 15 |
| US07 | 11、13 |
| US08 | 22 |
| US09 | 21 |
| US10 | 21 |
| US11 | 21 |
| US12 | 22 |
| US13 | 22 |
| US14 | 21 |
| US15 | 21 |
| US16 | 23 |
| US17 | 21 |
| US18 | 14 |
| US19 | 14 |
| US20 | 05 |
| US21 | 06 |
| US22 | 05、20 |
| US23 | 27 |
| US24 | 06、27 |
| US25 | 27 |
| US26 | 28、29、30 |
| US27 | 01 |
| US28 | 03 |
| US29 | 02、30 |
| US30 | 03、30 |
| US31 | 17 |
| US32 | 16 |
| US33 | 16、30 |
| US34 | 04、24 |
| US35 | 04 |
| US36 | 04 |
| US37 | 24 |
| US38 | 24 |
| US39 | 16 |
| US40 | 16 |
| US41 | 18 |
| US42 | 19 |
| US43 | 08、26 |
| US44 | 07 |
| US45 | 25 |
| US46 | 03、26 |
| US47 | 09 |
| US48 | 09 |
| US49 | 10 |
| US50 | 09 |
| US51 | 20 |
| US52 | 10、21 |

### 驗收案例

| 規格案例 | 負責票單 |
| --- | --- |
| T01 | 01 |
| T02 | 01 |
| T03 | 03、26 |
| T04 | 02 |
| T05 | 02、30 |
| T06 | 03、30 |
| T07 | 17 |
| T08 | 04 |
| T09 | 05 |
| T10 | 06 |
| T11 | 08、26 |
| T12 | 07 |
| T13 | 25、26 |
| T14 | 14、21 |
| T15 | 12、13、14、15、18 |
| T16 | 11、15 |
| T17 | 16 |
| T18 | 22 |
| T19 | 23 |
| T20 | 24 |
| T21 | 18、19 |
| T22 | 20 |
| T23 | 09 |
| T24 | 10 |
| T25 | 11、12、13、15 |
| T26 | 27、28 |
| T27 | 28、29、30 |

## 拆分核定與發布狀態

使用者已於 2026-10-23 確認「採用這份拆分與依賴」，不需再次確認同一份粒度或依賴。

使用者已指定 GitHub Issues，追蹤器及已使用標籤分別記錄於 [issue-tracker](../../../agents/issue-tracker.md) 與 [triage-labels](../../../agents/triage-labels.md)，後續發布沿用此設定。

已依前置順序建立 30 張議題，逐一讀回確認 open 狀態、ready-for-agent 標籤及全部原生阻擋邊。來源是本地規格，沒有建立、關閉或修改父議題。應用程式程式碼與使用者資料未因本次發布而改動。

發布工具先嘗試既有 GitHub 連線，因整合權限 403 改用使用者已核准的本機 GitHub 登入與 API 完成；沒有保存憑證。原生依賴操作依據 [GitHub issue dependencies 文件](https://docs.github.com/en/rest/issues/issue-dependencies)。
