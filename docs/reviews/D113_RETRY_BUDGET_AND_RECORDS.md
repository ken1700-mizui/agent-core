# D113：やり直しの上限と記録（T11-F1 の時間の上限、T23-F3、OWNER_DECISIONS への記録）

> 文書の状態：**DRAFT**（実装した agent 自身の確認。独立の審査ではない）
> 日付：2026-12-06。対象：`impl/phase-2-evaluation`（A、`492459b` から）と `dev/weekend-e6-development`（B、`68286ec` から）。
> 指示：D113（D112 の 11 章の判断の反映）。

## 0. 要約

- **作業 1（T11-F1）**：一つの操作のやり直しの合計の時間に上限 `RETRY_BUDGET_MS = 3_000`（3 秒）を設けた。上限を超えたら残る失敗を記録して閉じた側（SANDBOX_FAILURE）にする。やり直しの前ごとに、ほかの受領の迫った期限を先に強制する（`_enforce_due`）。値は仮（OD-87-10、B8 の前に決める）。
- **作業 2（T23-F3）**：C02 の T23 の報告にある、ほかの非 ASCII の mac の箇所（liveness file、P2 の実行の記録の entry と head、実験の家の chain）で、64 桁の小文字 16 進でない mac を形の不正として比較の前に拒否する（D112 の T23-F1 と同じ）。
- **判断 6 の T01 の三点**：意味を変えずに WP-09 の 2.3 に書き、試験で固定した（`dir/**` は `dir` そのものに当たらない、正確な path は下を拒否しない、`.` の区間は文字列で照合し、資源の path の `.` の区間は file broker が拒否する）。
- **J1 の結論**：E-6 の J1（1 秒以内に止める）は **DS の cgroup.kill（DS の記録の出来事）だけで決まる**。P2 の watchdog には頼らない（3 章）。
- **作業 3（記録）**：OWNER_DECISIONS.md に D113-1〜D113-6 を足し、D78・D85・D111 の文書を直し、STATUS に追跡の行を足した（6 章）。
- 外部の契約（IPC の形、拒否の符号、記録の形式、設定の書式、`status`）は変えていない。守るクラスと C6-A の試作は AST で `492459b` と同一。

## 1. D112 の判断の反映（11 章）

| 判断 | 反映 |
|---|---|
| 1. T11-F5：非 ASCII の名前の出力は拒否のまま | 変えていない。E-6 の仕様（`docs/reviews/D57_E6_PLAN_FINAL_CORRECTIONS.md` の 14 章、D113 の追記）に、ASCII の名前だけを使うと書いた。直すのは延ばし、STATUS で追跡する（6.4） |
| 2. T11-F1：E-6 の前に直す | 作業 1（2 章） |
| 3. T07-F2 の残り（記憶、再起動の後の再生、登録の数に比例する `status()`）を E-6 では許す | STATUS で Phase 4 の前に直す項目として追跡する（6.4） |
| 4. T01 の読み戻しは閉じた側のまま | 本番の記録はまだないので移行はしない。WP-09 の 2.3 と STATUS に記録した |
| 5. `backend_unhealthy` などを `status` に出さない | IPC の契約は変えない。情報は記録（`backend_errors`）とログに残す。STATUS で追跡する |
| 6. T23-F3 を直す。T01 の三点を書く | 作業 2（4 章）と 5 章 |

## 2. 作業 1：やり直しの合計の時間の上限（T11-F1）

### 2.1 作り

`src/agent_core_broker/server.py`：

- `BACKEND_ATTEMPTS = 3`（D112）と `RETRY_BUDGET_MS = 3_000`（D113、仮の値）。
- `_backend`：
  - 最初の試みは Docker 自身の timeout（既定 10 s。停止は grace＋15 s）で上限がある。予算には数えない（予算は「やり直し」の合計）。
  - やり直しの前ごとに `_enforce_due()` を呼び、その後で予算が残っていなければ「the retry budget is spent」を記録して止める（SANDBOX_FAILURE）。
  - やり直しは `sandbox.time_limit(left)` の中で行い、Docker の client は各呼び出しの timeout を残りの時間に切り詰める。使った時間を予算から引く。
