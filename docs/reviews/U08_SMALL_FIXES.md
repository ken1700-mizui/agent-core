# U08 小さい直しの束（T14-F1・F2・F4・F5、Q06、T12-F2〜F5、T25-F6〜F9）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではない。独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝は `dev/post-sg1`。凍結の木は U07 の後の `20eb9e4`。
> - 出どころ：
>   - C02 の `audit/reports/T14.md`・`T12.md`・`T25.md`。再現の script は `audit/evidence/T14`・`T12`、変異は `T25/mutants.py`。
>   - ②の Q06（agent-core-evidence `claude/q06-evidence` `2007099`、`reviews/q06/Q06_REPORT.md`）。
>   - 設計担当の決定（U07 の後、Q06 の後、Q06-1 の置き換え。原文は証拠の `U08_INSTRUCTION.md`）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】の意味は U07 と同じ。

## 1. 要約

| 項目 | 何を直したか | 記録の形式 |
|---|---|---|
| T14-F1（MEDIUM） | 圧縮の選択が、今の組（最後の呼び出し）と結果待ちの呼び出しを守る（WP14-R05 と同じ規則）。ST1 は今の組の結果を消さない。選択で落とした項目は記録する（`CompactionRecord` の strategy `SELECT`） | 変えていない。`CompactionRecord` は既にある型で、strategy の値を 1 つ足した。圧縮の hash の入力に、この記録が入る |
| T14-F2（MEDIUM） | `make_handoff` は、命令・プロジェクトの規則・利用者の発言・MUST の項目を全文で運ぶ。組は丸ごと運ぶ。今の組と結果待ちの呼び出しは、いつも運ぶ。最新の入力は運ばない（次の文脈の最新の入力が入る） | 変えていない |
| T14-F4 | 規則のパスが文脈の id や出どころの形に入らない時（`*` を含む、長すぎる）、組み立ては型のある拒否（`ContextInputError("CONTEXT_INPUT_INVALID")`）を返す。大文字小文字だけ違うパスは、組み立ての時点で `ITEM_ID_DUPLICATE` で拒む | 変えていない。拒否の理由の文字は、どちらも既にある値 |
| T14-F5 | 切り詰めで短くならない方針（`truncate_over_chars ≤ 2 × truncate_keep_chars`）を拒む。ST2 は文を長くしない（長くなるなら切り詰めない）。ST2 は長い誤りの行も切る。ST1 の印（stub）は、全体の形で見分ける（`[` で始まる JSON の配列も消す） | 方針の型に検査を 1 つ足した |
| Q06-1（中） | `admit_trial` は、次の試行が共有するすべての範囲（TENANT・USER・PERIOD・EXPERIMENT）の止めを見る。止めている範囲は例外の `scopes` で返す。`resume` は、すべてのホームの止まった共有の範囲に再開を当てる。台帳の再開は、合計が上限を超えている範囲では止めを残す（オーナーの旗だけを消す） | 変えていない。`ExperimentHomePort.shared_blocks` を足した（読み取りだけ、内部の API） |
| Q06-2 | `resolve` の止めの境目（運んだ額＋1 で先端が止まる）の試験 | — |
| Q06-3 | 照合の 2 つの規則（負の説明のつかない差額だけで不合格。許容誤差は照合額から計算）の試験 | — |
| Q06-4 | `E_INTEGRATION.md` に、試行の前に `sync_stops` を呼ぶ（WP2-12 の統合の条件）の文を足した | — |
| T12-F2（条件の試験） | 始めの状態だけを変えた集合（始めの変更、リポジトリのファイルか版）を、`verify` が拒むことを試験で示した。`task_ref` の意味は変えていない【決定】 | — |
| T12-F3 | `TaskCatalog.load` の版は SemVer だけ。パス（`..`・`/`・絶対パス）は拒む | 変えていない |
| T12-F4 | 重複した課題とリポジトリの鍵を、読み込みで拒む。型のない例外を `CatalogError`・`CatalogTamperedError` に包む。誤りにファイルの中身を出さない | 変えていない |
| T12-F5 | 固定した manifest の版が、求めた版と違えば拒む | 変えていない |
| T25-F6〜F9 | 試験の穴を埋めた。T25 の変異 25 件をすべて殺す | — |

