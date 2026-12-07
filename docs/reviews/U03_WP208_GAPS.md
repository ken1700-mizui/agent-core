# U03 WP2-08 の試験と実装の抜け（Q04 の 3 章）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝 `dev/post-sg1`。凍結の木は U02 の後の `81b50d3`。
> - 出どころ：② の Q04（`dev/plan-c-sg1` `2964485`、`docs/reviews/Q04_C02_LOW_REGISTER.md` の 3 章）の「試験が無い」とした項目。D 10.2・12.2・12.3・12.4、D 16.1 の表、D 17 章、E 10.2（D-P05）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】は U01 と同じ。

## 1. 要約

- **打ち切りの処理（D 12.2）**：`src/agent_core/stats/cost_quality.py` を足した。
  - 成功しなかった試行は、実際に使った費用の点で打ち切る（上限の額を払ったことにしない）。Kaplan–Meier で「費用 b までに成功する確率」を推定し、決めた確率に届く費用、または「観測の範囲を超える」を返す。
  - E 10.2（D-P05）に従い、**感度の分析だけ**とし（`sensitivity_only=True`）、打ち切りが**すべて予算の上限による**ときだけ値を出す。ほかの理由（失敗、途中でやめた）の打ち切りがあれば `applicable=False` で値を出さない。
  - 基本にする「固定の予算での実際の成功率」と「累積の実費」も足した（`fixed_budget_success_rate`）。
- **0 の扱い（D 12.3）**：同じ module に `ratio`・`log_ratio`・`cost_per_success` を足した。分母が 0、対数でどちらかが 0、成功が 0 件のときは未定義（`None`）で、元の数（分子・分母、総費用・件数）を返す。対数の集計で 0 を外して数えることは、前からの `stats/engine.cost_time_comparison`（`excluded_zero`）が受け持っている【確認済み】。
- **キャンセルとタイムアウト（D 10.2）**：試験 5 件を足した。凍結の木でも両 UID で 5 passed。**実装は要らなかった**【実験】。
- **照合（D 12.4）**：`src/agent_core/cost/reconciliation.py` を足した。説明のつかない差額は額によらず不合格、説明できる差額の合計の絶対値は許容誤差（下限の額と照合額の割合の大きい方）まで、請求は承認した上限まで。許容誤差は PROVISIONAL（1.00 と 2 %）で、引数。台帳の `CORRECTION`・`UNEXPLAINED` の記録から差額を取る関数も足した。
- **BillingScheme と D.V14**：作っていない。大きさと置き場の案だけを 6 章に書いた。
- code の commit `f566c69`。試験は 39 件（`tests/unit/test_u03_wp208_gaps.py` 34、`tests/unit/test_u03_ledger_cancel_timeout.py` 5）。変異は 18 件で、両 UID とも 18 件 KILLED。回帰は両 UID で 6365 passed。
- 外部の契約：既存の型・関数・記録の形式は変えていない。新しい module 2 つの追加だけ（7 章）。

## 2. 再現・訂正・試験・変異の表

「再現」は、凍結の `81b50d3` で抜けを確かめたもの。12.2・12.3・12.4 は関数が無いこと（新しい試験の file を写して走らせると、集める段で `ImportError: cannot import name 'reconciliation' from 'agent_core.cost'`。両 UID、rc 2）。10.2 は試験が無いこと（Q04 の 3 章。名で探した）で、振る舞いは前から正しかった。

| 項目 | 再現（凍結の `81b50d3`、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| D 12.2 打ち切り | 関数が無い（ImportError） | `success_curve`（Kaplan–Meier。同じ費用では成功を打ち切りより先に数える）、`cost_to_quality`（目標の確率に届く最小の費用、届かなければ `beyond_observed`、上限以外の打ち切りがあれば値なし）、`fixed_budget_success_rate` | 手で計算した曲線（100・300・400 で 0.2・0.4667・0.7333、50 % で 400）、同じ費用での成功と打ち切り、範囲を超える、目標ちょうど、上限以外の打ち切り、固定の予算の率と実費（境目の 300・299）、実際に使った費用で打ち切る、入力の検査（10）、模擬データ（下の 2.1） | Q1〜Q7 |
| D 12.3 0 の扱い | 関数が無い（同上） | `ratio`・`log_ratio`・`cost_per_success`（`None` と元の数） | 分母 0、分子 0（0.0 は定義される）、対数の両側、成功 0 件、費用 0 は既知の 0、成功が試行より多い入力の拒否 | Q8〜Q10 |
| D 10.2 キャンセル・タイムアウト | 試験が無い。新しい試験は凍結の木で 5 passed（実装は不要） | なし | permit の前のキャンセル（1 回だけ解放、2 回目は拒否）、消費の後・開始の前のキャンセル（gate の「送っていない」報告で 1 回だけ解放）、開始の後のキャンセル（再起動で UNKNOWN、保留を保ち、照合で 1 回だけ数える。2 回目は `ALREADY_SETTLED`）、開始の前のタイムアウト（開始を拒み 1 回だけ解放、新しい予約は `ELAPSED`）、開始の後のタイムアウト（遅れた報告を 1 回だけ数え、同じ報告の 2 回目は拒否） | 作っていない（実装の変更が無い） |
| D 12.4 照合 | 関数が無い（同上） | `Tolerance`（PROVISIONAL の 1,000,000 micro と 200 bp。割合は切り捨て＝狭い方）、`check_period`（理由 `UNEXPLAINED_DIFFERENCE`・`EXPLAINED_ABOVE_TOLERANCE`・`ABOVE_APPROVED_CAP`）、`ledger_differences` | 許容誤差の計算（下限、割合、切り捨て、100 % を超える割合の拒否）、許容誤差ちょうどは合格・1 超えは不合格（正負とも）、説明のつかない差額は 1 micro でも、足して 0 でも不合格、請求は上限ちょうど合格・1 超えは不合格、3 つの理由が同時、入力の検査（5）、実の台帳の `Correct`・`Unexplained` から差額を取る | R1〜R8 |

