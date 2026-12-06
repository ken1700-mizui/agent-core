# D78：D77 の残りの訂正（A と B）

> 文書の状態：**DRAFT**（開発者の記録。独立の受入ではない）　作成：2026-12-03
>
> 対象：D78 の指示（D77 の予備審査：A は CONDITIONAL_PASS、B は FAIL。HIGH 0、MEDIUM 1（必須）、LOW 2）。
> E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。この文書は独立の PASS を宣言しない。

## 1. 起点と結果のコミット

| 項目 | 値 |
|---|---|
| A の起点 | `impl/phase-2-evaluation` @ `cd9d962e607325d620b0adff53c89a7b725100d1`（リモートと一致を確認） |
| B の起点 | `dev/weekend-e6-development` @ `9344e2a7308c434ddf2969cf9e9c734e1b5fc6fd`（リモートと一致を確認） |
| 保存する参照 | `39d929f7906b9afecfac653718cd5003ff2886f4`（変更していない） |
| A のコミット | 共有の訂正 `609e96f`（親 `cd9d962`）、その後にこの文書のコミット |
| B のコミット | `609e96f` の `cherry-pick -x`、B 固有の訂正、文書のコミット（この B の写しの 10 章に記録） |
| push・merge | していない（別の許可を待つ） |

D77 の審査の本文は、要約（指摘の番号・場所・要求）としてだけ受け取った。D77-01 と D77-02 は、指示に書かれた場所とテストで反例を再現してから訂正した。D77-03 は「動的な操作の経路での、繰り返される finalization と誤りの報告」という記述だけから、コードを読んで欠陥を特定した（3 章）。**特定した欠陥が審査者の意図した反例と同じであることは、未検証の項目**として残す。

## 2. 指摘の状態

状態の区分：「実装で訂正し、合成の回帰で確認」＝この記録の範囲での開発者の確認。独立の確認（D79 の予備審査）は済んでいない。

| 指摘 | 重さ | 枝 | 状態 |
|---|---|---|---|
| D77-01 finalization の順序 | MEDIUM（必須） | B | 実装で訂正し、合成の回帰で確認。元の反例は訂正前 PASS、訂正後 FAIL |
| D77-02 SQLite の資源の寿命 | LOW | A（共有）＋ B | 実装で訂正し、接続を直接数えて確認（5 章） |
| D77-03 例外のときの finalization | LOW | B | 実装で訂正し、合成の回帰で確認。欠陥の特定は 1 章の未検証の項目を伴う |

## 3. 根本原因と訂正

### D77-01（B）`tests/support/e6_lifecycle.py` の `_finalization_order`

- 原因：D76 は時刻の包含（`[finalization.started_ns, completed_ns]`）だけを検査していた。凍った時計（または粗い時計）ではすべての時刻が等しい。D75-C の元の反例（最終の読み取りを finalization の完了の記録の**後に記録**する）は、時刻を変えなくても包含を満たし、PASS だった（`passed` の合成の走行では、lifecycle と `p1_outcome` の時刻はすべて 0）。
- 訂正：認証された記録の順序（collector が番号を振って署名する `seq`）も検査する。時刻の包含と順序の両方が成り立つことを要求する（どちらか一方では足りない）。
  1. 最終の読み取り（`final_reading` の lifecycle）と final の `p1_outcome` は、すべての case と judged の lifecycle の記録の**後**に記録される。
  2. それらは finalization の完了の記録（`finalization` の lifecycle）の**前**に記録される。
  3. 各 final の `p1_outcome` は、その最終の読み取りの完了の記録の前に記録される（読み取りがその結果を読むので）。D78 で加えた設計上の判断。
- 保ったもの：時刻の包含の検査、finalization が case・judged の終わりの後に始まる検査、母集団・完全性・対応の検査（`lifecycle_verdict` の他の部分は変えていない）。

### D77-02（A 共有＋ B）SQLite の資源の寿命