- code の commit は `6601a57`。
- 試験：
  - 新しい file が 4 つ：`test_u08_context_compaction.py` 23 件、`test_u08_q06_followups.py` 21 件、`test_u08_catalog.py` 22 件、`test_u08_t25_tests.py` 25 件。
  - U02 の試験 2 件の期待を直した（2.3）。
- 変異：
  - U08 の 27 件、Q06 の 6 件、T25 の 25 件。
  - 結果：仕様の 58 件に対し、UID 0 と UID 1000 の両方で KILLED 58。1 回目で全部 KILLED（4 章）。
- 回帰：両 UID で 6567 passed（U07 の 6476 に、新しい 91 件を足した数）。

## 2. 再現・訂正・試験

### 2.1 凍結の木での再現【実験】

C02 と Q06 の script を、凍結の `20eb9e4` と直した木で、両 UID で走らせた。同じ木では、両 UID の出力は同じ。

| script | 凍結の木 | 直した木 |
|---|---|---|
| C02 `T14/repro_compaction.py` | C1：今の組 `call9`・`result9` と、結果待ちの `call2` を落とし、記録は ST1 だけ。C2：100 字が 266 字になり、`[-1900 chars omitted…]`。C3：`[` で始まる結果を消さない | C1：`call9`・`result9`・`call2` は残り、落とした項目は `SELECT` の記録に出る。C2：ST2 は切り詰めず、記録も無い（script は記録を前提にしていて `IndexError` で終わる）。C3：`result0`・`result1`・`result2` を消す |
| C02 `T14/repro_isolation.py` | H9a は `PAIR_INVALID`。H9b は `hist.user`・`rule.style`・`task.note` を失う | H9a・H9b とも何も失わない。作り直した文脈に規則、利用者の発言、組が丸ごと入る |
| C02 `T14/repro_rules.py` | R2 の glob のパスは、型のない `ValidationError`（ContextError でない） | R2 の glob のパスも大文字小文字の組も、`ContextError CONTEXT_INPUT_INVALID`（型のある拒否）。R1 の CRLF は変わらない（T14-F3 は U09 の仕様の案へ） |
| Q06 `q06_scen.py` の R1 | 再開の後、`admit_trial` は `OK 8500` なのに、台帳は `BudgetBlockedError: PERIOD` で拒む。PERIOD・RUN・TASK の止めが残る | 再開の後、`admit_trial` は `OK 8500`、台帳も予約する。残る止めは古い RUN・TASK だけ |
| Q06 `q06_scen.py` の R3（1,001・1,500） | 元のホームだけを再開すると、元のホームの止めが消える | 元のホームの上限（閉じた時に使った分の 1,000）を合計が超えているので、再開しても止めは残る（決定 A）。先端は、どちらでも止まる |
| C02 `T12/repro_catalog.py`（U07 の写し直し） | H1 は `root/dev` の外を読む。H4 は重複した鍵を 31 件で読み、型のない `ValidationError`。H5 は型のない `ValueError`。H6 は 0.2.0 を求めて 0.1.0 の固定を読む | H1・H4・H5 は `CatalogError`、H6 は `CatalogTamperedError`。H3 の `task_ref` は前と同じ（決定 1。条件の試験は 2.2） |

### 2.2 凍結の木での新しい試験【実験】

`20eb9e4` の clone に、新しい試験の 4 file と直した U02 の試験を写して、両 UID で走らせた。結果は両 UID で同じ：44 failed、72 passed。

赤の 44 件の内訳：

| file | 赤 | 中身 |
|---|---|---|
| `test_u08_context_compaction.py` | 17 | T14-F1 が 5、T14-F2 が 3、T14-F5 が 6、T14-F4 が 3 |
| `test_u08_q06_followups.py` | 13 | Q06-1 の全部（共有の範囲の組み合わせの 8 件を含む） |
| `test_u08_catalog.py` | 14 | T12-F3 が 7、T12-F4 が 5（C07 を含む）、C04 が 1、T12-F5 が 1 |

緑の 72 件の内訳：

