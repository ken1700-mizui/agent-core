# D115：C6 の最小の版（W-C2。照合した bytes をプロセスの中で使う）

> 状態：**DRAFT**（内部受入の前）。計画は `dev/plan-c-sg1` 541067b の W49（2.3〜2.5、6.1、6.1.2）。
> 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、特権の試験、課金はしていない。値はすべて合成で、承認された本番の値ではない（OD-87-10）。

## 1. 固定した変異の一覧（H-12。実装の前に固定）

W49 6.1.2 の 14 個（M-C2-1〜14）を写し、足りないものを M-C2-15〜21 として足した上で、**実装の前に**固定した。
一つの行に複数の形（a・b・c）がある変異は、形ごとに一つの変異として数え、**形ごとに**殺されることを示す。
固定の後は、変異を減らさない（減らすときは理由を記録する）。

| # | 変異 | 形 | 殺す性質 |
|---|---|---|---|
| M-C2-1 | C1／C4／C5 のどれかを飛ばして、なお発行する | a：C1 を飛ばす。b：C4 を飛ばす。c：C5 を飛ばす | S-C6-14・S-C6-1 |
| M-C2-2 | 目録の結び付けで、欠けか余りを許す | a：欠けを許す。b：余りを許す | S-C6-12 |
| M-C2-3 | 仮の取得物が消費者に届く、または結び付けの前に発行する | a：発行を段 7 の前に動かす。b：仮の取得物を lease から取れるようにする | S-C6-7・S-C6-1 |
| M-C2-4 | 段 12 の digest を飛ばす、または解放の後にする | a：飛ばす。b：ロックの解放の後に動かす | S-C6-8 |
| M-C2-5 | 二度目、または並行の消費を許す | a：二度目を許す。b：並行の消費を待たせる（即座に拒否しない） | S-C6-4 |
| M-C2-6 | 消費の時にパスを開き直す | — | S-C6-3（開く事象が 0） |
| M-C2-7 | 段 3 の lock の `(st_dev, st_ino)` の確認を外す | — | 段 3 の性質（C3） |
| M-C2-8 | C2 の確認を緩める（リンク・`nlink > 1`・他の所有者・緩い mode を許す） | a：所有者を確かめない。b：mode を確かめない。c：`read_at` の代わりにパスで開く | S-C2（N1-9） |
| M-C2-9 | 予算・期限の確認を外す、または会計を取得の後に始める | a：読む前の予約を外す。b：会計を取得の後に始める。c：段 2 の期限の確認を外す | S-C6-9・S-C6-16〜20 |
| M-C2-10 | 後始末の失敗を受け入れる、または段 12 の前に処分する | a：後始末の失敗を DISPOSED にする。b：段 12 の前に処分する | S-C6-6 |
| M-C2-11 | WAL の像を受け入れる、または期待の head を証拠から取る | a：WAL の像を受け入れる。b：期待の head を journal の像そのものから取る | S-C6-11 |
| M-C2-12 | 段 12 の前に lease を終える | — | S-C6-5 |
| M-C2-13 | lease の外で C5 の消費を許す | — | S-C6-10 |
| M-C2-14 | 表に無い遷移を許す、または段 12 の前に ACCEPTED にする | a：表に ISSUED→ACCEPTED を足す。b：ACCEPTED の条件（段 12 の成功）を外す | S-C6-15 |
| M-C2-15（追加） | 段 1 の起動器の確認を外す（起動器が発行していない anchor、閉じた起動器、他の起動器の launch） | — | S-C6-1・S-C6-7（段 1） |
| M-C2-16（追加） | 消費の時に、発行の MAC と同一性を確かめない（偽の・別の `VerifiedEvidence`） | — | S-C6-4・S-C6-7 |
| M-C2-17（追加） | 段 6 の SHA-256 と目録の照合を外す | — | S-C6-3（N1-6） |
| M-C2-18（追加） | 失敗の経路で、ロックの記述子を残す | — | S-C6-1（記述子の数） |
| M-C2-19（追加） | 写し・pickle を許す | — | S-C6-19 |
| M-C2-20（追加） | 後始末が確かめられないのに所有の登録を解く、または処分の権限を取る前に副作用を起こす | a：CLEANUP_INCOMPLETE でも登録を解く。b：`begin_disposal` の前にロックを外す | S-C6-18 |
| M-C2-21（追加） | 照合の結果を見ない（実行しても、未完了を数えない） | a：C1 の partial を無視する。b：C4 の `complete` を無視する | S-C6-14 |

足した理由：

- M-C2-15・16：W49 2.4 の C6-D（起動器の鍵での発行、プロセスの中の一回の消費）に対応する変異が 6.1.2 に無かった。
- M-C2-17：N1-6（照合の前の差し替え）に対応する変異が無かった。M-C2-2 は欠け・余りだけで、内容の不一致を含まない。
- M-C2-18：S-C6-1 の「どの失敗でも記述子・ロックを残さない」に対応する変異が無かった。
- M-C2-19・20：S-C6-19・18 を C6 の側で使う部分に対応する変異が無かった（C6-A の中の変異は D99〜D111 で済み）。
- M-C2-21：M-C2-1 は照合を飛ばす変異だけで、照合を実行してから結果を捨てる変異を含まない。