- 原因：P1 の journal（`SqliteJournal`）を開く経路のうち、例外と早期の戻りで閉じない経路があった。Python 3.12 は、捨てられた接続を回収のときに黙って閉じる（3.13 は ResourceWarning を出す）。そのため、3.12 の `-W error::ResourceWarning` では見えなかった。
  - `harness.dynamic_only_run` と `population_run`：`load_run_spec` が拒否すると（`test_d70_a_malformed_approved_empty_spec_is_refused`）、P1 の世界・診断の writer・supervisor の記録が開いたまま残った。
  - `SyntheticP1.make` と `ledger_world.setup`：途中で失敗すると journal が残った。
  - `test_d71_06_a_later_cost_release_is_the_outcome`、D63 の `_p1_of_another_execution`、D65 の `_fc08`：テストが journal（D65 では supervisor も）を閉じていなかった。
  - B の `test_d72_b_lifecycle.py`：BLOCKED の走行（`test_d71_02_without_a_dispatch_boundary_nothing_dynamic_runs`）は開始の前に戻るので finish を呼ばない。期限の拒否（`test_d71_04_a_final_reading_past_the_deadline_is_refused`）では、gate が期限の後の finish を拒む。どちらも FC-08 の世界を閉じなかった。
- 訂正（A、共有）：
  - `ledger_world.close_on_failure(failure, *closers)` を加えた。例外を扱っている間にすべての closer を走らせる。失敗した closer は元の失敗を置き換えず、注記（`add_note`）として残す。元の失敗は呼び出し側が再送出する。
  - `Setup.close()` を加えた（冪等）。`setup()` は失敗すると journal を閉じてから再送出する。
  - `SyntheticP1.make` は失敗すると世界を閉じる。`population_run` と `dynamic_only_run` は、どの失敗でも P1 の journal・診断の writer・supervisor の記録を解放する（`_release`）。
  - D63・D65・D72 の該当テストは、どの経路でも journal・broker・supervisor を閉じる。
  - `tests/support/sqlite_tracking.py`：接続を直接数える追跡器（5 章）。
- 訂正（B）：
  - `FC08Run.close()` を加えた。seal をせずに世界を解放する（writer・broker・supervisor・P1 の journal）。一つが失敗しても残りを解放し、最初の失敗を送出し、他は注記にする。冪等。
  - BLOCKED と期限の拒否のテストは、世界の持ち主として `close()` を呼ぶ。`run_e6` は世界を開いていないので、閉じる責任を持たない。BLOCKED の走行に seal を書かせない（何も走らないという性質を保つ）。期限の後に finish を拒む gate も変えていない（資源の上限を保つ）。

### D77-03（B）例外のときの finalization（`tests/support/e6_coordinator.py` ほか）

- 特定した欠陥（コードを読んで、合成の反例で再現）：
  1. 動的な操作の finalization（`_run_one` の `flush`）は、認可を閉じ（`monitor.close()`）、その後に受付を解決して観測する。解決か観測が失敗すると `"op"` が残らないので、`drive` の `finally` が `flush` を**繰り返した**。2 回目は、すでに閉じた認可で `ObservationError: no authorization is open` を送出し、元の失敗を**置き換えた**（報告は "collection interrupted: ObservationError: no authorization is open" だけ）。
  2. drive が失敗し、さらに `flush` も失敗すると、`finally` の中の誤りが drive の元の失敗を置き換えた。
  3. `_finalize`：最終の読み取りの lifecycle を観測できないと（`observe_lifecycle` の失敗）、走行の finish（seal と解放）が呼ばれなかった。
  4. `FC08Run.finish`：seal が失敗すると、broker・supervisor・P1 の journal が解放されなかった。2 回呼ぶと seal を繰り返した。