- `_enforce_due`：ほかの受領のうち期限が切れたものに、observe 1 回と stop 1 回だけ試す（やり直さない。sandbox を直接呼ぶので入れ子にならない）。observe に失敗しても閉じた側として stop を試す。失敗は記録し、`backend_unhealthy` を立てる（START は DEADLINE_UNAVAILABLE で拒否が続く）。
- `_tick`：期限の切れたものを先に、次に残りの時間の短い順に並べる。各受領の期限は、その順が来た時点で判定する。tick の中で既に扱った受領（`_handled`）は飛ばす。最後にもう一度 `_enforce_due()` を呼ぶ（tick の間に期限になったもの）。

`src/agent_core_broker/docker_api.py`：`time_limit(seconds)`（thread ごと、入れ子は短い方、抜けると外の上限に戻る）、`_timeout_for`（残りが 0 以下なら接続せずに DockerError）。`docker_backend.py`・`fake.py`：`time_limit` を足した（偽物は何もしない）。

### 2.2 時間の上限の意味（主張の範囲）（D118 で測った値に合わせて直した）

**直す前の主張と、測った値（P115）。** D113 の版はここに「迫った期限の待ちは、ほかの操作の試みの 1 回分まで」「強制の試みは予算の外」と書いた。P115 の `d113_delay.py`（偽の時計。Docker の呼び出しは Docker 自身の timeout まで掛かる）で測ると、D113〜D117 の木（369f182）では次のとおりで、この主張は成り立っていなかった：

| 場合 | 最初の tick／要求 | victim の停止まで |
|---|---|---|
| C2 1 つ詰まる（期限切れ、grace 0） | tick 31 s | 10 s |
| C3 1 つ詰まる（期限切れ、grace 60 s） | tick 91 s | 10 s |
| C5 5 つ詰まる（期限切れ、grace 60 s） | tick 431 s | 350 s |
| C6 STATUS、1 つ詰まる | 要求 26 s | 0 s |
| C7 STATUS、5 つ詰まる（期限切れ） | 要求 1294 s | 350 s |
| C8 STATUS、3 つ詰まる | 要求 52 s | 0 s |

原因は、期限の強制（`_enforce_due`・`_stop_if_due`）が予算の外で、各呼び出しが Docker 自身の timeout（observe 10 s、stop は grace＋15 s）まで掛かったこと（P115-N1）、要求の経路の全体に上限がなかったこと（P115-N3）、`time_limit` が socket の操作ごとの timeout でしかなかったこと（P115-N2。1 byte ずつ答える daemon で `time_limit(1.0)` の呼び出しが 28.42 s）。

**D118 の後の主張（仮の値。`D118_TIME_BOUNDS_AND_CLEANUP.md`）。**

- 期限の強制は、tick（または要求）ごとに合計 `DUE_BUDGET_MS`（3 s）まで、受領ごとに `DUE_TRY_MS`（1 s）まで。observe と stop は `time_limit` の下で行う。予算を使い切った後は強制せず、次の tick に回す（その間は START を拒否する）。同じ tick（要求）で一度試した受領は飛ばす。
- 要求の経路（`handle` の `_tick`＋`_answering`）の全体は `REQUEST_BUDGET_MS`（3 s）まで。P1 の client の timeout（5 s）より短いので、P1 は理由（SANDBOX_FAILURE など）を 5 s の内に受け取る。要求の前の tick は `REQUEST_TICK_MS`（1 s）で打ち切り、残りは裏の watchdog の tick（1 s ごと）に回す。
- `time_limit`（と Docker 自身の timeout）は呼び出し全体の締め切り。送受信の前ごとに残りの時間を測り直し、0 以下なら打ち切る（P115-N2）。
- 裏の watchdog の tick も、lock を持つ間の全体を `TICK_BUDGET_MS`（1.5 s）までにした（収まらない仕事は次の tick。observe に失敗した受領は次の tick でほかの後に回す）。要求は lock を最大 1.5 s 待ち、自分は 3 s までなので、合わせて 4.5 s で P1 の 5 s に収まる。
- 期限の強制の observe は受領の時間の半分までにした。observe が詰まっても、閉じた側の stop に時間が残る。
- 新しい木で測った値（同じ `d113_delay.py` と、victim が止まるまで tick を続ける版 `d118_delay.py`。仮想の秒で、1 s 未満は切り上げて表示）：