## 2. 作ったもの（`tests/support/e6_c6.py`、OD-87-7(a)）

- 新しいモジュール `tests/support/e6_c6.py`（試験の支え）。`src/` は何も import しない。受入の経路（`formal_acceptance`）にはまだつないでいない（W-C3）。
- 入口は `Pipeline(anchor, launch, dir_fd, inventory, layout, config)` の三つの操作：
  - `verify()`：段 1〜9。`VerifiedEvidence` を返す。
  - `consume(evidence, use)`：段 10〜13。`Outcome` を返す。
  - `abandon()`：発行したが消費しない証拠を処分する。
- 失敗はどこでも処分（段 13）を通ってから拒否する。`Exception` は `C6RefusedError`（理由の符号と `Outcome` を持つ）にする。`BaseException`（中断）は処分の後にそのまま上げる（握りつぶさない）。
- 信頼する入力（`Config`・`RetainedInventory`・`Layout`）は権威が注入する。証拠からは何も取らない。値はすべて合成で、承認された本番の値ではない（OD-87-10）。
- 段 6（memfd の封印）は作らない（OD-87-3 の案 A）。状態 `SEALED` は使わない。

### 2.1 段 1〜13 の実装

| 段 | 状態 | 実装 | 拒否の符号 |
|---|---|---|---|
| 1 起動 | `INPUT_ACCEPTED` | anchor の型が厳密に `LauncherAnchor` であることを確かめる。`e6_launcher.launch_problem` で、発行された anchor か、発行した起動器が閉じていないか、launch がその起動器の受け付けたものそのものかを確かめる | `E6_C6_LAUNCH` |
| 2 会計と期限 | `BUDGETED` | C6-A の `Budget` を注入の方針と時計で作る。<br>- 後始末の予約（`SCANS` の cleanup reserve ≥ 1）が無ければ、何もせずに拒否する（処分が承認できないため）。<br>- 期限切れは拒否する。<br>- 証拠の組み立て（`WRITE_COPY_BYTES`、目録の大きさの合計）を、最初の読みより前に予約する。<br>- 深さの天井（1）を確かめる | `E6_C6_BUDGET`・`E6_C6_DEADLINE` |
| 3 源とロック | `SOURCE_RETAINED` | `fstat(dir_fd)` が目録の directory の identity と一致することを確かめる。<br>- C6-A の `OwnershipRegistry` で源を claim する（token を commit の前に保持する）。<br>- C3 `acquire_lock_at(dir_fd, record, expected=目録の lock, dir_identity=...)` でロックを取り、`lock.identity` が目録の lock の `(st_dev, st_ino)` と同じことを確かめる | `E6_C6_SOURCE` |
| 4 来歴 | `PROVENANCE_BOUND` | DS の記録と journal の像が目録にあること、`-wal`・`-shm`・`-journal` の付属ファイルが目録に無いことを確かめる。期待の head の出どころは、段 8 で C1 が照合した DS の記録だけ | `E6_C6_PROVENANCE` |
| 5 取得 | `ACQUIRED` | 配置の各ファイルを C2 `read_at` で読む。<br>- 上限は目録の大きさ。<br>- 読みごとに `READ_BYTES` を予約して begin し、読んだ後に実の量で settle する。<br>- 中断は `abandon`：量が分かれば settle、分からなければ未解決として保持。<br>- 結果は私的な `_Provisional` に入れ、消費者には渡さない | `E6_C6_ACQUIRE`・`E6_C6_BUDGET`・`E6_C6_DEADLINE` |
| 6（memfd の代わり） | （状態なし） | 不変の `bytes` の SHA-256 と大きさが目録と一致することを確かめる。journal の像のヘッダの 18・19 byte が 1（WAL でない）ことを確かめる | `E6_C6_DIGEST`・`E6_C6_PROVENANCE` |
| 7 目録の結び付け | `BOUND` | 目録と配置が同じであること、`dir_fd` の一覧（`SCANS` と `INVENTORY_ENTRIES` を先に承認）が目録と lock に等しいこと（欠けも余りも無い）を確かめる | `E6_C6_INVENTORY` |
| 8 照合 | `VERIFIED` | 同じ bytes に対して：<br>- C1 `verify_bytes`：partial を拒否する。<br>- C4 `verify_diagnostic_bytes`：`complete` で problems が空。<br>- C5 `open_verified_bytes`：`SQLITE_UNITS` を先に承認する。`verify_tenant` の head が、DS の記録の `p1_journal_head` の事象（journal ごとにちょうど一つ）と一致すること。<br>実行した照合の集合が必要な集合と等しいことを、発行の前に確かめる | `E6_C6_VERIFY`・`E6_C6_PROVENANCE` |
| 9 発行 | `ISSUED` | 組み立ての予約を begin し、`VerifiedEvidence` を作る。<br>- 持つもの：bytes・digest・C1 の事象・C4 の行・head。パスは持たない。<br>- 起動器の anchor の鍵で HMAC する。<br>- `_Provisional` はここで捨てる | `E6_C6_DEADLINE` |
| 10〜11 消費 | `LEASED`→`IN_USE` | 門（`threading.Lock`）を待たずに取る。取れなければ `E6_C6_BUSY`。<br>- 消費済みなら `E6_C6_CONSUMED`。<br>- 証拠の同一性、anchor が生きていること、bytes と digest、MAC を確かめる。<br>- 消費の印と lease の開始は、門の中で一つの手順。<br>- `use(lease)` は lease の bytes だけを読む。C5 は lease の中でだけ開く（`lease.journal`） | `E6_C6_BUSY`・`E6_C6_CONSUMED`・`E6_C6_NOT_ISSUED`・`E6_C6_EVIDENCE`・`E6_C6_USE` |
| 12 使用の後 | `POST_VERIFIED` | ロックがまだ保持されていて、名前が lock の inode を指していることを確かめる（`verify_named`）。各ファイルを C2 で、段 5 と同じ inode（`expected`）として読み直し、digest を照らす。検出の層（OD-87-5） | `E6_C6_POST_DIGEST`（予算・期限の拒否はその符号のまま） |
| 13 処分 | `DISPOSING`→`DISPOSED`／`CLEANUP_INCOMPLETE`→`ACCEPTED`／`REJECTED` | 次の順で進める：<br>1. lease を終え、開いたままの C5 を閉じる。<br>2. 始まっていない組み立ての予約を解く。<br>3. 後始末を `Purpose.CLEANUP` で承認する。<br>4. `begin_disposal`（排他の処分の権限）を取る。<br>5. ロックを外し、外れたことを確かめる。<br>6. 確かめられた時だけ claim を解く。<br>一つでも確かめられなければ `CLEANUP_INCOMPLETE`（やり直さない、claim は残す）で、結果は拒否。`ACCEPTED` は、段 12 が成功し、失敗が無く、`DISPOSED` の時だけ | `E6_C6_CLEANUP_INCOMPLETE` |