| 試験 | 件数 | 凍結の木でも緑の理由 |
|---|---|---|
| U02 の試験 | 25 | 上限を上げてから再開する形に直しても、前の振る舞いで通る |
| T25 の試験 | 25 | 振る舞いは前からあり、試験だけが無かった |
| Q06-2・Q06-3 | 6 | 同上 |
| T12-F2 の条件の試験 | 4 | 条件は前から成り立っている【確認済み】 |
| C11・C13 | 4 | 振る舞いは前からある |
| そのほか | 8 | 選択で何も落とさない時、引継ぎの残りの性質、境目のちょうど受け入れる側、など |

### 2.3 既存の試験の変更（Q06-1 の決定 A による）

`tests/unit/test_u02_ledger_stop_resume.py` の 2 件の場面は、どちらも閉じた元のホームで、保留を運んだ額（1,000）より上の 1,500 に精算するもの。閉じたホームの上限は、閉じた時に使った分（1,000）に下げてある。だから 1,500 は上限の超過で、決定 A では再開で止めが消えない。

2 件とも、再開の前にオーナーが元のホームの上限を 2,000 に上げる op を入れた。WP2-08 3.1 の手順 4 のとおりで、試験の主張（先端は止まる。再開の後は連鎖の値に戻る）は変えていない。

- `test_a_hold_settled_above_its_amount_stops_the_tip_even_after_the_origin_resumed`
- `test_nothing_but_the_owners_resume_lifts_the_stop`

ほかの U02 の試験（`test_an_owner_resume_lifts_every_block_of_the_scope` を含む）は、上限を超えない場面なので変えていない。

## 3. Q06-1 の設計（決定 A）【決定】

**`admit_trial`：** 次の試行は新しい Run・Task・Step で予約するので、台帳が見る範囲のうち試行をまたいで共有するのは、次の 4 つ。

- TENANT・USER・PERIOD：実験を名指す直近の Run の grant（`run_grants` の最後の行）の id。grant がまだ無い時は、止まっている TENANT・USER・PERIOD はどれも拒みに数える（閉じた側）。
- EXPERIMENT：その実験の id。

`ExperimentHomePort.shared_blocks(experiment_id)` が、これらのうち止まっているものを返す。`admit_trial` は、ひとつでもあれば上限の比べより先に `ExperimentBudgetError("LEDGER_BLOCKED")` で拒み、範囲を例外の `scopes`（(種類, id) の組）で返す。返り値の `Admission` と理由の文字は変えていない。

- 共有の範囲の止めの組み合わせ（なし、1 つずつ 4 通り、2 つ 3 通り、4 つ全部）で、`admit_trial` の答えと台帳の答え（次の試行の予約）が一致することを試験で確かめた。
- 前の期間の止めと、別の実験の止めでは拒まない。

**`resume`：** 連鎖のすべてのホームで、`shared_blocks` が返す範囲に `SetBudgetStop(stopped=False)` を当てる。古い Run・Task の止めはそのまま残る（次の試行は新しい Run・Task なので関係しない）。

> **U14 で直した（Q08 #1〜#3、設計担当の決定）。** 上の `admit_trial` と `resume` の文は U08 の時点のもの。今は次のとおり（`docs/reviews/U14_Q08_FIXES.md`）。
>
> - `admit_trial` は次の試行の TENANT・USER・PERIOD を `scopes=TrialScopes(...)` で受け取り、それらの止めを見る。直近の grant からは読まない。grant が無い時に、止まっている範囲をすべて拒みに数えることもしない。期間が替われば、古い期間の止めは次の試行を止めない。
> - `admit_trial` は、共有の範囲の上限の欠けと余り（`trial_cap_xtu` 以上）も見る。
> - 実験の `resume` が解くのは、その実験の止めだけ：EXPERIMENT の範囲（旗と止め）と、止めがすべてその実験の予約の超過・説明のつかない差額である TENANT・USER・PERIOD。オーナーが TENANT・USER・PERIOD に付けた旗は、実験の `resume` では消えない。オーナーがその範囲を名指す `SetBudgetStop(stopped=False)` で解く。台帳の再開の op（下）は変えていない。

**台帳の再開の op：** 範囲の止めを消す前に、その範囲の今の合計（確定＋保留）と実効の上限を計算し直す。