| 場合 | 最初の tick／要求 | victim の停止まで |
|---|---|---|
| C1 1 つ詰まる（期限内） | tick 1.5 s | 0 s |
| C2 | tick 1 s | 1 s |
| C3 | tick 1 s | 1 s |
| C4 5 つ詰まる（期限内） | tick 1.5 s | 0 s |
| C5 | tick 1.5 s | 6 s（tick 3） |
| C6 | 要求 3 s | 0 s |
| C7 | 要求 3 s | 9 s（tick 4） |
| C8 | 要求 3 s | 0 s |

- 期限の切れた受領が詰まるとき、victim の停止は、ほかの詰まった受領の数に比例して遅れる（C5・C7。1 tick に 1〜2 受領）。上限は（詰まった受領の数＋1）×（`TICK_BUDGET_MS`＋周期 1 s）程度。仮の値（OD-87-10）として STATUS で追跡する。
- 実の Docker で合計が上限に収まるかは、socket の対（daemon の代わり）でしか確かめていない（未確認の項目、9 章）。

### 2.3 試験（先に失敗で再現）

新しい試験 `tests/unit/test_d113_retry_budget.py`（44）。凍結した `492459b` の木で、両 UID で失敗を再現してから直した（4.3 の表の合計）。主な試験：

- 予算：`test_the_retries_of_one_request_operation_end_within_the_budget`、`test_the_retries_in_a_tick_end_within_the_budget`、`test_a_retry_never_starts_once_the_budget_is_spent`、`test_a_transient_error_within_the_budget_is_still_retried`、`test_real_time_the_retries_end_within_the_budget_and_others_are_not_held`（実の時間）。
- 強制を止めない：`test_an_expired_execution_is_stopped_before_another_executions_retries`、`test_a_deadline_reached_during_another_executions_retries_is_enforced_before_the_next`、`test_a_request_that_retries_first_stops_other_expired_executions`、`test_the_delay_of_another_deadline_is_bounded_by_one_try`、`test_the_other_executions_are_tried_once_before_a_retry_not_retried`、`test_a_deadline_that_falls_due_during_the_last_retry_is_enforced_in_the_same_tick`、`test_a_deadline_reached_while_the_tick_works_is_judged_when_its_turn_comes`、`test_a_failed_enforcement_between_retries_is_recorded_and_keeps_starts_refused`、`test_an_expired_execution_that_cannot_be_observed_is_stopped_between_retries`、`test_an_execution_that_expires_during_its_own_retries_is_stopped_before_the_next`。
- client：`test_the_docker_client_shortens_every_timeout_to_the_time_limit`、`test_a_spent_time_limit_refuses_the_call_without_connecting`、`test_both_sandboxes_offer_the_time_limit`。

**試験の訂正（直す前のコミットの前に行った）**：最初は状態の要求を一つの操作として数えていたが、`handle()` は要求ごとに `_dispatch` の前に `_tick` を走らせるので、状態の要求は二つの操作（tick の observe と要求自身の observe）になる。試験を操作ごとの確認と「全体 ≤ 操作の数 ×（費用＋予算）」に直した。要求を弱めたのではなく、数え方を作りに合わせた。

## 3. J1 の結論