- 状態の表（`TRANSITIONS`）は D95 7.3 の表から `SEALED` を除いたもの。
- `_move` は表に無い遷移を拒否する。`ACCEPTED` には、さらに段 12 の成功を要求する（S-C6-15）。

### 2.2 W15 の取り込み（D114 の判断 4）

W15（収集の主体と権威の分離）の 9 項目は、今回は取り込まなかった。

- 理由：W15 の分離は、収集の主体が別のプロセス・別の UID で動くことを前提にしている。今回の範囲（プロセスの中、H-14）では、試せる形にならない。
- C6 の最小の版が W15 から使ったのは、次の考えだけ：
  - 証拠は権威の側が保持した源から読む。
  - 照合の結果だけを消費者に渡す。
- 項目の取り込みは段階 3 に回す。

## 3. 性質の試験（`tests/unit/test_d115_c6_minimal.py`、83 件）

- 試験は実装より先に書いた。
  - モジュールが無い状態での実行は「1 passed（環境の記録）、79 errors」（`red_before_module.txt`）。
  - この赤はモジュールが無いための収集の誤りで、性質ごとの赤ではない。性質ごとの検出力は 4 章の変異で示す。
- 注入はすべて `sys.monitoring`（LINE の事象、印の行で発火）で行う。パッチ当ては `c6.read_at` の差し替え（読みの数え上げ）だけ。
- 結果：両 UID（1000・0）で 83 passed（D114 の起動器の試験 51 と合わせて 134 passed）。`-W error::ResourceWarning`、既定の fd の上限。

