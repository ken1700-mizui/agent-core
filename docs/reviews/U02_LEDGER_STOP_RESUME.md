# U02 台帳の停止と再開（owner の操作）、T04-F3、U01 の残り（a・b・c）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝 `dev/post-sg1`。凍結の木は U01 の後の `2dd3002`。
> - 指示：設計担当の U01 の判断（1〜5）と U02 の指示。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】は U01 と同じ。

## 1. 要約

- **判断 1（停止が届かない a・b・c）**：owner の新しい台帳の操作 `SetBudgetStop`（scope を止める・再開する。`stopped` の真偽で 1 種類）を足した。既存の op の形は変えていない。実験の停止は、この op で今のホームの台帳に止め（`budget_blocks`）として入る。
  - (a) 閉じたホームが後から止まった：`sync_stops`（新しい関数）が、連鎖のどのホームの止めも今のホームに当てる。
  - (b) 止まった元のホームの保留が運んだ額以下で確定：`resolve` が記録し、その前に今のホームを止める（U01 の `ORIGIN_BLOCKED` の拒否をやめた）。
  - (c) 元のホームで精算してから `resolve` までの間：`sync_stops` が止める。
- **判断 3（再開）**：`resume`（新しい関数）が、止まっている全部のホームに `SetBudgetStop(stopped=False)` を当て、今のホームの上限を鎖からの絶対の値に戻す。再開はこの owner の op だけで起きる。調べ終わった後の手順は `WP2-08_COST_ENGINE.md` 3.1。
- **判断 4（T04-F3）**：`check_chain` が、止まったホームがあれば `EXPERIMENT_STOPPED`、確定＋保留が実験の上限を超えれば `OVER_EXPERIMENT_CAP` を出し、完了にしない。
- **判断 2・5（文書）**：WP-09 4.6、D 10.2 の表、`WP2-08_COST_ENGINE.md`（3.1、5 章、6 章の 10）を直した（5 章）。
- U01 の鎖から導く停止（`_stopped`）と `EXPERIMENT_STOPPED`・`ORIGIN_BLOCKED` は、台帳の止めに置き換えた。U01 の試験 3 件の期待を変えた（2.3）。
- code の commit `1db9982`。試験は新しい 25 件（`tests/unit/test_u02_ledger_stop_resume.py`）。変異は 20 件で、両 UID とも 20 件 KILLED。回帰は両 UID で 6326 passed。

## 2. 再現・訂正・試験・変異の表