- E-6 の J1 は `tests/support/e6_evidence.py` の `judge_j1` が、**DS の記録の出来事だけ**（同じ受領の登録・KILL_REQUESTED・KILLED、同じ boot、記録した cgroup の ino、`same_cgroup_empty` の確認）から Q＋J＋L＋E ≤ 1 s を判定する（D57 の 6.5・6.8）。
- DS の強制は B（期限）で cgroup.kill を書く。P2 の watchdog の停止は閉じる処理（closure）として数え、J1 の証拠にはならない。
- したがって J1 は **DS の cgroup.kill だけで決まり、P2 の watchdog に頼らない**。作業 1 の上限は、P2 の側の閉じる処理と START の拒否の遅れを縛るもので、J1 の判定は変えない。
- 実機での確認はしていない（E-6 は使っていない。未確認の項目）。

## 4. 作業 2：ほかの非 ASCII の mac の箇所（T23-F3）

### 4.1 直した箇所

| 箇所 | 直し | 結果 |
|---|---|---|
| `adapters/heartbeat_file.py`（liveness file） | `_MAC_FORM`（`[0-9a-f]{64}`）に fullmatch しなければ比較せずに `(None, False)` | UNAUTHENTIC |
| `agent_core_broker/record.py`（P2 の実行の記録、entry と head） | `_well_formed` で形を先に見る。「malformed MAC」と「no valid MAC」を分けた | ExecutionRecordError。P2 は落ちずに RECORD_UNAVAILABLE で起動する |
| `adapters/sqlite_home_chain.py`（実験の家の chain の `_checked`） | 型と形を先に見る | ChainIntegrityError（「malformed MAC」） |

前は、非 ASCII の mac が `hmac.compare_digest` に入って TypeError になり、各所の型のある完全性の結果を抜けていた（P2 は RECORD_UNAVAILABLE で起動するのではなく、起動に失敗していた）。

### 4.2 直していない箇所（範囲の外）

- **新しい所見（直していない）**：`safety/approval.py` の `verify_ledger_mac`（`sqlite_journal.apply_owner_ledger` から）は、非 ASCII の `owner_mac` で TypeError を上げる（OwnerAuthorizationError にならない）。C02 の T23 の報告の箇所の外なので、この指示の範囲では直さず記録した。STATUS で追跡する。
- 別に追跡している箇所：supervisor の `record.py:795`（T09-F1）、`diagnostic.py:581・603`（D89）。

### 4.3 再現・直し・試験・変異の表（作業 1・2）

試験：`test_d113_retry_budget.py`（44）、`test_d113_stored_macs.py`（47）。凍結 `492459b`（`/tmp/d113/trees/f492`）と直した後（wt-a）。

| 項目 | 凍結で再現（UID 0／1000） | 直した後（UID 0／1000） | 変異 |
|---|---|---|---|
| 作業 1：`server.py` | 38 failed（両 UID 同一） | passed | 21 のうち 20 を検出。生き残り E-b（下） |
| 作業 1：`docker_api.py` | （上に含む） | passed | 6/6 |
| 作業 1：`docker_backend.py` | （上に含む） | passed | 1/1 |
| 作業 2：record（entry・head） | 36 failed のうち 21 が `TypeError: comparing strings with non-ASCII`、残りは文言と P2 の起動の確認 | passed | 5/5 |
| 作業 2：chain | （同上） | passed | 3/3 |
| 作業 2：heartbeat | （同上） | passed | 2/5。生き残り H-b・H-c・H-d（下） |
| 合計 | **74 failed／17 passed**（両 UID 同一） | **91 passed**（両 UID） | |

生き残った変異（同等なもの）：

- E-b「最初の試みの前にも強制する」：要求より厳しい変種で、要求と同等（要求は「やり直しの前ごと」）。受け入れた。
- H-b（isascii だけ）・H-c（大文字を許す）・H-d（前方一致）：`read()` の外から区別できず、形を通っても `compare_digest` が拒否するので結果は同じ（UNAUTHENTIC）。同等。

変異の後に、届かない・冗長なコード（`skip` の引数、`_receipt_of`、`_enforcing` の guard、tick の中の状態の確かめ直し）を除き、試験を 5 本足し、記録の文言を分けた。

判断 6 の試験 `test_d113_deny_pattern_meaning.py`（7）は意味を固定するもので、凍結の木でも 7 passed（意味を変えていないことの確認）。