| 性質 | 試験（件数） | 確かめること |
|---|---|---|
| S-C6-1（直線の順序、後始末） | `test_s1_the_happy_path_runs_stages_1_to_13_in_order`（1）<br>`test_s1_no_descriptor_lock_or_claim_is_left_on_any_failure`（18：段 1〜9・12・13 の 9 点 × 例外／中断）<br>`test_s1_consumers_cannot_receive_the_provisional_acquisition`（1） | trace の順序が段 1〜13 のとおり。どの段で失敗しても、記述子・ロック・claim が残らない。消費者から `_Provisional` に届かない（gc で辿る） |
| 段 1（起動器） | `test_stage1_only_a_live_launcher_anchor_and_its_own_launch_start`（1） | 合成の anchor、似せた anchor、閉じた起動器、他の起動器の launch を `E6_C6_LAUNCH` で拒否する |
| S-C6-3（使う bytes ＝照合した bytes） | `test_s3_the_used_bytes_are_the_verified_bytes`（1）<br>`test_s3_no_path_is_opened_during_consumption`（1、監査の hook で open が 0）<br>`test_s3_replacing_the_source_after_verification_does_not_reach_the_use`（3：rename・その場の書き換え・directory）<br>`test_n1_6_content_changed_before_verification_is_refused`（1） | 照合の後の差し替えが使用に届かない（段 12 で検出する）。照合の前の差し替えは段 6 で拒否する |
| S-C6-4（一回の消費） | `test_s4_a_second_consumption_is_refused_at_once`<br>`test_s4_a_concurrent_consumption_is_refused_without_waiting`<br>`test_s4_foreign_or_altered_evidence_is_refused`（各 1） | 二度目は `E6_C6_CONSUMED`。並行は待たずに `E6_C6_BUSY`。偽の・別の pipeline の・MAC を変えた証拠は `E6_C6_EVIDENCE`／`E6_C6_NOT_ISSUED` |
| S-C6-5（lease は段 12 の後に終わる） | `test_s5_the_lease_ends_only_after_stage_12`（1） | 段 12 の読み直しの間、lease が生きていてロックが保持されている。終わった lease の読みは `E6_C6_LEASE_ENDED` |
| S-C6-6（処分） | `test_s6_disposal_follows_stage_12`<br>`test_s6_a_cleanup_failure_is_cleanup_incomplete_not_retried_and_refused`（各 1） | 処分は段 12 の後。ロックの解放の失敗は `CLEANUP_INCOMPLETE`。やり直さず、claim を残し、拒否する |
| S-C6-7（発行の条件） | `test_s7_issuance_requires_binding_and_verification`（1） | `BOUND`・`VERIFIED` を通らない発行は無い |
| S-C6-8（段 12 の digest） | `test_s8_a_post_use_digest_mismatch_is_detected_before_release`（1） | 使用の後に源を 1 byte 変えると `E6_C6_POST_DIGEST`。ロックの解放より前に検出する |
| S-C6-9・S-C6-20（会計と期限） | `test_s9_s20_the_budget_is_checked_before_every_operation`（8：ちょうど・一つ超え・累積・SCANS・後始末の予約・開始前の期限切れ・作業中の期限切れ・組み立ての不足）<br>`test_s20_a_missing_cleanup_reserve_is_refused_before_anything`（1） | どの操作も承認の後にだけ行う。超過の読みは読む前に拒否する。期限切れは拒否する |
| S-C6-10（C5 は lease の中だけ） | `test_s10_c5_consumption_happens_only_during_the_lease`<br>`test_s10_a_journal_left_open_by_the_use_is_closed_by_the_lease_end`（各 1） | lease の外の `journal()` は拒否する。使用が開いたままにした journal は lease の終わりに閉じる |
| S-C6-11（WAL の無い像、DS の head） | `test_s11_a_wal_image_is_refused`<br>`test_s11_an_older_image_than_the_ds_head_is_refused`<br>`test_s11_a_wal_sidecar_in_the_source_is_refused`（各 1）<br>`test_s11_the_expected_head_comes_only_from_the_verified_ds_record`（5：hash・無い・二つ・別の journal・別の tenant） | 期待の head は C1 で照合した DS の記録からだけ取る |
| S-C6-12（目録が完全） | `test_s12_the_inventory_is_complete`（4）<br>`test_s12_a_file_removed_after_acquisition_is_missing_at_binding`（1） | 欠け・余り（directory と目録の両方）は `E6_C6_INVENTORY` |
| 段 3（ロック） | `test_stage3_the_lock_must_be_the_retained_inode`<br>`test_stage3_a_held_lock_is_refused_without_waiting`（各 1） | 名前の差し替えで別の inode になった lock は拒否する。保持されたロックは待たずに拒否する |
| C2 の確認（N1-9） | `test_c2_unsafe_files_are_refused_without_blocking`（5：symlink・fifo・hardlink・緩い mode・他の所有者） | 塞がずに拒否する |
| S-C6-14（照合の完全さ） | `test_s14_incomplete_verification_never_issues`（4：C4 の未完了・C1 の partial・C4 の鍵違い・C1 の鍵違い）<br>`test_s14_every_verification_ran_before_issuance`（1） | 未完了の照合では発行しない |
| S-C6-15（状態の表） | `test_s15_the_table_is_the_d95_table`<br>`test_s15_every_history_follows_the_table`<br>`test_s15_a_transition_outside_the_table_is_refused`<br>`test_s15_accepted_needs_a_successful_stage_12`（各 1） | 表は D95 7.3 の表（`SEALED` を除く）。表に無い遷移を拒否する。`ACCEPTED` には段 12 の成功が要る |
| S-C6-16（中断の会計） | `test_s16_an_interrupted_read_settles_all_or_nothing`（2：`read_at(`・`settle(`）<br>`test_s16_an_interruption_inside_the_budget_commit_is_atomic`（1） | 中断された読みは、量が分かれば settle、分からなければ未解決として保持する。commit の中の中断は原子的 |
| S-C6-17（所有） | `test_s17_a_second_pipeline_on_the_same_source_is_refused_and_never_releases_it`<br>`test_s17_an_interruption_after_the_claim_commit_is_recovered_by_status`（各 1） | 二つ目の pipeline は `E6_C6_SOURCE`、先の claim を解かない。commit の後の中断は `status` で確かめて解く |
| S-C6-18（排他の処分） | `test_s18_disposal_is_exclusive_and_blocks_acquisition`（1） | 処分の間は取得を拒否する |
| S-C6-19（写さない） | `test_s19_pipelines_evidence_and_leases_are_never_copied`（1） | `copy`・`deepcopy`・`pickle` を拒否する |

