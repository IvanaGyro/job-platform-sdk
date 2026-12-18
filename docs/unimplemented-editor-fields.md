# 尚未實作的履歷編輯欄位／操作：Agent 主線待辦

> 盤點日期：2026-11-21；來源為本 Repository 的 104 source-mapped writers、既有真實 104 GET 的**欄位名稱**，以及 [104 editor coverage](tw104-editor-coverage.md)。這是**已知缺口**，不保證涵蓋新版網站所有 UI 控制。
>
> **定義：** 此清單只列**缺少可執行的安全寫入功能／特定未支援的欄位變更模式**。已經有 SDK writer、但只經過合成測試或尚未經過真實 104 測試的欄位，一律**不列入**。只會讀取、離線規劃請求，**不等於有實際寫入實作**。
>
> **進度標準：** 新增「真實可用欄位覆蓋率」必須在使用者授權的真實 104 網站，完成適用的 CREATE／READ／UPDATE／READ／DELETE／READ，獨立 GET 確認且**精確還原原狀**。對只適用 UPDATE 的欄位，要求修改／讀回／還原，不可硬湊 CRUD。**本地測試數量、GitHub CI、原始碼觀察、合成 Mock、離線計畫都不算此項進度。**

## 本輪起點與跳過範圍（使用者指定，2026-11-21；更新於 2026-12-14）

**從 P0-07 開始，依序往 P0-08、P0-09 ……前進。P0-01～P0-06 暫不處理。**
這是優先順序調整，不表示前六項已完成，也不得擅自回去實作。

- **P0-07（證照關聯／解除）已於 2026-12-14 通過真實 104 網站驗證：** 改用官方 PDA BFF REST 端點（`GET /api/certifications`、`PUT /api/user-resumes/{vno}/certifications`、`DELETE /api/user-resumes/{vno}/certifications/{id}`），支援真實 UUID 證照 ID 與空區塊／`sidebar` 切換，已於授權測試履歷完成關聯、獨立 GET 讀回、解除與精確還原。
- **P0-08（`language.formData.languages.foreign[].certificate`）已於 2026-12-14 確認由 104 官方前端下線：** 檢視線上 `language-editor` 與 Vuex `96e2` 確認載入時會透過 `handleCertificate` 移除 `foreign[].certificate`，`postData` 不再送出證照欄位，UI 引導改至 `#form-component-certificate`（即 P0-07）。此項由 P0-07 取代，不臆造無效 writer。
- **P0-09（`project.formData.projects[].img` 圖片／影片連結／清除）與 P0-09b（S3 實體影片上傳 `type=2`）已於 2026-12-14～15 全部通過真實 104 網站驗證：** 已實作並於授權測試履歷以雙獨立 HTTP session 通過 PNG 圖片（`type=1`）、S3 實體影片（`type=2`，經 `POST /profile/ajax/uploadSignature` 與 `POST https://ori.doc.104.com.tw/`）、影片連結（`type=3`）、純文字 UPDATE 保留既有圖片／影片／連結、清除媒體（`type=0`）、DELETE 及精確還原（`project.formData == {}` 與 `sidebar` 一致）。
- **P0-10（CUSTOM `IMAGE=4`／`MAGAZINE=5`）已於 2026-12-14 通過真實 104 網站驗證：** 新增 `custom_rich_records.py` 與 `mutate_custom_rich()`，並修正 `verify_optional_block_sidebar_transition()` 支援 `custom1..6` 動態區塊增刪。已於授權測試履歷以雙獨立 HTTP session 通過 `IMAGE=4`（1 圖 CREATE → 保留圖 1 並新增圖 2 UPDATE → DELETE 精確還原）與 `MAGAZINE=5`（雙內容區塊圖片 + 影片連結 CREATE → 自動保留圖片與清除媒體 UPDATE → DELETE 精確還原）。
- **P0-11（CUSTOM `CLASSIC=1`／`BANNER=2` 媒體欄位與跨版型轉換）已於 2026-12-15 通過真實 104 網站驗證：** 擴充 `custom_rich_records.py` 與 `mutate_custom_rich()` 統一支援全部 5 種版型（`1..5`）之圖片／影片連結／清除／保留，以及既有 slot 的跨版型轉換（轉換時驗證 live `optionsCustomTheme` 並要求明確提供目標版型內容）。已於授權測試履歷以雙獨立 HTTP session 通過 `CLASSIC=1` 圖片 CREATE → 保留圖片 UPDATE → 跨版型轉 `BANNER=2` 影片連結 → 清除媒體 → 依序跨版型轉 `TEXT=3` → `IMAGE=4` → `MAGAZINE=5` → DELETE 精確還原。
- **P0-12（`portfolio.formData.portfolios[]` 既有項目 UPDATE）已於 2026-12-15 確認 104 官方無此端點與 UI 流程：** 檢視線上 `app.js` 模組 `44aa`（PORTFOLIO Vuex）與 `a461`（`portfolio-editor`），僅提供 `CREATE`／`INSERT`（`POST /profile/ajax/resumeByBlock/portfolio`）、`DELETE` 與 `SORT`（`PUT /profile/ajax/swapRecordBySort`），無任何 `UPDATE` action、無既有項目編輯 UI、亦無 `PUT /profile/ajax/resumeByBlock/portfolio` 呼叫（實測送出 `PUT` 回傳 HTTP 400 `code: 31002`）。依規則不得以刪除重建冒充 UPDATE。
- **P0-13（PORTFOLIO 暫存上傳檔清理／轉檔取消）已於 2026-12-15 確認 104 官方無後端取消／清理端點：** 檢視線上 `app.js` 模組 `44aa` 與 `a461`，轉檔僅有 `POST /profile/ajax/convertPreviewThumbnail` 與 `GET /profile/ajax/convertStatus?fileId=...`；使用者於編輯器取消時（`prev()`）僅在前端執行 `clearInterval`，無任何後端取消或暫存檔刪除 API（亦實測確認舊路徑 `/api/resumes/files/convert-status` 已回傳 HTTP 404，現行路由為 `/profile/ajax/convertStatus`）。
- **P0 後半（P0-07～P0-13）已全數結案（P0-01～P0-06 依使用者指示持續暫緩）；後續主線進入 B 節 P1-01 起。**