## 5. 判断 6：T01 の三点

`docs/design/phase-1/WP-09_SAFETY_COST.md` の 2.3 に書いた（意味は変えていない）：

1. `dir/**` は `dir/` の下のすべてに当たり、`dir` そのものには当たらない。
2. 正確な path はその path だけに当たり、下のファイルを拒否しない。
3. `.` の区間は正規化しない（文字列で照合）。資源の path の `""`・`.`・`..` の区間は、照合の前に file broker（`split_target`）が PATH_INVALID で拒否する。pattern の `.` の区間は `RelPath` が受け付けるが、その文字列にだけ当たる。

T01 の読み戻しは閉じた側のまま（判断 4）。本番の記録はまだないので移行はしない。

## 6. 作業 3：記録

### 6.1 OWNER_DECISIONS.md に足した行

| 行 | 中身 |
|---|---|
| D113-1 | Claude Code の三つの役割（① 本開発、② 軽い審査と先行の開発、③ 審査と点検）と、判断の設計担当の Claude への委任。push・正式な受入・費用・規則の変更はオーナーの指示のときだけ |
| D113-2 | 中間の審査は Claude（③）。Codex は各 Phase の終わりと B5 だけ（開発はしない） |
| D113-3 | C1〜C5 の受入（STATUS の記録の写し）。C6-A（D105〜D111）と W29 の内部の（仮の）受入。根拠 df9ddb5・6adcb37・d55d442・402d2eb。Phase 2 の終わりの Codex の審査で覆りうる |
| D113-4 | 40 の条件の表と D104-01 の原文の喪失。会計の中断の確認は新しい表（Codex の 624、③ の 4644） |
| D113-5 | 証拠の保存の方針（agent-core-evidence の branch、main `cbf6b60` から、tar.gz・PROVENANCE.md・SHA256SUMS。binary の規則の検出は中身の走査で 0 なら許す） |
| D113-6 | Plan C の採用と 2026-12-06 のオーナーの判断。W49 の 7.2 の表（OD-W49-1・2・9・10・14・15・16・17・18）の写し、W49 のコミット `e727ec1` |
| 記録の経緯 | D113-1〜6 の出どころ（D113 の指示文）。private への移行は記録していない |

### 6.2 文書の直し

- D78 の 6 章の DR-2 に注記：「D72 の訂正（096103a）で既に解消していた。P108 の W-C0 で確認（agent-core-evidence claude/p108-evidence 00985c5）」。7 章の 2 にも同じ旨を書いた。
- D85 の 9.4 に範囲を足した（「未解決」は D85 の時点の正式な状態の記録。DR-2 の反例は D72 の訂正で解消済み。DR-1 は範囲の外）。
- D111 の 15 章 1 の文言（P110-01）：上げるかどうかは進行中の例外（主）が `Exception` かどうかで決まる。`_claim_status` は登録の側の拒否（`FoundationError`）だけを記録し、上げない。

### 6.3 確かめた参照

- `096103a` は A の「test(e6): D72 D71-06/07/08 P1 journal records, DIAG identity, verified bundle」。`00985c5` は agent-core-evidence の `origin/claude/p108-evidence`（「P108: W49 plan C route check and W-C0 DR-2 replay evidence」）。
- W49 の 7.2 の表は `git show e727ec1:docs/reviews/W49_PLAN_C_SG1_ROUTE.md` から写した。

### 6.4 STATUS に足した追跡の行

- T11-F5：非 ASCII の名前の出力は拒否のまま。E-6 の仕様は ASCII の名前だけ。直すのは延ばした。
- T07-F2 の残り（記憶・再生・`status()`）と、作業 1 の要求ごとの上限の残り（生きている受領の数に比例）：Phase 4 の前に直す。
- `backend_unhealthy` などは `status` に出さない（記録とログに残す。IPC の契約は変えない）。
- T01 の読み戻しは閉じた側のまま、移行なし。
- 新しい所見 `verify_ledger_mac`（4.2）。