- 強めた試験：変異 M-C2-11a（WAL の像を受け入れる）が、最初の実行で両 UID とも生き残った。
  - 原因：試験の WAL の像と期待の head が別の journal から作られていて、WAL の確認ではなく head の不一致で拒否されていた。
  - 直し方：同じ像のヘッダだけを WAL に変え、期待の head をその像の WAL でない版から取り、拒否の理由（`is not a WAL-free image`）まで確かめるようにした。
  - 直した後、M-C2-11a は両 UID で殺される。4 章の数は、この最終の試験に対する全変異の再実行の結果。

## 4. 変異の結果（固定した一覧の 36 の形、両 UID）

- 実行：`/tmp/d115/scripts/run_mutations.py`。
  - 各変異を `tests/support/e6_c6.py` に当て（置き換える文字列がちょうど一回現れることを確かめる）、`test_d115_c6_minimal.py` を UID 1000 と UID 0 で走らせ、元に戻して hash を確かめる。
  - 「殺した」は、試験が失敗し、かつその変異に対応する性質の試験（変異ごとに決めた名前）が失敗したこと。
- 最終の試験（コミット `afe539c`）に対する全変異の再実行の結果：
  - UID 0 で 36/36 を殺した。
  - UID 1000 で 35/36 を殺した。
- 生き残ったのは M-C2-8a の UID 1000 だけ。限界として扱う（9 章の 3）：
  - UID 1000 では、他のアカウントが所有するファイルを作れない。
  - そのため試験は方針の uid を 0 にする形をとり、C3 のロックの段で先に `E6_C6_SOURCE` で拒否される。C2 の所有者の確認そのものには届かない。
- 最初の実行（強める前の試験）では、M-C2-11a が両 UID で生き残った。試験を強めた後に殺されることを確かめた（3 章の末尾）。

| 変異 | UID 1000 | UID 0 | 殺した性質の試験（失敗した試験の関数、最大 3） |
|---|---|---|---|
| M-C2-1a | 殺した（失敗 1） | 殺した（失敗 1） | `test_s14_incomplete_verification_never_issues` |
| M-C2-1b | 殺した（失敗 3） | 殺した（失敗 3） | `test_s14_incomplete_verification_never_issues` |
| M-C2-1c | 殺した（失敗 6） | 殺した（失敗 6） | `test_s11_an_older_image_than_the_ds_head_is_refused`<br>`test_s11_the_expected_head_comes_only_from_the_verified_ds_record`<br>`test_s14_every_verification_ran_before_issuance` ほか |
| M-C2-2a | 殺した（失敗 1） | 殺した（失敗 1） | `test_s12_a_file_removed_after_acquisition_is_missing_at_binding` |
| M-C2-2b | 殺した（失敗 2） | 殺した（失敗 2） | `test_s11_a_wal_sidecar_in_the_source_is_refused`<br>`test_s12_the_inventory_is_complete` |
| M-C2-3a | 殺した（失敗 44） | 殺した（失敗 44） | `test_s15_a_transition_outside_the_table_is_refused`<br>`test_s15_accepted_needs_a_successful_stage_12`<br>`test_s15_every_history_follows_the_table` ほか |
| M-C2-3b | 殺した（失敗 1） | 殺した（失敗 1） | `test_s1_consumers_cannot_receive_the_provisional_acquisition` |
| M-C2-4a | 殺した（失敗 5） | 殺した（失敗 5） | `test_s3_replacing_the_source_after_verification_does_not_reach_the_use`<br>`test_s8_a_post_use_digest_mismatch_is_detected_before_release` |
| M-C2-4b | 殺した（失敗 23） | 殺した（失敗 23） | `test_s1_the_happy_path_runs_stages_1_to_13_in_order`<br>`test_s5_the_lease_ends_only_after_stage_12`<br>`test_s6_a_cleanup_failure_is_cleanup_incomplete_not_retried_and_refused` ほか |
| M-C2-5a | 殺した（失敗 1） | 殺した（失敗 1） | `test_s4_a_second_consumption_is_refused_at_once` |
| M-C2-5b | 殺した（失敗 1） | 殺した（失敗 1） | `test_s4_a_concurrent_consumption_is_refused_without_waiting` |
| M-C2-6 | 殺した（失敗 2） | 殺した（失敗 2） | `test_s3_no_path_is_opened_during_consumption`<br>`test_s3_the_used_bytes_are_the_verified_bytes` |
| M-C2-7 | 殺した（失敗 1） | 殺した（失敗 1） | `test_stage3_the_lock_must_be_the_retained_inode` |
| M-C2-8a | **生き残り**（失敗 0） | 殺した（失敗 1） | `test_c2_unsafe_files_are_refused_without_blocking` |
| M-C2-8b | 殺した（失敗 1） | 殺した（失敗 1） | `test_c2_unsafe_files_are_refused_without_blocking` |
| M-C2-8c | 殺した（失敗 6） | 殺した（失敗 7） | `test_c2_unsafe_files_are_refused_without_blocking` |
| M-C2-9a | 殺した（失敗 5） | 殺した（失敗 5） | `test_s16_an_interrupted_read_settles_all_or_nothing`<br>`test_s9_s20_the_budget_is_checked_before_every_operation` |
| M-C2-9b | 殺した（失敗 76） | 殺した（失敗 77） | `test_s1_the_happy_path_runs_stages_1_to_13_in_order`<br>`test_s9_s20_the_budget_is_checked_before_every_operation` |
| M-C2-9c | 殺した（失敗 2） | 殺した（失敗 2） | `test_s9_s20_the_budget_is_checked_before_every_operation` |
| M-C2-10a | 殺した（失敗 1） | 殺した（失敗 1） | `test_s6_a_cleanup_failure_is_cleanup_incomplete_not_retried_and_refused` |
| M-C2-10b | 殺した（失敗 22） | 殺した（失敗 22） | `test_s1_the_happy_path_runs_stages_1_to_13_in_order`<br>`test_s6_disposal_follows_stage_12` |
| M-C2-11a | 殺した（失敗 1） | 殺した（失敗 1） | `test_s11_a_wal_image_is_refused` |
| M-C2-11b | 殺した（失敗 3） | 殺した（失敗 3） | `test_s11_an_older_image_than_the_ds_head_is_refused`<br>`test_s11_the_expected_head_comes_only_from_the_verified_ds_record` |
| M-C2-12 | 殺した（失敗 3） | 殺した（失敗 3） | `test_s5_the_lease_ends_only_after_stage_12` |
| M-C2-13 | 殺した（失敗 1） | 殺した（失敗 1） | `test_s5_the_lease_ends_only_after_stage_12` |
| M-C2-14a | 殺した（失敗 1） | 殺した（失敗 1） | `test_s15_the_table_is_the_d95_table` |
| M-C2-14b | 殺した（失敗 1） | 殺した（失敗 1） | `test_s15_accepted_needs_a_successful_stage_12` |
| M-C2-15 | 殺した（失敗 1） | 殺した（失敗 1） | `test_stage1_only_a_live_launcher_anchor_and_its_own_launch_start` |
| M-C2-16 | 殺した（失敗 1） | 殺した（失敗 1） | `test_s4_foreign_or_altered_evidence_is_refused` |
| M-C2-17 | 殺した（失敗 1） | 殺した（失敗 1） | `test_n1_6_content_changed_before_verification_is_refused` |
| M-C2-18 | 殺した（失敗 37） | 殺した（失敗 38） | `test_s1_no_descriptor_lock_or_claim_is_left_on_any_failure` |
| M-C2-19 | 殺した（失敗 1） | 殺した（失敗 1） | `test_s19_pipelines_evidence_and_leases_are_never_copied` |
| M-C2-20a | 殺した（失敗 1） | 殺した（失敗 1） | `test_s6_a_cleanup_failure_is_cleanup_incomplete_not_retried_and_refused` |
| M-C2-20b | 殺した（失敗 2） | 殺した（失敗 2） | `test_s1_the_happy_path_runs_stages_1_to_13_in_order`<br>`test_s6_disposal_follows_stage_12` |
| M-C2-21a | 殺した（失敗 1） | 殺した（失敗 1） | `test_s14_incomplete_verification_never_issues` |
| M-C2-21b | 殺した（失敗 3） | 殺した（失敗 3） | `test_s14_incomplete_verification_never_issues` |