### 2.1 模擬データでの打ち切りの推定【実験】

D 16.1 の「打ち切りの処理：模擬データで、打ち切りを扱う推定が正しい（上限の額で埋めた場合との違いを示せる）」に当たる試験（`test_the_estimate_is_right_on_simulated_data_and_filling_with_the_cap_is_not`、種 1・2・3）。

- 作り方：成功までの費用は指数分布（平均 1,000 micro）、試行ごとの予算の上限は一様分布（200〜3,000）。成功までの費用が上限を超えた試行は、その上限で打ち切る（上限だけによる打ち切りで、費用と独立）。各 4,000 試行。
- 確かめたこと：
  - 推定の確率は、b＝500・1,000・1,500・2,000 で真の値 1−exp(−b/1000) との差が 0.03 未満。
  - 50 % に届く費用は、真の中央値 1000·ln 2（約 693）との差が 60 未満。
  - 打ち切った試行を、上限を払って失敗したものとして埋めると（固定の予算 2,000 での率）、真の値より 0.1 を超えて低い。

## 3. 変異の試験【実験】

`mut/mutate.py` で `mut/muts_u03.py` の 18 件を、`tests/unit/test_u03_wp208_gaps.py` に対して両 UID で 1 回ずつ。**仕様 18 件、各 UID の記録の KILLED 18 件**（数えて突き合わせた）。生き残り 0。

| 名 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| Q1 | 同じ費用で打ち切りを成功より先に数える | KILLED | KILLED |
| Q2 | 打ち切った試行も分母に残す（打ち切りの処理なし） | KILLED | KILLED |
| Q3 | 境目：目標の確率ちょうどでは届かないとする | KILLED | KILLED |
| Q4 | 上限以外の打ち切りでも値を出す | KILLED | KILLED |
| Q5 | 「範囲を超える」を言わない | KILLED | KILLED |
| Q6 | 境目：固定の予算ちょうどの成功を数えない | KILLED | KILLED |
| Q7 | 実費を成功の分だけにする | KILLED | KILLED |
| Q8 | 分母 0 を 0 とする | KILLED | KILLED |
| Q9 | 対数の比で分子 0 を通す | KILLED | KILLED |
| Q10 | 成功 0 件の 1 件あたりを 0 とする | KILLED | KILLED |
| R1 | 下限と割合の小さい方 | KILLED | KILLED |
| R2 | 割合を切り上げる | KILLED | KILLED |
| R3 | 説明のつかない差額を足し合わせる | KILLED | KILLED |
| R4 | 説明できる差額の絶対値をとらない | KILLED | KILLED |
| R5 | 境目：許容誤差ちょうどを不合格 | KILLED | KILLED |
| R6 | 境目：上限ちょうどの請求を不合格 | KILLED | KILLED |
| R7 | 台帳の CORRECTION を読まない | KILLED | KILLED |
| R8 | 100 % を超える割合を受け入れる | KILLED | KILLED |

- 10.2 の試験には変異を作っていない（変えた code が無い）。

## 4. 回帰と静的な検査【実験】

- 木：`f566c69` の git clone 2 つ。印と走らせ方は U01 と同じ。
- 結果：UID 0 は 6365 passed、141 deselected（508.31 s）、rc 0。UID 1000 は 6365 passed、141 deselected（497.10 s）、rc 0。JUnit は両 UID で tests 6365、failures 0、errors 0、`test_u03_` の 2 file で 39 件。U02 の後の 6326 に 39 件を足した数と一致する。記録の先頭の `SigIgn` は `0000000001001000`。
- 静的な検査（`static.sh`、`f566c69` の clone）：ruff format --check（409 files already formatted）・ruff check・mypy（409 source files）・`PYTHONPATH=src lint-imports`（10 kept）・`secret_scan` の worktree・index・commit、すべて rc 0。commit の前後の `--mode index`・`--mode commit --rev HEAD` も rc 0。
- 守るもの：守るクラスは `ast_protected.py c15d399` で 11 SAME。`tests/prototypes/c6_foundation/` と `tests/support/` の e6 の 7 file は `git diff c15d399` で差分なし【確認済み】。