- [最新實測證據（2026-12-14～2026-12-15）](tw104-editor-coverage.md#p0-07-p0-08-p0-09-p0-09b-p0-10-p0-11-p0-12-and-p0-13-real-site-verification--2026-12-1415)
- [登入、proxy 與 browser／curl 偵錯流程](tw104-login-troubleshooting.md)

## A. 104：仍未實作的欄位缺口

> **P0 後半（P0-07～P0-13）已全數結案：** P0-07、P0-09、P0-09b、P0-10、P0-11 皆已通過真實 104 網站雙獨立 session 驗證與精確還原；P0-08 已確認下線由 P0-07 取代；P0-12 與 P0-13 已確認 104 官方前端與後端無對應原生端點。
> **P0-01～P0-06 依使用者指示持續暫緩。**

| ID | 尚缺的原生欄位／能力 | 現有證據、實作缺口與交付目標 |
|---|---|---|
| **P0-01** | `info.formData.info.jobStatus` 求職狀態 | 2026-12-18 確認：屬個別履歷（`?vno=`），但由系統依 `experiences[].stillWork` 自動推導；`PUT .../info` 會刪除該欄，僅在狀態不一致時由前端呼叫 `POST api/user-resumes/{vno}/employment-status` 自動重算。依指示暫不動。 |
| **P0-02** | `info.formData.info.birthYear`、`birthMonth`、`birthDate` 出生日期 | 2026-12-18 確認：屬整個個人／104 會員中心（`ACData.info`），跨所有履歷共用，履歷編輯器內為唯讀並外連至會員中心，`PUT .../info` 不送此三欄。依指示暫不動。 |
| **P0-03** | `info.formData.info.cellphone` 帳號相關手機 | 2026-12-18 確認：屬整個個人／會員中心（`ACData.info`）且跨履歷強制同步；完整版 `PUT .../info` 不送 `cellphone`（僅送次要手機 `addon.subCellphone`）。依指示暫不動。 |
| **P0-04** | `info.formData.info.showPersonalLink` 個人連結顯示控制 | 2026-12-18 確認：純前端 Vue 編輯器展開／收合狀態（4 份履歷 GET 皆為 `null`），`PUT .../info` 不送此欄。依指示暫不動。 |
| **P0-05** | `info.formData.themeChoose.backgroundColor` 背景色 | **2026-12-18 已實作並通過實站雙獨立 session 驗證**：屬個別履歷（`?vno=`）。於 `layout_theme.py`、`client.set_theme(..., background_color=...)` 與 `http_api.py` 支援 `#RRGGBB` 驗證與 `PUT /profile/ajax/resumeByBlock/layout` 寫入；實站驗證發現切回無底色版型時必須顯式送出 `"backgroundColor": ""`（省略鍵名會殘留舊色），已修正並通過 `theme=4 #eddfcd → #ecedcd → no-op → 還原 theme=1 ""` 及跨履歷隔離檢查。 |
| **P0-06** | `info.formData.info.personalCover`（P0-06a）與 `personalImageUrl`／`delAvatar`／`personalHeadshotFileId`（P0-06b） | 2026-12-18 確認拆分為兩層：**P0-06a（`personalCover` 封面）**屬個別履歷（`POST`/`DELETE /profile/ajax/upload/coverImage?vno={vno}`），已實作 `info_cover.py` 與 `client.mutate_info_cover()` 支援 `set_image`、`set_link`、`set_video`、`delete`，並按動作拆列證據：其中 **`set_image`（PNG）、`set_link`、`delete`（含 `fileId="background"` sentinel 修正與 no-op）已通過實站雙獨立 session 驗證與跨履歷隔離檢查**；**`set_video`（`type=2`，經 `uploadSignature` + S3 上傳）僅通過合成測試、尚未實站驗證**（改列於 [104 editor coverage](tw104-editor-coverage.md#p0-05-and-p0-06a-real-site-verification--awaiting-verification-tracking--2026-12-18) 追蹤）；**P0-06b（頭像）**端點 `/profile/ajax/upload/avatar` 不帶 `vno`、屬整個個人帳號共用，依指示暫不動。 |

## B. 104：特定寫入分支與操作仍缺實作

| ID | 未支援的變更模式 | 實作與驗證邊界 |
|---|---|---|
| **P1-01** | LANGUAGE `local[].type`／`foreign[].type` **變更既有語言類型** | 既有 CRUD／非 type 的 UPDATE 已存在；UI 可能要先 CREATE 新類型、再 DELETE 舊類型，SDK 目前刻意拒絕。補安全複合流程，**不是**重新做 FOREIGN CREATE／DELETE。 |
| **P1-02** | EXPERIENCE 新增時 `companyVisibility=False` | 現有 CREATE 已實作，但真實網站曾把 false 改存 true，SDK 因而拒絕此值。需弄清 UI「隱藏公司」實際保存規則，不可把錯存當成功。 |
| **P1-03** | REFERRER 額外的條件式聯絡資訊可見度（如官方 UI 確實可編輯） | `name/company/position/email/tel` 已有 CRUD。其他欄位需先確認實際 UI 和鍵名，不能憑猜測發明 JSON。 |
| **P1-04** | 非相鄰 SKILL／EDUCATION 等紀錄移動，3 筆以上 REFERRER 排序 | `sort_records()` 已支援部分排序，PORTFOLIO 部分非相鄰 move 也有實測；只補**未實作的排列方式**，要驗證 move 與 swap 語意。 |
| **P1-05** | SIDEBAR 顯示／隱藏／額外 metadata 控制（**僅在確實是可編輯 UI 時**） | 完整清單重新排序已實作。GET 的完成度資訊可能是唯讀衍生值，不能為湊覆蓋率臆造 writer。 |
| **P1-06** | 整份履歷 **重新命名** | `list_resumes()`、`get_resume()`、`create_resume()` 已實作；前端找到 `renameResume` 動作名稱，但沒有可確認的寫入本文／讀回格式，也沒有 `rename_resume()`。 |
| **P1-07** | 整份履歷 **刪除／複製**（以官方 UI 有此權限為前提） | 單欄 CRUD 不等於整份履歷 CRUD；目前無 `delete_resume()`、`duplicate_resume()`。絕對不能對主要測試履歷做不可還原的刪除。 |

## C. 其他平台：整個 Provider 仍無實作

- **Cake：** `providers/cake` 只有 placeholder；沒有完整的登入／履歷列舉／讀取／建立／欄位修改／儲存 writer。
- **Yourator：** `providers/yourator` 只有 placeholder，情況相同。
- **Greenhouse：** `providers/greenhouse` 只有 placeholder；先確認求職者端與雇主招聘 API 的權限邊界，再盤點真實可編輯欄位。

這三個 Provider 的**欄位級**清單必須從實際官方 UI／API 契約取得，不得虛構欄位。建立抽象介面本身不算新增可編輯欄位。

## D. 明確排除：已有實作，只有真實網站驗證尚未完成

- **P0-06a `info.personalCover` `set_video`（`type=2`，`uploadSignature` + S3 上傳）：** 已有 SDK writer（`info_cover.py` / `mutate_info_cover(..., "set_video", ...)`）並通過合成測試，但尚未在真實 104 網站實測，統一於 [104 editor coverage](tw104-editor-coverage.md#p0-05-and-p0-06a-real-site-verification--awaiting-verification-tracking--2026-12-18) 追蹤；同項的 `set_image`、`set_link`、`delete` 已於 2026-12-18 通過實站驗證。
- **FOREIGN LANGUAGE CREATE／DELETE：** 既有 SDK 原生 POST／DELETE 已實作；尚缺「唯一未占用 type」在真實 104 的完整 CRUD、獨立 GET 與還原。屬**待真實驗證**，不能重新列成「未實作」。
- **P0-07 CERTIFICATE association 與 P0-09 PROJECT 媒體（圖片／影片連結／清除）：** 皆已實作並於 2026-12-14 通過真實 104 網站雙獨立 session CRUD、獨立 GET 與精確還原；**P0-08** 外語證照關聯已確認由 104 官方前端下線並由 P0-07 取代。
- **CUSTOM CLASSIC／BANNER 無媒體 CRUD、TEXT CRUD、UNDER18 POST／PUT：** 已有 SDK writer；其中部分仍只有合成測試。不能重做來充當實作新進度。
- **PROJECT 無媒體 CRUD、PORTFOLIO LINK CREATE／DELETE、FILE 上傳／DELETE、轉檔請求／狀態查詢、BIO、CERTIFICATE 文字、INFO 已映射欄位、各類既有 record CRUD／排序：** 有實際程式路徑；真實驗證證據另見 [104 editor coverage](tw104-editor-coverage.md)。
- `info.formData.info.age`、簽名附件 URL、履歷完成度等可能是**唯讀／衍生**值，不能直接算成「未實作的可編輯欄位」。

## E. Agent 強制工作與交接規則

1. 每輪開工先寫出 **正在處理的 ID**（使用者目前指定 P0-07）及缺少的特定欄位／操作。除非使用者改變目標，**不得擅自換題**。
2. 先找該 ID 所需**官方請求與讀回證據**。遇到登入或端點阻礙，調查此阻礙而不是改做框架、CI、批次、冪等、預檢或其他已實作欄位。
3. 實作目標是**可執行的 SDK writer**，依需求附 CLI／HTTP 薄包裝，包含寫入前驗證、原生寫入、獨立讀回、還原策略；合成測試是必要品質檢查，**不是覆蓋率進度**。
4. **只在真實 104 網站完成適用 CRUD／獨立 GET／精確還原後，才報告真實覆蓋率增加。** 若被阻塞，明記「本輪新增真實驗證欄位：0」與具體原因，不把本地 CI 通過當作成果。
5. 實作完成但網站尚未驗證的功能，從「無 writer」移到另外的**待真實驗證**追蹤；進度仍為 0，不能偷偷從待辦消失。只允許改動本 ID 與直接必要的基礎修正，提交 PR 後下一輪沿用 ID，不重新盤點整個環境。
6. 私人履歷、帳密、Cookies、代理、GET 值、備份與測試紀錄**不得提交到公開 Repo**。未經授權不編輯其他履歷、全域帳號憑證或不可還原的資料。

## 2026-12-16 Update — 104 P1-01 ~ P1-07 Resolution & Section 3 Live Verification

Source audit against deployed 104 bundles (`app.js`, `createResume`, `index`, `appCreator`, live `/profile/ajax/inputField`, and `/profile/ajax/options`) plus dual-session live verification on the authorized disposable test resume (and a temporary disposable duplicate resume deleted immediately afterward) resolved all 7 P1 items and completed Section 3 live verification:

- **P1-01 (LANGUAGE type change) — IMPLEMENTED & LIVE VERIFIED**:
  - Deployed `language-editor` does not rename `type` in a single `PUT`. SDK `mutate_language(..., "update", changes={"type": ...})` now uses a safe non-destructive 2-step sequence (`CREATE` new type → independent GET verify → `DELETE` old position → independent GET verify), guarded by `language_type_change_plan()` (capacity, collision, and linked-certificate checks) and raising `PartialWriteError(["language.create"], "language.delete")` if step 2 fails.
  - Live-verified on foreign language type change with exact baseline restoration.
- **P1-02 (EXPERIENCE `companyVisibility=False`) — SOURCE-MAPPED & LIVE PROBED (FAIL-CLOSED RETAINED)**:
  - Deployed `experience-editor` only enables `showCompanyVisibility` when `CREATE`, editing `index === 0` (newest experience), or `INSERT` on an empty list.
  - Live probe on 2026-12-16 confirmed `PUT` on `sort=1` (oldest experience) still persisted `companyVisibility=True` and was caught by fail-closed verification; `CREATE` with `companyVisibility=False` remains blocked pre-write.
- **P1-03 (REFERRER conditional contact visibility) — CONFIRMED NONEXISTENT UPSTREAM**:
  - Verified against live `/profile/ajax/inputField` (`referrers: {count: 2, name, company, position, email, tel}`) and deployed `referrer-editor`; no extra visibility field exists.
- **P1-04 (Non-adjacent SKILL/EDUCATION move & 3+ REFERRER sort) — IMPLEMENTED & LIVE VERIFIED / CONFIRMED**:
  - 3+ `REFERRER` sort confirmed nonexistent (`inputField.referrers.count == 2`; editor hardcodes `{from: 2, to: 1}`).
  - Non-adjacent `SKILL` (`1→3` and `3→1`) live-verified with insertion semantics (`['A','B','C'] -> ['B','C','A']`); `record_sort.py` now enables insertion sort for `portfolio`, `skill`, and `education`.
- **P1-05 (SIDEBAR show/hide/metadata) — CONFIRMED NONEXISTENT UPSTREAM**:
  - Deployed sidebar module only sends `{blockValueList: {sidebar: [{id: ...}, ...]}}`; `completed` is strictly server-derived read-only.
- **P1-06 (`rename_resume`) — IMPLEMENTED & LIVE VERIFIED**:
  - `POST /profile/ajax/renameResume?vno=<vno>` with `{"resumeName": title}` validated against live `inputField.resume.name` (`maxLength`, `regex`, no `/`) and verified via independent `list_resumes()`.
- **P1-07 (`duplicate_resume` & `delete_resume`) — IMPLEMENTED & LIVE VERIFIED**:
  - `POST /profile/ajax/createResume` (`{"resumeName": title, "resumeType": 1|2, "insertType": source_vno}`; live 104 appends `" (複製)"` server-side) and `DELETE /profile/ajax/deleteResume?vno=<vno>` (guarded by `confirm_delete=True` and last-resume refusal). Live E2E verified with dual independent sessions.
- **Section 3 Live Verification & Real-Site Bugfixes**:
  - Live-verified: `FOREIGN LANGUAGE` create/delete, `SKILL` adjacent & non-adjacent sort + theme toggle, `EDUCATION` adjacent sort, `PROJECT` sort, `BIO` create & clear.
  - Fixed two real-site bugs uncovered during live verification: `project_records._month({})` normalizing ongoing project `endMonth: {}` to `""`, and `mutate_bio()` allowing optional `sidebar` activation transitions via `verify_optional_block_sidebar_transition`.