注：

- M-C2-9c は「注入の時計の代わりに止まった時計（−1）を使う」形で実装した（9 章の 4）。
  - 段 2 の `expired()` の行だけを外す形は、C6-A の `Budget` 自身が期限の後の WORK を拒否するので、元と同値になる。
- 次の変異は、対応する性質の試験に加えて、状態の表・`assert`・門などの別の層でも止まる（多層の防御）。表の失敗の数が多いのはそのため。
  - M-C2-3a・4b・9b・10b・18
  - 例：M-C2-3a（発行を段 7 の前に動かす）は、表に無い遷移として多くの試験で `E6_C6_STATE` になる。殺した試験には、S-C6-1 の試験（段 1〜13 の順序）と S-C6-15 の試験が含まれる。
- M-C2-8c（パスで開く）の失敗の数は UID によって 1 違う（UID 0 で他の所有者の場合が加わる）。

## 5. `e6_trust.py`・`e6_launcher.py` に触れた箇所

| ファイル | 変更 |
|---|---|
| `tests/support/e6_launcher.py` | `launch_problem(anchor, launch) -> str` を足した（13 行）。<br>- 中身は既存の `anchor_problem(anchor)` を呼ぶ。<br>- 足した確認は「launch がその起動器の `_launches` に記録されたものそのもの（`is`）であること」だけ。<br>- 既存の関数・クラス・定数は変えていない |
| `tests/support/e6_trust.py` | 変えていない |

- ②の 4 ファイル（`e6_cases.py`・`e6_evidence.py`・`e6_harness.py`・`e6_spec_fixture.py`）、守るクラス、C6-A の試作、`src/` も変えていない。
- 守るクラスは AST で比較し、A・B とも 11 件 SAME。

## 6. ②の枝での前向きの確認