- 訂正：
  - `flush` は**一度だけ試みる**（`holder["flushed"]`）。認可はどの経路でも最初に閉じる。失敗した試みは繰り返さない。
  - drive またはその収集が失敗したときは `_finish_operation(exc)` で finalization を試み、その失敗は元の失敗の注記として残す（置き換えない）。元の失敗を再送出する。
  - 操作が観測されなかったとき（finalization の失敗）、その収集は**不完全**とし、`execution=None` と問題「the dynamic operation … was not observed」にする。不完全な観測は PASS にならない。
  - `describe_failure`（`e6_collect.py`）：元の型と文を先に、その後に注記を、300 文字以内で報告する。`_describe` と「collection interrupted」はこれを使う。
  - `_finalize`：読み取りの lifecycle の観測が失敗しても、走行の finish を試みる（gate の時間の上限の中で）。観測の失敗を報告し、finish の失敗はその注記にする。
  - `FC08Run.finish` と `CoordinatedRun.finish` は**一度だけ**（2 回目は何もしない）。seal が失敗しても解放し、seal の失敗を送出する。
- 保ったもの：fail-closed（失敗は記録し、PASS にしない）、gate の操作の数・出力・時間の上限、認可が単回であること（D76）。

## 4. 加えた回帰テスト

| ファイル | 件数 | 内容 |
|---|---|---|
| `tests/unit/test_d78_a_shared.py`（A・B 共通） | 14 | 追跡器の自己検査。拒否された dynamic と population の spec。`SyntheticP1.make` と `setup` の途中の失敗。closer の失敗が元の失敗を置き換えないこと。審査者が挙げたテストと D63・D65 の該当テストを追跡器の下で走らせて、接続が残らないこと（4 件）。正の場合（有効な dynamic の走行は PASS で、接続が残らない）。`Setup.close` の冪等性 |
| `tests/unit/test_d78_b_corrections.py`（B） | 17 | D77-01：元の順序だけの反例（時刻はすべて等しく、変えない）、等しい時刻で case の記録の前の読み取り（`p1_outcome`、`final_reading` の 2 通り）、読み取りの完了の後の outcome、等しい時刻で正しい順序は PASS、進む時計での有効な走行は PASS、進む時計で finalization の後へ移した読み取りは FAIL、judged の記録の順序（有限の合成の fixture）、時刻の包含の保持。D77-02：BLOCKED と期限の拒否のテストを追跡器の下で走らせる、`FC08Run.close` の冪等性。D77-03：操作の finalization の失敗で元の失敗が残る、drive と finalization の両方の失敗で両方の理由が順に残る、読み取りの観測の失敗でも finish が一度だけ走る、seal の失敗でも世界が解放され、繰り返しの finish は何もしない、有効な走行は PASS で接続が残らない |

元の要求の代わりに時刻だけの回帰を置いてはいない。D77-01 の元の反例は、時刻を一切変えずに記録の順序だけを変えたもの。

既存のテストの期待は変えていない。`test_d72_b_lifecycle.py` の 2 件と D63・D65・D72 の該当テストは、後片付け（`try/finally` で閉じる）だけを加えた。アサーションは変えていない。

## 5. 実行したコマンドと結果

環境：Python 3.12.3、実効 UID 0、uv 0.11.32、pytest 9.2.0、pydantic 2.14.4。`uv lock --check --offline`：Resolved 23 packages（一致）。

共通の引数：`uv run --offline python -B -m pytest -q -p no:cacheprovider -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`

| 枝 | 対象 | 結果 |
|---|---|---|
| A | 訂正前：`test_d78_a_shared.py` | 12 failed、2 passed（追跡器の自己検査と正の場合だけ通過） |
| A | 訂正後：`test_d78_a_shared.py` | 14 passed |
| A | D6x・D7x のすべてのテストのファイル（`test_d78_a_shared.py` を含む） | 696 passed |
| A | 変えた共有の支援（`ledger_world`・`e6_harness`・`sandbox_world`）を使う、その他の 43 ファイル | 1110 passed、37 deselected |
| B | 訂正前：`test_d78_b_corrections.py` | 13 failed、4 passed |
| B | 訂正後：`test_d78_b_corrections.py` | 17 passed |
| B | D6x・D7x のすべてのテストのファイル（D78 の 2 ファイルと D76 を含む） | 978 passed |
| B | 変えた支援（上記と `e6_coordinator`・`e6_fc08`・`e6_fakes`・`e6_lifecycle`・`e6_collect`）を使う、その他の 47 ファイル | 1178 passed、37 deselected |