| 項目 | 再現（凍結の `2dd3002`、両 UID、`u02_repro.py`） | 訂正 | 試験（`test_u02_ledger_stop_resume.py`） | 変異 |
|---|---|---|---|---|
| owner の停止・再開の op | （op が無い） | `types/ledger.py` に `SetBudgetStop`（`OWNER_OPS`、`LedgerOp` の和に足した）。`sqlite_ledger._budget_stop`：止めは `budget_blocks` に行（理由 `OWNER_STOP`、`reservation_id` の列に証拠の digest）を足し、scope の未使用の permit と受領を取り消す。再開は scope の止めをすべて消し、止めが無ければ `SCOPE_NOT_STOPPED`。どちらも監査（`BUDGET_STOP`・`BUDGET_RESUME`） | `test_an_owner_stop_refuses_new_reservations_and_is_audited`、`..._revokes_the_scopes_outstanding_permits`、`test_an_owner_resume_lifts_every_block_of_the_scope`、`test_a_resume_without_a_stop_is_refused`、`test_only_the_resume_lifts_a_stop`（上限の変更と再起動の後も止まったまま）、`test_a_forged_foreign_or_replayed_stop_or_resume_is_refused`、`test_the_op_is_not_accepted_on_another_path`、`test_stopped_is_a_strict_bool`（4） | S1〜S7 |
| (a) 閉じたホームが後で止まる | h1 を閉じた後に h1 の確定に UNEXPLAINED。h2 は `admit_trial` で残り 9700、台帳も 1,000 の予約を受け入れる | `sync_stops` | `test_a_closed_home_stopped_later_stops_the_tip`、`test_a_stop_reaches_every_later_home`（h1 の止めを h3 に）、`test_sync_stops_needs_every_home` | X4〜X6 |
| (b) 止まった元のホーム、運んだ額以下 | `resolve` は `ORIGIN_BLOCKED`、h2 は受け入れ続ける | `resolve`：元のホームが止まっているか、運んだ額より上で確定したら、記録の前に今のホームを止める | `test_a_stopped_origin_settled_below_the_hold_stops_the_tip`、`test_a_hold_settled_above_its_amount_stops_the_tip_even_after_the_origin_resumed`、`test_the_tip_stops_before_the_resolution_is_recorded` | X1〜X3 |
| (c) 精算から `resolve` まで | h1 で 1,500 に精算（OVERRUN）、`resolve` の前は h2 が受け入れる | `sync_stops` | `test_an_origin_overrun_before_resolve_stops_the_tip` | X4・X5 |
| 再開と止まった今のホーム | — | `resume`。`repair` は止まった今のホームの上限を使った分に下げる（判断 5 の例外）。`admit_trial` は上限の比べより先に止めを見る | `test_a_stopped_tip_has_no_successor_until_the_owner_resumes`、`test_nothing_but_the_owners_resume_lifts_the_stop`、`test_a_resume_in_the_tip_only_is_undone_by_the_origins_stop`、`test_no_stop_without_a_block` | X7〜X10 |
| T04-F3 `check_chain` | 1 つのホームで 12,000 に精算（上限 10,000、止まっている）：`completable=True mismatches=()` | `EXPERIMENT_STOPPED`、`OVER_EXPERIMENT_CAP` | `test_check_chain_reports_a_stop_and_a_total_above_the_cap`、`..._a_stop_alone`、`test_a_total_at_the_cap_is_complete`（ちょうど 10,000 は完了） | X11〜X13 |

### 2.1 再現の出力【実験】

`scripts/run_repro2.sh` で `repro/U02/u02_repro.py` を、凍結の `2dd3002` の clone（`/opt/w4/frozen2/W0`・`W1000`）と直した木で走らせた。両 UID の出力は同じ（`cmp`）。

| 場合 | 凍結の `2dd3002` | 直した木 |
|---|---|---|
| (a) | h2：`admit_trial: OK -> 9700`、台帳の試行も受け入れ。`check_chain` は `SETTLED_MISMATCH`・`UNRESOLVED_HOLDS`（停止は出ない） | `sync_stops -> True`、h2 は `blocked=True cap=0`、`admit_trial` は `LEDGER_BLOCKED`、台帳は `BudgetBlockedError: EXPERIMENT`。`check_chain` に `EXPERIMENT_STOPPED` |
| (b) | `resolve` は `ORIGIN_BLOCKED`、h2 は受け入れ | `resolve` は記録（delta 650）、h2 は止まり、拒否。`check_chain` は `EXPERIMENT_STOPPED` |
| (c) | `resolve` の前、h2 は受け入れ | `sync_stops` で h2 が止まり、拒否 |
| T04-F3 | `completable=True mismatches=()`（12,000／上限 10,000） | `completable=False mismatches=('EXPERIMENT_STOPPED', 'OVER_EXPERIMENT_CAP')` |

### 2.2 凍結の木での新しい試験【実験】

`scripts/red.sh`（凍結の `2dd3002` の新しい clone に試験の file を写し、両 UID）：
- `test_u02_ledger_stop_resume.py`：両 UID とも集める段で `ImportError: cannot import name 'SetBudgetStop'`（rc 2）。op も関数も無いので、個々の試験は走らない。凍結の木での振る舞いは 2.1 の再現で示した。
- 変えた U01 の試験（`test_u01_budget_overrun.py`）：両 UID とも 3 failed、41 passed。赤の 3 件は 2.3 の 3 件。

### 2.3 既存の試験の変更（U01 の試験 3 件）