- 対象：`dev/w-c6-judge` の最新。
  - 作業の途中で②の枝が進んだ。そのため、始めの最新（`e58ba24`）と push の直前の最新（`8effd42`、W56 まで）の両方で確かめた。
  - ②の枝は D111（`dfe1e09`）を元にしており、D112〜D114（`e6_launcher.py` など）を含まない。
  - そのため、②の木に A のコードのコミット `afe539c` を試しに merge した（`git merge --no-commit --no-ff`、別の worktree）。試験の後に `git merge --abort` で戻した。コミットも push もしていない。
- merge：どちらの元でも衝突は無かった。②が変えた 4 ファイル（`e6_cases`・`e6_evidence`・`e6_harness`・`e6_spec_fixture`）は②の版のまま（A は D111 の後にこの 4 ファイルを変えていない）。
- 試験：②の木の E-6 の判定器の試験（`support.e6_*` を import する全ファイル）、D114 の起動器の試験、D115 の試験。

| ②の元 | ファイル | UID 1000 | UID 0 |
|---|---|---|---|
| `e58ba24` | 33 | 1151 passed、3 deselected | 1151 passed、3 deselected |
| `8effd42` | 34 | 1187 passed、3 deselected | 1187 passed、3 deselected |

- 中止の後、②の worktree に変更は無い。

## 7. 回帰と静的な検査

両 UID で同一の結果。`-W error::ResourceWarning`、既定の fd の上限、UID 0 の basetemp は root の 0700 の下。

| 集合 | A | B |
|---|---|---|
| 既定の集合（D107 の集合と D115 の試験） | 2233 passed（D114 の 2150 と新しい 83） | 2362 passed（2279 と 83） |
| C6-A の全試験（`tests/prototypes/c6_foundation`） | 1082 passed | 1082 passed |
| E-6 の判定器の試験（`support.e6_*` を import する全ファイル） | 923 passed、3 deselected | 1379 passed、3 deselected |
| D80 の組 | — | 2 passed |
| `test_wp2_02_broker_process.py` | 6 passed | 6 passed |

- 既知の失敗（`test_a_peer_of_another_uid_is_refused_by_p2`）は出なかった。
- 3 deselected は、印による既定の除外。
- 静的な検査は A・B とも通る：
  - ruff format
  - ruff check
  - mypy（A 395・B 443 のファイル）
  - lint-imports（10 kept）
  - 秘密情報の検査（index と commit）
- 守るクラス（Budget・_Ledger・OwnershipRegistry・_Claims・_Gate・_running・_exclusive・_invocation）と C6-A の試作は、AST で同一（11 件 SAME）。

## 8. コミットと D114 の判断の扱い

| 枝 | コード | 記録の文書 |
|---|---|---|
| A `impl/phase-2-evaluation`（元は `d738f1b`） | `afe539c` | この文書・E-6 の仕様の 2.1・STATUS を含むコミット（コードの次） |
| B `dev/weekend-e6-development`（元は `cb5a7f2`） | `b5e6138`（`afe539c` の `cherry-pick -x`） | A の記録の文書の `cherry-pick -x`。STATUS は B 用に作り直す |

- コードの patch-id（`git patch-id --stable`）：A・B とも `652c541ec017d139ffe34525eb63dc7cc692c399`。

D114 の判断（設計担当）の扱い：

1. `E6_LAUNCHER_NOT_DEPLOYED` の門：そのまま置いた。`formal_acceptance` は変えていない。
2. 許可の寿命（4 時間）と鍵の長さ（32〜1024 バイト）：仮の値のまま。C6 は鍵の長さを起動器の anchor に任せ、自分では決めていない。
3. L1-g は段階 3、A-b・A-d は同値：変えていない。
4. W15：今回の W-C2 では取り込まなかった（2.2）。
5. E-6 の仕様の理由の一覧：`docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` 2.1（DRAFT）に `E6_ANCHOR_REFUSED`・`E6_LAUNCHER_NOT_DEPLOYED` を載せた（9 章の 2）。

## 9. 判断を仰ぐ点

1. **DS の `p1_journal_head` の事象（OD-87-8）**：
   - 期待の head は、C1 で照合した DS の記録の中の `p1_journal_head` の事象（`journal`・`tenant`・`head_hash`）から取る。journal ごとにちょうど一つで、無い・二つ・別の journal・別の tenant・形の不正は拒否する。
   - ただし、今の実の DS（`src/`）はこの事象を書かない。試験は合成の DS の記録にこの事象を書いている。
   - `src/` は変えていない（指示の範囲外）。実の DS にこの事象を書かせるか、別の出どころにするかの決定が要る。決まるまでは、実の記録に対して C6 は必ず `E6_C6_PROVENANCE` で拒否する（閉じる側に倒れる）。
   - 【D116 で決定・実装】期待の head は DS の記録ではなく、起動器の操作の記録（L11）の `p1_journal_head` の確定の行から取る（11 章）。
2. **E-6 の仕様の理由の一覧の置き場所**：
   - 正式な受入の判定の理由の一覧は、既存の文書には無かった。そのため `docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` に 2.1 節（DRAFT）を新しく作り、`E6_ANCHOR_REFUSED`・`E6_NO_TRUSTED_LAUNCHER`・`E6_LAUNCHER_NOT_DEPLOYED`・`E6_NO_PERMIT` を載せた（D114 の判断 5）。
   - 置き場所と文言の確認を求める。
   - C6 の `E6_C6_*` の符号はこの文書（2.1 の表）に置き、仕様には載せていない。W-C3 で受入の経路につなぐ時に、仕様へ移すかを決める必要がある。