訂正前の結果は、訂正後のファイル（新しいテストを除く）をコミット済みの版へ一時的に戻して再実行し、確かめた（A・B とも）。

静的な検査：ruff check・ruff format・mypy（変えたファイル）、`PYTHONPATH=src uv run --offline lint-imports`（10 kept、0 broken）、`tools/secret_scan.py --mode worktree` と `--mode index`（rc=0）。A・B とも合格。

### 接続の後片付けの直接の確認

- `tests/support/sqlite_tracking.py` の追跡器は、`sqlite3.connect` が返すすべての接続を**強い参照**で持つ。回収による暗黙の close が起きないので、確認の時点で開いている接続は、試験の対象のコードが閉じなかったもの。開いているかは `select 1` を実行して判定する（閉じた接続は `ProgrammingError`）。追跡器の正しさは、自己検査のテスト（開いた接続を 1 件と数え、閉じると 0 件）で確かめた。
- これとは別に、同じ方法の診断用の pytest プラグイン（scratchpad にだけ置き、コミットしていない）で、各テストの後に開いている接続を数えた。
  - 訂正前：D77 が挙げたテスト（`test_d70_a_malformed_approved_empty_spec_is_refused` の 3 通り、`test_d71_06_a_later_cost_release_is_the_outcome`、`test_d72_b_lifecycle.py` の BLOCKED と期限の拒否の 2 件）と、D63・D65 の 3 件。
  - 訂正後：A と B の D6x・D7x のすべてのテストで **0 件**。
- 警告は抑えていない（`-W error::ResourceWarning` のまま）。

### 範囲の外で見つけた、閉じていない接続（追跡する項目、訂正していない）

診断のプラグインを走らせたとき、コマンドの組み立ての誤りで、意図より広く `tests/unit` 全体（marker の除外つき、4056 passed、読み取りだけの診断）を走らせた。そこで、E-6 と関係のない古いテストにも閉じていない接続を見つけた：`test_b1a_record_and_binding.py`、`test_d30_02_trial_slots.py`、`test_journal_identity.py`、`test_p2_capacity.py`、`test_p6_synthetic_only.py`、`test_p7_rebuild_builder.py`。これらは D78 の範囲（E-6 の例外と早期の戻りの経路）の外なので、**訂正していない**。Python 3.13 で `-W error::ResourceWarning` にすると失敗しうる、追跡する項目として残す。

## 6. 延期した要求（明示の追跡）

### DR-1：証拠の照合と利用の一貫性（verification-to-use）

| 項目 | 内容 |
|---|---|
| 要求 | 受入が利用する証拠は、照合した証拠そのもの（同じ内容）でなければならない |
| 影響の範囲 | `tests/support/e6_trust.py`：`SyntheticLauncher.verify_run` → `VerifiedRun` → `formal_acceptance`（`_retained_problem` の照合と、受入が保持された記録・snapshot を読む処理）。A・B 共通 |
| 今の制約 | 保持された証拠の内容（SHA-256）を照合した時点と、受入がファイルを読む時点の間に TOCTOU の隙がある。合成の fixture は、0o400 のファイルと所有者だけの 0o700 のディレクトリで隙を狭めるだけで、閉じてはいない。合成の由来は正式の受入に決して届かない（UNCONFIRMED「synthetic provenance never qualifies」）ので、今の判定は PASS にならない |
| 将来の必要な検証 | 実の authority が、照合したバイト列そのもの（またはそれから作った不変の写し）を受入に渡すこと。照合の後にファイルを差し替えても受入が変わらない（または FAIL になる）ことの負の回帰。別のプロセス・別の利用者による差し替えの試験 |
| 阻む受入の門 | 実の authority の有効化、および正式の（本番の）E-6 の受入。それまでに解消する |

### DR-2：DIAG-01 の再配置の隙（未解決のまま追跡）