基準は下げていない（どれも拒否されることを求める。拒否の形が台帳の止めに変わった）。
- `test_an_overrun_settled_in_the_origin_stops_the_tip`：`EXPERIMENT_STOPPED` → `LEDGER_BLOCKED`。台帳の拒否は `BudgetExceededError`／`CounterCapExceededError` → `BudgetBlockedError`。今のホームの `blocked` が真であることを足した。
- `test_the_stop_reaches_a_later_successor`：`EXPERIMENT_STOPPED` → `LEDGER_BLOCKED`。
- `test_a_blocked_origin_without_an_overrun_is_not_resolved` → `..._stops_the_tip`：U01 は解決を拒んだ（実験は完了できないが、今のホームは受け入れ続けた）。U02 は解決し、今のホームを止める（`LEDGER_BLOCKED`、上限 0、`check_chain` に `EXPERIMENT_STOPPED`）。より閉じた側。

## 3. 変異の試験【実験】

`mut/mutate.py` で `mut/muts_u02.py` の 20 件を、`test_u02_ledger_stop_resume.py` と `test_u01_budget_overrun.py` に対して、両 UID で 1 回ずつ。**仕様 20 件、各 UID の記録の KILLED 20 件**（数えて突き合わせた）。

| 名 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| S1 | 止めの行を足さない | KILLED | KILLED |
| S2 | 止めで permit を取り消さない | KILLED | KILLED |
| S3 | 止めの無い再開を受け入れる | KILLED | KILLED |
| S4 | 再開で何も消さない | KILLED | KILLED |
| S5 | 再開を止めとして監査する | KILLED | KILLED |
| S6 | op を独立の経路（standalone）で受け入れる | KILLED | KILLED |
| S7 | 止め・再開を監査しない | KILLED | KILLED |
| X1 | `resolve` が止まった元のホームを見ない | KILLED | KILLED |
| X2 | `resolve` が運んだ額より上の確定を見ない | KILLED | KILLED |
| X3 | `resolve` が記録の後に止める | KILLED | KILLED |
| X4 | `sync_stops` が止めない | KILLED | KILLED |
| X5 | `sync_stops` が上限を下げない | KILLED | KILLED |
| X6 | `sync_stops` が最後の 2 つのホームしか見ない | KILLED | KILLED |
| X7 | `resume` が鎖の上限に戻さない | KILLED | KILLED |
| X8 | `resume` が今のホームしか再開しない | KILLED | KILLED |
| X9 | `repair` が止まった今のホームの上限を鎖の値に戻す | KILLED | KILLED |
| X10 | `admit_trial` が止めを上限の比べの後に見る | KILLED | KILLED |
| X11 | `check_chain` が止めを見ない | KILLED | KILLED |
| X12 | `check_chain` が上限の超えを見ない | KILLED | KILLED |
| X13 | 境目：上限ちょうどを超えとする | KILLED | KILLED |

- **最初の回の生き残り 1 件**：最初の版の S7 は「`stopped` を strict にしない」（`Field(strict=True)` を外す）で、両 UID で生き残った。`FrozenModel` は全部の欄が `strict=True` なので同値の変異【確認済み：`types/base.py` を読んだ】。code の重複した指定を消し（`stopped: bool`、strict は `FrozenModel` による）、S7 を「監査しない」に差し替えて、20 件をもう一度走らせた。最初の回の記録（19 KILLED、1 SURVIVED）と仕様も証拠に残した。

## 4. 回帰と静的な検査【実験】

- 木：`1db9982` の git clone 2 つ。印と走らせ方は U01 と同じ（背景で順に、`sigdfl.py`）。
- 結果：UID 0 は 6326 passed、141 deselected（512.35 s）、rc 0。UID 1000 は 6326 passed、141 deselected（495.99 s）、rc 0。JUnit は両 UID で tests 6326、failures 0、errors 0、`test_u02_ledger_stop_resume` は 25 件。U01 の後の 6301 に新しい 25 件を足した数と一致する。記録の先頭の `SigIgn` は `0000000001001000`。
- 静的な検査（`static.sh`、`1db9982` の clone）：ruff format --check（405 files already formatted）・ruff check・mypy（405 source files）・`PYTHONPATH=src lint-imports`（10 kept）・`secret_scan` の worktree・index・commit、すべて rc 0。commit の前に `--mode index`、後に `--mode commit --rev HEAD` も rc 0。
- 守るもの：守るクラスは `ast_protected.py c15d399` で 11 SAME。`tests/prototypes/c6_foundation/` と `tests/support/` の e6 の 7 file は `git diff c15d399` で差分なし【確認済み】。`tests/support/` は変えていない。