- 合計が上限を超えていれば、オーナーの停止の旗（`OWNER_STOP`）だけを消し、ほかの止めは残す。
- 超えていなければ、止めをすべて消す。予約の超過の OVERRUN と UNEXPLAINED も消える。UNEXPLAINED は U02 の決定のとおり（オーナーが調べた後の再開）。
- 記録の上では、予約の超過と上限の超過は同じ理由の文字 "OVERRUN" なので、区別はこの計算し直しで行う。
- 上限の op（`SetBudgetCap`）は止めを消さない【決定 2】。上限の超過から戻るのは、オーナーが上限を上げてから再開するか、期間の切り替え。

**`ExperimentHomePort` の実装：**

- src の実装は `JournalExperimentHome` の 1 つだけ【確認済み：grep】。
- 試験の側は `tests/support/experiment_world.py` がこの実装を使う。tests/support、守るクラス、c6_foundation は変えていない。

## 4. 変異の試験【実験】

すべて `nohup` で両 UID で走らせた（`scripts/u08_long.sh`、`scripts/mut_both.sh`）。

| 集合 | 仕様 | UID 0 の KILLED | UID 1000 の KILLED |
|---|---|---|---|
| U08 の直し（`mut/muts_u08.py`、K1〜K27） | 27 | 27 | 27 |
| Q06 の変異（`mut/muts_u08_q06.py`、M1〜M6） | 6 | 6 | 6 |
| C02 の T25 の変異（`mut/muts_u08_t25.py`） | 25 | 25 | 25 |
| 計 | 58 | 58 | 58 |

U08 の 27 件の弱め方：

| 名 | 弱め方 | 名 | 弱め方 |
|---|---|---|---|
| K1 | 選択が今の組と結果待ちを守らない | K15 | 版を検査しない |
| K2 | 選択で落とした項目を記録しない | K16 | 同じ課題の鍵を受け入れる |
| K3 | ST1 が今の組の結果を消す | K17 | 同じリポジトリの鍵を、読み込みで受け入れる |
| K4 | 結果待ちの呼び出しを守らない | K18 | 解析の誤りがファイルの中身を出す |
| K5 | 最後の呼び出しを守らない | K19 | ほかの版の固定を受け入れる |
| K6 | 引継ぎが命令・利用者の発言を運ばない | K20 | 短い鍵が型のない例外になる |
| K7 | 引継ぎが組を丸ごと運ばない | K21 | `admit_trial` が EXPERIMENT の範囲しか見ない |
| K8 | 引継ぎが最新の入力を運ぶ | K22 | 期間を絞らない（どの期間の止めでも拒む） |
| K9 | 短くならない方針を受け入れる | K23 | grant が無い時に共有の範囲を見ない |
| K10 | ST2 が文を長くしうる | K24 | 再開が EXPERIMENT の範囲だけ |
| K11 | ST2 が長い誤りの行を切らない | K25 | 上限を超えた範囲の止めも再開で消す |
| K12 | ST1 が `[` で始まる結果を飛ばす | K26 | 上限を超えた範囲で、旗も残す |
| K13 | 規則のパスの誤りが型のない例外になる | K27 | 拒否が範囲を名指さない |
| K14 | 大文字小文字の違うパスを組み立てで拒まない | | |

T25 の 25 件：S04・S05・S12・S13・S18・S19・S22、R02a・R04a・R08・R10・R13・R24・R26a・R29、X07・X09・X14・X21・X25・X26、C04・C07・C11・C13。

途中の確かめ（`probe`、UID 0）：

- T25 の変異は、試験を足す前に UID 0 で走らせた。16 件が生き残り、R02・R04・R05・R26 の 4 件は当てる場所が無かった（U05 で code の形が変わった）。
- 試験を足した後、X07（同じ seq の場合）、R02a、R04a がまだ生き残ったので、試験を足して殺した。
- 最終の回（上の表）は、すべてを両 UID で一度に走らせた。

- T25 の変異は、C02 の `T25/mutants.py` の old と new をそのまま使った。ただし次の 3 件は、U05 で code の形が変わったので、同じ意味に当て直した（名に `a` を付けた）。
  - R02a：結果の無い試行の点数。
  - R04a：分析の spec の hash。
  - R26a：開く時の重複の記録。