| 項目 | 内容 |
|---|---|
| 要求 | DIAG-01（受付に依らない診断の実行）の証拠は、別の場所での再現（replay）でも、元の観測と一致して検証できなければならない |
| 影響の範囲 | `tests/support/e6_replay.py`（B）の replay、DIAG-01 の `IndependentExecution` の証拠の digest。DIAG-01 の判定は finalization の後に観測し、最終の受入で判定する（D72、D71-07） |
| 今の制約 | 証拠の digest が診断の記録の**元の path** を含むので、別の path での replay は観測と一致せず、不一致として報告される（fail-closed：PASS にはならない）。D72 で内容の digest を結び付けたが、path の依存は残っている |
| 将来の必要な検証 | path に依らない（内容と承認された identity だけに依る）証拠の identity。別の場所での replay で DIAG-01 が一致すること、改変した内容では一致しないことの回帰 |
| 阻む受入の門 | E-6 の正式の受入（DIAG-01 を含む全体の replay の検証）。黙って免除せず、解決したと扱わない |
| 注記（D113 で追記） | D72 の訂正（096103a）で既に解消していた。P108 の W-C0 で確認（agent-core-evidence claude/p108-evidence 00985c5） |

## 7. 残る制約

1. DR-1（6 章）は未解決。
2. DR-2（6 章）は未解決（D78 の時点の記録。6 章の DR-2 の注記のとおり、D72 の訂正 096103a で既に解消していた。D113 で追記）。
3. 境界は合成で、同じプロセスの中にある。実の起動器、実の境界、別プロセスの collector は実装していない。実の launcher はない。
4. Python 3.13 での ResourceWarning の消滅は、このコンテナに 3.13 がないので、直接は確かめていない。代わりに接続を直接数えた（5 章）。
5. 5 章の、範囲の外の閉じていない接続（E-6 と関係のない古いテスト）は訂正していない。
6. D77-03 の欠陥の特定は、要約からの特定であり、審査者の反例と同じかは未検証（1 章）。
7. `run_e6` は、自分で開いていない世界を閉じない。BLOCKED と期限の拒否では、世界の持ち主（テストの fixture）が `close()` を呼ぶ必要がある。

## 8. 共有の修正の対応（A ↔ B）

- 共有の訂正は A で先に作り（`609e96f`）、B へ `cherry-pick -x` した。両者の `git patch-id --stable` は一致する。
- 共有のファイル：`tests/support/e6_harness.py`、`ledger_world.py`、`sqlite_tracking.py`、`tests/unit/test_d63_corrections_b.py`、`test_d65_corrections_b.py`、`test_d72_a_p1.py`、`test_d78_a_shared.py`。
- B 固有の訂正は、B だけのファイルと B だけのテストに閉じている：`e6_collect.py`、`e6_coordinator.py`、`e6_fakes.py`、`e6_fc08.py`、`e6_lifecycle.py`、`test_d72_b_lifecycle.py`、`test_d78_b_corrections.py`。A にこれらのモジュールはない。

## 9. D79 の予備審査への準備

- 審査の対象：A（`impl/phase-2-evaluation`）と B（`dev/weekend-e6-development`）のローカルのコミット。push は別の許可を待つ。
- 重点的に見てほしい箇所：
  - D77-01 の順序の契約（`e6_lifecycle._finalization_order`）。特に、outcome を読み取りの完了の前に求める 3 番目の規則。
  - D77-03 の単回の finalization と、注記による元の失敗の保持（`e6_coordinator._run_one`、`_finalize`、`e6_collect.describe_failure`）。
  - 1 章と 7 章の未検証の項目、6 章の延期した要求。
- **独立の PASS は宣言しない**。

## 10. B のコミット（B の写し）

| 順 | コミット | 親 | 内容 |
|---|---|---|---|
| 1 | `c1b01ec` | `9344e2a` | A の `609e96f` の `cherry-pick -x`（共有の D77-02）。`git patch-id --stable` は A と一致 |
| 2 | `bad2919` | `c1b01ec` | B 固有の訂正（D77-01、D77-02 の B の部分、D77-03） |
| 3 | この文書のコミット | `bad2919` | この記録と `docs/STATUS.md` |

push・merge はしていない。