## 5. 文書の直し（判断 2・3・5）

| 文書 | 節 | 直したこと |
|---|---|---|
| `docs/design/phase-1/WP-09_SAFETY_COST.md` | 4.6 予約と照合 | 「途中の使用量は下限として記録する」の下に、保留は押さえた額と下限の大きい方、下限が押さえた額を超えたら OVERRUN を記録し新しい予約を止める、を足した（判断 2） |
| `docs/design/phase-0/D_EVALUATION_COST.md` | 10.2 費用の台帳と、状態の遷移（D-R05）の「それぞれの場合の扱い」の表の「ストリーミングの途中で切れた」の行 | 「`hold` は上限の見積もりのまま」を「上限の見積もりと下限の大きい方」に直し、OVERRUN の扱いを足した（判断 2） |
| `docs/design/phase-2/WP2-08_COST_ENGINE.md` | 3.1（新しい節）、5 章、6 章の表の 10 | 停止と再開の表、原則の例外（止まった今のホームの上限、判断 5）、再開は owner の op だけ、調べ終わった後の手順（判断 3）。5 章に「別のホームの停止は `resolve` か `sync_stops` まで届かない」。6 章に「試行の前に `sync_stops`」 |

- 同じ趣旨の文が `docs/design/phase-0/E_INTEGRATION.md` の 3 章の表（246 行、「ストリーミングの途中の切断」の行：「費用の `hold` は上限のまま」）にもある。判断 2 の対象（WP-09・D）の外なので変えていない（7 章の 2）。

## 6. 外部の契約

- 足したもの：owner の op `SetBudgetStop`（`op="set_budget_stop"`、`scope_type`・`scope_id`・`stopped`・`evidence_ref`）。判断 1 で許された 1 種類。既存の op の形、台帳と journal の schema（`JOURNAL_SCHEMA_VERSION` 8）、ホームの鎖の記録の形式は変えていない【確認済み】。監査の action に `BUDGET_STOP`・`BUDGET_RESUME` が増えた（既存の `STOP`・`RESUME` の照合には入らない）。
- 足した関数：`experiment_budget.sync_stops`・`resume`。既存の関数の引数と戻り値の形は変えていない。
- 変えた振る舞い：`resolve` は `ORIGIN_BLOCKED` で拒まず、今のホームを止めて記録する。`admit_trial` は止めを上限の比べより先に見る（止まった今のホームでは `LEDGER_CAP_MISMATCH` でなく `LEDGER_BLOCKED`）。`check_chain` の新しい理由 2 つ。U01 の `EXPERIMENT_STOPPED`（`admit_trial`・`close` の理由）は無くなった。
- CLI（`agent_core_cli/environment.py`）の `NEW_WORK_OWNER_OPS`（容量が足りない時に拒む owner の op）には `SetBudgetStop` を入れていない。CLI はこの op を出さない【確認済み：grep】。

## 7. 未確認の項目と判断を仰ぐ点

1. **`sync_stops` は呼ばれた時だけ効く**：別のホームの止めは、`resolve` か `sync_stops` が呼ばれるまで今のホームに届かない。`admit_trial` の形（引数）を変えずに閉じるため、WP2-12 の Runner が試行ごとに `sync_stops` を呼ぶことを、統合の条件（`WP2-08_COST_ENGINE.md` 6 章の 10）にした。この形でよいか。【提案】WP2-12 の受入の条件に入れる。
2. **E_INTEGRATION.md の同じ文**（5 章の末尾）を直すか。
3. **再開は止めを全部消す**：再開の op は scope の止めをすべて消す（OVERRUN・UNEXPLAINED の止めも）。止めの理由ごとの再開は作っていない。監査には残る。
4. **CLI の容量の制限**：再開（`stopped=False`）は新しい仕事を許す op だが、CLI の `NEW_WORK_OWNER_OPS` の外。CLI が実験を扱うときに入れるか【推測：今は不要】。
5. 実の Runner、実の請求は無い。合成の XTU だけで確かめた。費用は $0。