## 5. 範囲と、設計との対応

- 12.2 の「`cost_at_success` を試行ごとに記録する」ことと、Runner（WP2-12）の記録から `TrialCost` を作ることは、範囲の外（Runner が無い）。打ち切りの理由（`BUDGET_CAP`・`OTHER`）は、呼ぶ側が試行の終わり方から決める。
- 12.1 の指標のうち、成功 1 件あたりの総費用（分子と分母を一緒に）と、固定の予算での率は足した。平均・中央値・p90・最大値、費用の大きい失敗の一覧は足していない【未確認：Q04 の対応表の項目ではない】。
- 12.4 の照合の期間の区切り、請求の取り込み（外部の請求）は Phase 3A。ここでは期間の数を受け取って判定するだけ。

## 6. 作らなかったもの：BillingScheme と D.V14 の案【提案】

### 6.1 BillingScheme（キャッシュ・推論の区分。D 10.2 の「Provider Adapter ごとの課金の方式」）

- 今：`PriceTable`（`types/cost.py`）は入力と出力の 2 区分と `final_usage_is_complete` だけ。`Usage`（`types/model.py`）もキャッシュ・推論のトークンの欄が無い。
- 置き場の案：
  - 型：`types/cost.py` に `BillingScheme`（`components`：`input_uncached`・`cache_write`・`cache_read`・`output`・`reasoning`（`included_in_output`・`separate`・`none`）・`per_request_fee`・`tool_fees`、`usage_mapping`、`rounding`、`minimum_charge`、版）。`Usage` にキャッシュの読み書きと推論のトークンの欄。
  - 計算：`cost/rules.py` に、`Usage` と `BillingScheme` から（費用、完全か）を出す純粋な関数。`sqlite_ledger._billed_cost` はそれを呼ぶだけにする。
  - 登録：owner の op（例 `InstallBillingScheme`）。価格表と同じく版ごとに 1 回、変えない。
  - 試験：プロバイダーごとの、決まった使用量と期待する費用の組（フィクスチャ）で、入力・キャッシュ・推論・出力を二重に数えない（D 16.1）。
- 大きさの見込み【推測】：src 300〜400 行、試験 300 行前後。
- 契約への影響：`Usage`（MAC の付いた実行の報告に入る）と owner の op が増えるので、記録の形式の変更になる。実のプロバイダーの課金の方式は未確認（D 19 章）なので、Phase 3A の前（実 API の前）に作るのがよい。

### 6.2 D.V14（試験用の価格表を本番のモードで読み込むと拒否）

- 今：`PriceTable.status` は `Literal["test"]` だけで、本番のモードも無い。
- 置き場の案：
  - 型：`status` に `"production"` を足す。
  - モード：台帳の `LedgerContext` に実行のモード（`TEST`・`PRODUCTION`）を持たせ、journal を開くときに設定から決める（CLI の環境の設定）。
  - 拒否：本番のモードでは、`InstallPriceTable`（`sqlite_ledger._owner`）と予約の有効化（`required_of`）が `status="test"` の表を拒む。モードと表の状態が合わない journal は開かない。
  - 試験：本番のモードで試験用の表の登録と予約が 100 % 拒まれる（D 16.2）、試験のモードでは今のまま。
- 大きさの見込み【推測】：src 60〜100 行、試験 50 行前後。
- 契約への影響：`PriceTable` の型と、journal を開く引数（モード）。本番のモードを作る時（Phase 3A）に一緒に。

## 7. 外部の契約

- 足したもの：`agent_core.stats.cost_quality`、`agent_core.cost.reconciliation`（どちらも純粋。I/O なし。`cost` は既存の層の規則（`lint-imports`）の中）。
- 変えていないもの【確認済み】：既存の型、関数の形、台帳と journal と鎖の記録の形式、既存の試験。

## 8. 未確認の項目と判断を仰ぐ点

1. **Kaplan–Meier を出す条件**：E 10.2 に合わせ、打ち切りがすべて予算の上限によるときだけ値を出し、結果は常に感度の分析の印付き。打ち切りの理由を誰が決めるか（Runner の記録のどの欄か）は WP2-12 で決める【提案】。
2. **許容誤差の値**：PROVISIONAL（1.00 と 2 %）のまま、オーナーの承認が要る（D 12.4）。XTU では下限の額は合成の値。割合は切り捨て（狭い方）にした。
3. **説明のつかない差額の判定**：0 でない項目が 1 つでもあれば不合格（足して 0 でも）。この読み方でよいか。
4. **BillingScheme・D.V14 を作る時期**：6 章の案のとおり、Phase 3A の前（実 API の前）を【提案】。
5. 12.1 の残りの指標（平均・中央値・p90・最大値、費用の大きい失敗の一覧）を、WP2-12 の前に足すか。