3. **M-C2-8a（所有者を確かめない）は UID 0 でだけ殺せる**：
   - UID 1000 では、他のアカウントが所有するファイルを作れない。そのため試験は「方針の uid を 0 にする」形をとり、C3 のロックの段で `E6_C6_SOURCE` で先に拒否される。C2 の所有者の確認そのものには届かない。
   - 両 UID で殺すことは示せない。限界として記録する。
4. **M-C2-9c の形**：
   - 段 2 の `expired()` の行だけを外す変異は、元のコードと同値だった。C6-A の `Budget` 自身が期限の後の WORK を拒否するので、観測できる振る舞いが変わらない。
   - そこで「注入の時計の代わりに止まった時計（−1）を使う」形で固定の変異を実装した。変異の一覧の文言（「段 2 の期限の確認を外す」）との差の確認を求める。
5. **合成の上限と寿命**：試験の `Limits`・方針の値、許可の寿命（4 時間）、鍵の長さ（32〜1024 バイト）は、すべて仮の値（D114 の判断 2、B8 で固定）。
6. **W15**：取り込んでいない（2.2）。段階 3 に回すことの確認を求める。
7. **段 12 の位置づけ**：段 12 は検出の層（OD-87-5）。使った bytes は段 8 で照合した不変の bytes なので、源の差し替えは使用に届かない（S-C6-3 の試験）。段 12 の不一致は、受入の拒否（`E6_C6_POST_DIGEST`）として記録する。

## 10. 確かめていない点（unverified）

- 実の DS の記録に `p1_journal_head` が書かれる形（9 の 1）。
- free-threaded の CPython での門の振る舞い（主張しない）。
- プロセスをまたぐ部分、memfd の封印（段 6）、別の UID の収集の主体（段階 3）。
- 実の起動器の配置（`e6-authority`・`e6-harness` のアカウント）。この container では `E6_LAUNCHER_NOT_DEPLOYED` のまま。
- 実装した agent 自身の確認は、独立の審査ではない。

## 11. D116 での変更と決定（設計担当の決定。D116 追記）

### 11.1 期待の head の出どころ（D115 の判断 1）

D95 7.2 の段 4（「期待の head は DS の記録から取る」）と、この文書の 2.1 の段 4・段 8 を、次のとおり変えた。

- **変えたこと**：期待の head は、DS の記録の `p1_journal_head` の事象ではなく、**起動器の操作の記録（L11 の HMAC の鎖）**の `p1_journal_head` の行から取る。
  - 権威（起動器）は、実行を終えた時（P1・P2 が止まった後、照合より前）に、P1 の journal の head を自分で読み（`TrustedLauncher.confirm_journal_head`：read-only の URI から `VACUUM INTO` で像を作り、C5 で開いて `verify_tenant`）、`launch_id`・`journal`・`tenant`・`tenant_seq`・`head_hash` を操作の記録に書いて確定させる。同じ launch・journal の二度目の確定は拒否する。読みの失敗は `head_refused` の行を書いて拒否する。
  - C6 の段 4 は、起動器の記録を照合して（`journal_head_rows`）、この launch の確定の行を取る。行が無い・別の launch の行だけ・二つある・形が不正・記録の検証に失敗する時は `E6_C6_PROVENANCE` で拒否する。段 8 は、C5 の head が確定の head と一致することを求める。
- **理由**：実の DS は P1 の journal を見ない。DS に書かせても、値を渡すのは P1・P2 になり、照合される側が自分で申告することになる。起動器は P1・P2 の外の権威（L1）で、自分で読んだ値を自分の鍵の鎖に書く。
- **変えていないこと**：DS の配置と記録の形（L10、E-5 の配置）。試験の支えは DS の記録に `p1_journal_head` の事象を書き続けるが、C6 はもう読まない（照合にも使わない。判断を仰ぐ点として D116 の文書に書いた）。
- **試験**：確定の後に journal を差し替えると拒否（別の journal・後の状態）、行が無い・別の launch の行・別の journal の行・不一致で拒否、起動器の記録の改ざんで拒否（`tests/unit/test_d115_c6_minimal.py`、`tests/unit/test_d116_launcher_q01.py`）。凍結した `1924851` では、確定の後に差し替えた journal が受け入れられることを先に再現した（`w3_repro.py`、両 UID）。

### 11.2 そのほかの決定

| 項目 | 決定 |
|---|---|
| `E6_C6_*` の理由の符号 | `docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` 2.1 節の一覧に加えた（9 章の 2） |
| M-C2-8a（所有者を確かめない） | UID 0 でだけ確かめる（9 章の 3）。UID 1000 で殺せないのは限界として記録したまま |
| M-C2-9c の形 | 今の形（止まった時計 −1）のままにする（9 章の 4） |
| 合成の上限・寿命・鍵の長さの仮の値 | B8 で固定する（9 章の 5） |
| W15 | 段階 3 に回す（9 章の 6） |