- R05（凍結していない実験の判断）は、U05 の `_check_decision` の 1 行目が `self.experiment(...)` で、その結果を後で使うので、1 行の変異に当て直せず、外した。
- Q06 の変異は、Q06 の `scripts/q06_mutate.py` の old と new をそのまま使った。Q06 で生き残った M2・M4・M6 も殺した。M1（再開が `OWNER_STOP` だけを消す）は、決定 A で上限を超えない範囲を再開できなくなるので、Q06-1 の試験が殺す。

## 5. 回帰と静的な検査【実験】

- 木：`6601a57` の git clone を 2 つ。`scripts/reg_all.sh` を、変異の後に同じ `nohup setsid` の script（`scripts/u08_long.sh`）で走らせた。
- 結果：
  - UID 0：6567 passed、141 deselected（492.86 s）、rc 0。
  - UID 1000：6567 passed、141 deselected（493.40 s）、rc 0。
  - JUnit：両 UID で tests 6567、failures 0、errors 0。
  - U08 の試験：`test_u08_catalog` 22、`test_u08_context_compaction` 23、`test_u08_q06_followups` 21、`test_u08_t25_tests` 25。
  - `SigIgn` は `0000000001001001`。
- 静的な検査（`6601a57` の clone）：次のすべてが rc 0。
  - ruff format --check（419 files already formatted）
  - ruff check
  - mypy（419 source files）
  - `PYTHONPATH=src lint-imports`（10 kept）
  - `secret_scan` の worktree・index・commit
- 守るもの【確認済み】：
  - 守るクラスは 11 SAME。
  - c6_foundation と tests/support の e6 の 7 file は、`git diff c15d399` で差分なし。
  - U08 は tests/support を変えていない。
- 模擬（`simulation`）の試験：U08 は統計の engine を変えていないので、走らせていない。

## 6. 範囲と残り

- **T14-F3・F6・F7**：仕様の判断が要るので、U09 で案を書いた（`docs/reviews/U09_WP205_SPEC_OPTIONS.md`）【決定】。T14-F1・F2 の直しは、これらの仕様に頼らずにできた。
- **T25-F5**：E-6 の部品（B の `tests/support/e6_tracefs.py`）で、この範囲の外。
- **C02 の `repro_compaction.py` の C2**：直した木では ST2 が記録を出さないので、script が `IndexError` で終わる。振る舞いは期待どおり（長くしない）。
- **引継ぎで運ばない最新の入力**【推測】：前の文脈の最新の入力（利用者の発言）は、次の文脈では最新の入力が入れ替わるので運ばない。前の発言を履歴として残すかは、Runner と B1 5.2 の運用の判断（U09 の T14-F7 の案に関係する）。

## 7. 外部の契約

- 記録の形式は変えていない【確認済み】：Journal、台帳の表（`budget_blocks` を含む）、連鎖、Results Store、`tasks.json`・`frozen.json`、`CompactionRecord` の型。
- 内部の API に足したもの：
  - `ExperimentHomePort.shared_blocks`・`JournalExperimentHome.shared_blocks`・`SqliteJournal.shared_blocks`・`sqlite_ledger.shared_blocks`。
  - `ExperimentBudgetError.scopes`。
- 変えた振る舞い：
  - 上の拒否のすべて。
  - 台帳の再開が、上限を超えた範囲の止めを残すこと。
  - `resume` が共有の範囲にも再開を当てること。
  - 圧縮の hash：選択で落とした時、`SELECT` の記録が入るので値が変わる。圧縮は製品の経路にまだ入っておらず、保存された hash は無い【確認済み：U07 の 5.2】。

## 8. 判断を仰ぐ点

1. **台帳の再開と UNEXPLAINED**：上限を超えない範囲では、UNEXPLAINED の止めも再開で消える（U02 の決定のまま）。決定 A は「旗と予約の超過」と書いているので、UNEXPLAINED を残すべきなら直す。
   - **【決定（U10 の指示）】U02 のままでよい。** 決定 A の文言に「説明のつかない差額による止めも、調べ終わった後の resume で解ける（上限を超えた範囲は除く）」を足す。WP2-08 3.1 で、resume は「オーナーが差額を調べ終わった」ことを示す op と決めてあるため。WP2-08 3.1 にも同じ文を足した（U10）。
2. **grant が無い時の TENANT・USER の止め**：今は、止まっているものはどれも拒みに数える（PERIOD と同じ）。ホームは実験ごとに 1 つなので、実害は無いと考えている【推測】。