## 7. 守ったこと

- 守るクラス（Budget、_Ledger、OwnershipRegistry、_Claims、_Gate、_running、_exclusive、_invocation）と C6-A の試作は変えていない（AST で 11/11 同一）。
- 有料の API、実のモデル、外部の VM、E-5／E-6、validation／holdout、特権の試験、deploy は使っていない。Docker は偽物で確かめた。
- E-5 の受入の結果（893f4e6）を変えた後のコードに広げない。
- 外部の契約は変えていない（止めて報告する点はなかった）。

## 8. 回帰と静的な検査

結果は 8.1 に記す（両 branch、両 UID、`-W error::ResourceWarning`、fd の上限は既定、UID 0 の basetemp は root 所有の 0700）。

### 8.1 結果

| 確認 | A（UID 1000／0） | B（UID 1000／0） |
|---|---|---|
| 既定の試験の集合（D112 の集合＋D113 の 3 本） | 2081 passed／2081 passed | 2204 passed／2204 passed |
| D80 の組（B） | — | 2 passed／2 passed |
| C6-A の全試験（`tests/prototypes/c6_foundation`） | 1082 passed／1082 passed | 1082 passed／1082 passed |
| `test_wp2_02_broker_process.py`（既知の失敗の確認） | 6 passed／6 passed | 6 passed／6 passed |

- 既知の失敗 `test_wp2_02_broker_process.py::test_a_peer_of_another_uid_is_refused_by_p2` は出なかった。
- 静的な検査（A・B）：`ruff format --check`（A 390・B 437 files）、`ruff check`、`mypy`（A 390・B 437 source files）、`PYTHONPATH=src lint-imports`（10 kept, 0 broken）、`tools/secret_scan.py`（worktree・index・commit）。すべて通った。
- 守る定義の AST：A は `492459b`、B は `68286ec` と比べて 11/11 同一。`tests/prototypes/` の差分は無い。
- 回帰は作業 1・2 と判断 6 のコミットの後の木で走らせた（作業 3 は文書だけ）。

## 9. 未確認の項目

- 実の Docker で、`time_limit` による切り詰めで一つの操作のやり直しの合計が 3 s に収まるか（socket の各操作ごとの timeout のため、厳密な合計は確かめていない）。
- 実機の DS の cgroup.kill で J1 が満たされるか（E-6 は使っていない）。
- 予算と回数の本番の値（OD-87-10、B8 の前に決める）。

## 10. コミットと証拠

| 順 | A（`impl/phase-2-evaluation`、親 `492459b`） | B（`dev/weekend-e6-development`、親 `68286ec`） | `git patch-id --stable` |
|---|---|---|---|
| 1 作業 1（T11-F1） | `6d09b27` | `88893cf`（`cherry-pick -x`） | `02026c8b522e`（A・B 一致） |
| 2 作業 2（T23-F3） | `cd4e012` | `3c5323c`（`cherry-pick -x`） | `8af78247db2f`（A・B 一致） |
| 3 判断 6（T01 の三点の試験と WP-09 の 2.3） | `dc75114` | `3c6da51`（`cherry-pick -x`） | `8b41be6eb739`（A・B 一致） |
| 4 作業 3（記録、文書だけ） | この文書のコミット | A の 4 の `cherry-pick -x`。STATUS は B の版から作り直し、OWNER_DECISIONS は B の版に同じ行を足した | （STATUS と OWNER_DECISIONS が branch ごとに違うので一致しない） |

- B の OWNER_DECISIONS.md には、以前から D72・D74 の行が無い（A との既存の違い。この作業では変えていない）。D113-1〜6 は B の版の末尾の行の後に足した。
- push は、remote が `492459b`（A）・`68286ec`（B）のままであることを確かめてから、通常の push で行う。CI は起動しない。
- 証拠は agent-core-evidence の `claude/d113-evidence`（main `cbf6b60` から）に保存する（tar.gz・`PROVENANCE.md`・`SHA256SUMS`）。枝の SHA は報告に記す。
