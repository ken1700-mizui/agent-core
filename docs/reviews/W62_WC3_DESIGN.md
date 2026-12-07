# W62：W-C3（受入の経路の付け替え）の詳しい設計（DRAFT）

- 作成：② pre-dev（Claude Code ②）。2026-12-07。文書のみ。
- 指示：【W62 W-C3の設計】（原文は証拠の枝 `claude/w62-evidence` の `reviews/w62/W62_INSTRUCTION.md`）。
- 置き場：`dev/plan-c-sg1`（2964485 の上）。A・B・`dev/w-c6-judge` には何も push していない。
- 実装は①（D121 の判定器の取り込みの後）。この文書は、その前に設計と試験の計画を固めるためのもの。
- ラベル：【確認済み】は手元で読んだか走らせて確かめたこと。【提案】は②の案。【推測】は確かめていないこと。
- 費用は $0。走らせたのは手元の合成の試験だけ（UID 0 と 1000）。

## 0. 前提と、見た木

### 0.1 読んだ木【確認済み】

| 名 | commit | 備考 |
|---|---|---|
| A `impl/phase-2-evaluation` | `68d2f72` | c15d399 の後は文書だけ（D119 の記録） |
| B `dev/weekend-e6-development` | `1f80e3a` | 1c0304a の後は D119（coordinator・capabilities・prepare_vm）。受入の経路のファイルは変わっていない |
| 判定器 `dev/w-c6-judge` | `0e519df` | 凍結。`tests/support` の変更は `e6_cases.py`（+23/−4）、`e6_evidence.py`、`e6_harness.py`、`e6_spec_fixture.py` |
| 取り込みの後の近似（以下 JB） | B `1f80e3a` ＋ 判定器の `tests/support` の差分（`dfe1e09..0e519df`）を手元で `git apply --3way` | 4 ファイルとも衝突なしで当たった。**手元だけ。どこにも push していない**。①の D121 の取り込みそのものではない（全体の merge は無関係な履歴どうしで多数の衝突が出た。それは①の仕事） |

受入の経路の 5 ファイルは、A と B で同じ内容（blob が一致）【確認済み】：

| ファイル | blob | 行数 |
|---|---|---|
| `tests/support/e6_trust.py` | `2a2c465` | 1469 |
| `tests/support/e6_c6.py` | `2368e02` | 1155 |
| `tests/support/e6_launcher.py` | `3fb5965` | 1334 |
| `tests/support/e6_cases.py` | `1aedfc1` | 1917 |
| `tests/support/e6_independent.py` | `8cc418c` | 276 |

- **指示の「B だけの部品（e6_cases、e6_independent など）」は、今の木では当たらない**【確認済み】。この 2 つは A にもあり、中身も同じ。B だけにあるのは `e6_replay.py`・`e6_export.py`・`e6_artifacts.py`・`e6_coordinator.py`・`e6_collect.py` など（6 章）。
- 判定器が変えるのは `e6_cases.py` だけで、`e6_trust.py`・`e6_independent.py`・`e6_c6.py`・`e6_launcher.py` は変えない。取り込みの後の `e6_cases.py` は、36 行目に 1 行、880 行目の後に 18 行増える。そのため、それより後ろの行の番号は 19 ずつ下がる（1 章の表に両方の番号を書く）。

### 0.2 W49 の記述との違い（見つけた古い箇所）【確認済み】

- W49 6.1.1 の `_retained_problem（e6_trust.py:1183〜1194）`・`_relocated（:1283）` は、P108 の時点の番号。今は `_retained_problem` が 1240〜1256、`_relocated` が 1344〜1379。
- 6.1.1 の 7 か所（`e6_cases.py` と `e6_independent.py` の番号）は、今の A・B でも同じ番号のまま。

## 1. 今の受入の経路の地図

### 1.1 呼び出しの順と、各段が読むもの【確認済み（コードを読んだ）】

`e6_trust.formal_acceptance`（1145〜1237）の中は、次の順に進む。

| 段 | 関数（行） | 読むもの | パスを使うか |
|---|---|---|---|
| a | `anchor_kind`（918） | anchor の型 | 使わない |
| b | `verify_grant`（946） | grant の MAC | 使わない |
| c | bundle の MAC（`_BUNDLE_DOMAIN` v1、`VerifiedRun.body`（902）） | bundle の記憶の中の値 | 使わない |
| d | `digest(bundle.evidence)` と `evidence_digest` の照合 | `RunEvidence` の記憶の中の値（`record_path` の文字列を含む） | 使わない（パスの文字列を符号化するだけ） |
| e | spec・code・collector・inputs・legacy・`ledger.check`・`bundle.replay.result` | 記憶の中の値 | 使わない |
| f | `_retained_problem`（1240） | 保持のディレクトリの `is_symlink`・`is_dir`、`_inside`（835） | **パスで stat する** |
| g | `_use_verified`（1410）→ `ExportLedger._take_lease`・`_held_problem`（1108） | lease、保持したディレクトリと lock の記述子 | `_held_problem` が**パスで lstat する** |
| h | `_locked_use`（1438） | 保持した lock の記述子に `flock` | 使わない（記述子） |
| i | `_make_copy`（1289） | `tempfile.mkdtemp` で私的な複製の場所を作り、開き、`/proc/self/fd/N` を確かめる | **パスで作り・開き・stat する** |
| j | `_verify_and_use`（1382）→ `_walk(kept.fd, sink=copy.fd)`（278） | 保持したディレクトリを記述子から一度走査し、同じバイトを複製に書く | 使わない（記述子からの相対） |
| k | `_relocated`（1344） | 証拠の中のパスを `/proc/self/fd/N/...` に付け替える | 開かない（パスを作るだけ） |
| **l（使用の段）** | **`_accept`（e6_cases 1752）とその下** | 複製を**パスで**開き直す（1.2 の U1〜U7） | **使う** |
| m | `_walk(copy.fd)` | 複製を記述子から再走査し、使用の間の変化を見る | 使わない |
| n | `_remove_copy`（1330） | 複製を空にし、`lstat`・`rmdir` をパスで | **パスで lstat・rmdir** |
| o | `flock(LOCK_UN)`、`_end_lease` | — | 使わない |
| p | 出所（`collector.provenance`）、anchor の種類、`e6_launcher.qualification`（513） | 記憶の中の値 | 使わない |

bundle を作る段（`SyntheticLauncher.verify_run`（570）→ `_bundle`（636））は `formal_acceptance` の前にある。そこでは B の `e6_replay.replay_export` が export をパスで読み、作業の場所に私的な写しを書き（`e6_replay.py:275〜276`、`_snapshots` の `from_dump`（209））、その写しに `accept_e6` をかける（322）。この replay の判定は、`formal_acceptance` では「PASS でなければ UNCONFIRMED」の関門にだけ使う（段 e）。正式の判定は段 l で作り直す。

### 1.2 使用の段（`_accept` とその下）でパスを開く所【確認済み（7 か所。U5 だけは静的）】

| # | 場所（今の A・B） | 取り込みの後（JB） | 開くもの | 計測で見えたか |
|---|---|---|---|---|
| U1 | `e6_cases.py:1790` `load_record` → `e6_evidence.py:95` `SupervisorRecord.inspect(path)` | 1809 | 主記録・head を読み、**記録の lock を取る**（`record.py:106 _lock`） | 見えた（全 fixture） |
| U2 | `e6_cases.py:1845〜1853` `DiagnosticSource(…).verify()` → `:405` `verify_diagnostic(record_path)` | 1864〜1872、406 | 診断・診断の head | 見えた（全 fixture） |
| U3 | `e6_independent.py:263` `e.verify()`（DIAG-01） | 263 | 診断・診断の head（2 回目） | 見えた（DIAG-01 の fixture） |
| U4 | `e6_cases.py:435` `content_identity()` → `verify()`（`_bind_independent` の 1477 から） | 436、1496 | 診断・診断の head（3 回目） | 見えた（DIAG-01 の fixture） |
| U5 | `e6_cases.py:672` `x.diagnostic.verify()`（removal の case） | 673 | 診断・診断の head | **見えない**。4 つの fixture は、診断を持つ実行を含まない（`executions_with_diagnostic = 0`）。B の coordinator の経路（`e6_coordinator.py:1283`、`e6_collect.py:273`）で通る【確認済み：静的】 |
| U6 | `e6_cases.py:1359` `reconstruct()` → `e6_p1_journal.py:305〜326` | 1378 | 写しの journal を `is_symlink`・`is_file`・`stat`。`TemporaryDirectory` を作り、`shutil.copyfile` し、`dump`（読み込み専用の接続）と `SqliteJournal.open_read_only`（**`journal.db.lock` を作って truncate する**） | 見えた（B の実の replay） |
| U7 | `e6_cases.py:1663`・`:1693` `contained_diagnostic`（1425） | 1682・1712、1444 | `os.path.islink`（lstat）と `abspath`：パスによる場所の認可 | 見えた（DIAG-01 の fixture で 1693 からの lstat が 1 回） |

- 使用の段は、読むだけでなく**書いてもいる**【確認済み】。U6 は一時のディレクトリを作り、journal を写し、`runtime_lock` の lock のファイルを作って truncate し、最後に消す。U1 は記録の lock を取る（D85-B の複製の lock のファイルに対して）。

### 1.3 計測：一回の正式の受入で、どこで何回パスを使うか【確認済み】

方法（P108 の `dr1_opens.py` を直した）：

- `sys.addaudithook` で次の事象を全部記録する：`open`、`os.listdir`、`os.scandir`、`sqlite3.connect`、`shutil.copyfile`、`os.chmod`、`os.mkdir`、`os.rmdir`、`os.remove`、`os.rename`、`tempfile.mkdtemp`、`os.truncate` など。
- `os.stat`・`os.lstat` には監査の事象が無い。そのため、関数を包んで数えた（`pathlib` と `os.path.islink` もこれを通る）。
- **パスで絞らない**。P108 の script は「保持のディレクトリの名を含むパス」だけを数えた。この絞り方だと、正式の経路で `_accept` が読む `/proc/self/fd/N/...` の複製も、記述子からの相対の名も数えない。P108 は `accept_e6` を直接呼んだので、その数（下の P108 の方法の行）は正しかった。
- 段ごとに分けた：`bundle`（`verify_run`）、`pre_use`（`formal_acceptance` の入口から `_accept` の前まで）、`use`（`_accept` の中）、`post_use`（`_accept` の後）。
- 走らせた所：A・B・JB の 3 つの木。UID 0 と 1000。`SigIgn: 0000000001001000` を確かめた。合計 28 件の JSON（A は実の replay を飛ばす）。
- script と出力は証拠の枝の `reviews/w62/scripts/`・`out/`。

**使用の段（`_accept` とその下）の、証拠のファイルへの操作の数**（A・B・JB で同じ。UID 0 と 1000 で同じ）：

| fixture | 証拠の形 | パスで開く（`open`） | パスで stat・lstat | その他の操作 | 木 |
|---|---|---|---|---|---|
| 正式・代わりの replay（D81 の fixture） | 主記録、診断、ISO-NNP。P1 なし | **5**（主記録 1・head 1・lock 1・診断 1・診断の head 1） | 0 | 0 | A・B・JB |
| 正式・DIAG-01（D85-C の fixture） | 上に DIAG-01 を加える | **9**（主記録 1・head 1・lock 1・診断 3・診断の head 3） | 1（U7） | 0 | A・B・JB |
| 正式・実の replay（D76-B の fixture、FC-08） | 主記録、診断、P1 の journal | **9**（複製 6：主記録・head・lock・診断・診断の head・journal。U6 の私的な写し 3：ディレクトリ・`journal.db`・`journal.db.lock`） | **22**（うち `/proc/self/fd/…/p1-journal-final.db` が 5） | **10**（`copyfile` 1、`mkdtemp` 1、`mkdir` 1、`scandir` 1、`truncate` 1、`remove` 2、`rmdir` 1、ファイルへの `sqlite3.connect` 2） | B（A には `e6_replay` が無い） |
| P108 の方法（`accept_e6` を直接、D72 の診断の run） | DIAG-01 | **9**（P108 と同じ） | 1 | 0 | A・B・JB |
| 参照：W-C2 の C6（D115 の fixture）の消費 | 主記録、診断、journal | **0** | 0 | 0（`sqlite3.connect(":memory:")` が 2 回。C5 の deserialize） | A・B・JB |

- **JB では、実の replay の正式の受入が使用の段まで届かない**【確認済み（手元の近似）】。replay の判定が UNCONFIRMED になり、`formal_acceptance` が段 e で止まる。理由は「`qualification PF-10: no out-of-VM record of the manifest digest`」「`PF-11: … procedure digests`」。判定器が `RunEvidence.preflight_ledger` を足したのに、B の `e6_replay.replay_export` はそれを渡さずに `RunEvidence` を作る（`e6_replay.py` の `cases.RunEvidence(...)`）。**D121 の取り込みで、export と replay が `preflight_ledger` を運ぶか、権威が渡すかを決めないと、B では正式の受入が使用の段に届かない**。これは W-C3 の前提として①に伝える（7 章 D-13）。
- 使用の段より前（`pre_use`）のパスの操作：パスで開くのは 1 回（`_make_copy` の `mkdtemp` の場所）。stat・lstat は 5 回（`_retained_problem` の 1247 で 2 回、`_held_problem` の 1121 で 1 回、`_make_copy` の 1301・1306 で 2 回）。保持のディレクトリの各ファイルは、記述子からの相対で 2 回ずつ開く（`_walk` の 189・353）。
- 使用の段より後（`post_use`）：パスで開くのは 0。`_remove_copy` が lstat を 1 回、`rmdir` を 1 回する。
- `bundle` の段（`verify_run`）は、実の replay で 258 の操作がある（export をパスで読む、私的な写しを書く、`accept_e6` が写しをパスで読む、`chmod`、`_contents`）。W-C3 の構造の基準の外（7 章 D-9）。

**まとめ**：今の経路で、使用の段にパスを開く所は **7 か所（U1〜U7）**。一回の受入で開く回数は、証拠の形によって **5・9・9（＋stat 22、その他 10）**。使用の段より前と後にも、パスによる確認が **4 か所**（`_retained_problem`、`_held_problem`、`_make_copy`、`_remove_copy`）ある。

## 2. 付け替えの後の形

### 2.1 全体の形【提案】

```
formal_acceptance(spec, bundle, *, anchor, collector, ledger)
  段 a〜e はそのまま（bundle の形は 3.2 の v2）
  anchor が OwnerAnchor（合成）→ 使用の段に入らず UNCONFIRMED（E6_NO_TRUSTED_LAUNCHER）  … D-1
  _retained_problem：保持のディレクトリが、保持した identity のまま、その場所にあるかを lstat で照らす（開かない）  … D-10
  ExportLedger の lease を取る（今と同じ。解放と並行の確認を拒む）
  pipeline = e6_launcher.acceptance_pipeline(anchor, bundle, ledger)   ← 権威が Config を作る。呼び手は何も注入できない
  evidence = pipeline.verify()          ← C6 の段 1〜9（保持した dir_fd から C2 で読み、C1・C4・C5 で照合）
  outcome = pipeline.consume(evidence, lambda lease: _accept_verified(spec, bundle.evidence, lease, collector, formal=True))
                                         ← 段 10〜13（使用、使用の後の再読み、処分）
  lease を終える
  outcome を判定に写す（2.4 の表）
  段 p はそのまま
```

- D85-B の私的な複製（`_make_copy`・`_relocated`・`_verify_and_use`・`_remove_copy`、`/proc/self/fd`）は**全部なくす**。
- 照合と使用は、権威のプロセスの中で、同じ不変の `bytes`（`VerifiedEvidence`）に対して行う（W49 2.3、OD-87-3 の案 A）。
- C6 の入力は全部、権威の側から来る：
  - `dir_fd`：`ExportLedger` が保持したディレクトリの記述子（`_hold_dir`）。
  - 目録：bundle の `retained`（大きさと SHA-256。3.2）と、ledger が保持したディレクトリ・lock の `(st_dev, st_ino)`。
  - `Layout`：主記録の名（`deadline-supervisor.log`）と、P1 の journal の名と tenant。
  - `Config`：記録の鍵（＝診断の鍵）、診断の問い（spec から作る。2.2 の U2）、合成の上限、会計、時計、`OwnershipRegistry`（権威ごとに 1 つ）。
- 新しい入口 `e6_launcher.acceptance_pipeline` を足す。`LauncherAnchor` が持つ起動器から `Launch` を引く。そのため、bundle の本文に `launch_id` を入れる（3.2）。

### 2.2 1 か所ずつの対応表【提案】

| # | 今 | 置き換え | 入口 | 使用の段に残る確認 |
|---|---|---|---|---|
| U1 | `load_record(evidence.record_path, key, manifest)`（記録の lock を取る） | `lease.record_id`・`lease.events()` | **C1** `SupervisorRecord.verify_bytes`（C6 の段 8。partial は段 8 で拒否） | `lease.record_id == spec.manifest.record_id`（今の `load_record` の 2 つめの確認）。lock は使用の段で取らない。段 3 の C3 `acquire_lock_at` が段 13 まで持つ |
| U2 | `DiagnosticSource(path, …).verify()` | `lease.diagnostic_rows()`（段 8 の C4 の結果） | **C4** `verify_diagnostic_bytes`（段 8 で一度だけ。問いは spec の `manifest.record_id`・`diag_scope`・`run_id`・`diag_required`・`diag_approved_empty`） | 不完全な収集は段 8 で拒否（判定への写し方は D-6） |
| U3 | `e6_independent.py:263` `e.verify()` | `judge_independent` に、照合済みの診断（行と「完全」）を渡す。`e.verify()` は呼ばない | C4 の結果（U2 と同じもの） | DIAG-01 の source の identity（`record_id`・`scope`・`run_id`・`required`・`approved_empty`）が、承認した問いと**全部**同じこと（今は `(record_id, scope)` と `run_id` だけを比べる）。違えば FAIL（D-5） |
| U4 | `content_identity()` → `verify()` | `digest(list(rows))` を `_accept_verified` で一度だけ計算し、`_bind_independent` に渡す | C4 の結果 | 観測の `content_digest` との一致（今と同じ） |
| U5 | `x.diagnostic.verify()`（removal） | 照合済みの診断の行から、`kind == "removal"`・受付・対象で絞る | C4 の結果 | source の identity の一致（U3 と同じ規則） |
| U6 | `reconstruct(P1Snapshot)`：パスで写し、`open_read_only` | `reconstruct_verified(lease.journal(name), tenant, attempt)`：`VerifiedJournalSnapshot` の読み手だけで組み立てる | **C5** `open_verified_bytes`（段 8 で照合、段 11 で `lease.journal`） | `P1Snapshot.digest`（正準の dump の SHA-256）が、照合した像の dump と同じこと（3.4、D-3）。**C5 に読み手が足りない**（`reservation`・`ledger_entries` と正準の dump が無い。D-4） |
| U7 | `contained_diagnostic`：同じ絶対パスで、リンクでなく、記録の鍵で読む | 構造で保つ：診断は `VerifiedEvidence` の外からは来ない。source は identity の一致と鍵の一致（`hmac.compare_digest(source.key, config の記録の鍵)`）だけで認める | — | パスは見ない |
| 前 f | `_retained_problem`（`is_symlink`・`is_dir`・`_inside`） | 保持したディレクトリの identity を、パスの lstat と照らす（開かない）。`_inside` はなくす（C6 の目録の結び付け、段 7 が代わる） | C6 段 3（`fstat(dir_fd) == 目録のディレクトリ`）、段 7 | 場所の確認は閉じた側の追加の検査として残す（D-10） |
| 前 g | `_held_problem` の lstat | 前 f にまとめる | — | — |
| 前 i〜k | `_make_copy`・`_walk(sink=)`・`_relocated` | なくす | C6 段 5（C2 `read_at`）・段 6 | — |
| 後 m〜n | `_walk(copy.fd)`・`_remove_copy` | C6 段 12（源を C2 で同じ inode から読み直し、digest を照らす）と段 13（処分） | C2、C6-A | 使用の後の変化の検出の対象が「複製」から「源」に変わる |
| 錠 h | `_locked_use` の `flock(held.fd)` | C6 段 3 の C3 `acquire_lock_at`（lock の inode を目録と照らす） | C3 | 競合は `E6_C6_SOURCE`（2.4） |

### 2.3 `_accept` の分け方【提案】

- 判定の本体（`_accept` の 1773〜1917 行の、母集団・事例・trace の判定）は変えない。
- 入口を 2 つにする：
  - `_accept_verified(spec, evidence, lease, trust, *, formal)`：正式の経路。記録・診断・P1 を `lease` からだけ得る。`evidence` の中のパスの欄は**一度も参照しない**。
  - `accept_e6(spec, evidence, *, trust)`：非正式の経路（replay の関門、合成の試験）。今のまま、パスで読む。
- 共通の部分は、「照合済みの入力」（記録の id と事象、診断の行と完全さ、P1 の読み手）を引数で受ける内部の関数にまとめる。`accept_e6` はパスから、`_accept_verified` は `lease` から、その入力を作る。
- 多重の防御として、`_accept_verified` に渡す `RunEvidence` の中のパスの欄を、開けない印のパス（例：`PurePosixPath("/nonexistent/e6-c6/<名>")`）に置き換える【提案】。誤ってパスを開けば、例外で閉じた側（FAIL）に落ちる。`evidence_digest` は置き換えの前の値で照らしてある（段 d）ので、置き換えは digest に影響しない。

### 2.4 C6 の結果から判定への写し【提案】

| C6 の結果 | 正式の判定 | 理由 |
|---|---|---|
| `accepted`（ACCEPTED、後始末を確認済み） | `use` の判定（`_accept_verified` の結果）のまま | — |
| `E6_C6_LAUNCH`・`E6_C6_EVIDENCE` | FAIL | 権威と発行の不正 |
| `E6_C6_SOURCE`（lock の競合・inode の不一致・別の pipeline の主張） | FAIL（理由の文に「SupervisorRecordBusyError」を残す） | 今の `_locked_use` と同じ側 |
| `E6_C6_PROVENANCE`・`E6_C6_INVENTORY`・`E6_C6_DIGEST`・`E6_C6_ACQUIRE` | FAIL | 今の「its content is not the verified content」と同じ側 |
| `E6_C6_VERIFY`（C1 の失敗、partial） | FAIL | 今の `main record:` の FAIL と同じ |
| `E6_C6_VERIFY`（C4 の不完全） | **UNCONFIRMED**（D-6） | 今の `_accept` は「diagnostic: …」を missing にする。N2-2 の期待（PASS にならない。今は UNCONFIRMED）を保つ |
| `E6_C6_BUDGET`・`E6_C6_DEADLINE` | UNCONFIRMED | 証拠の不正ではなく、確かめられなかった。PASS にはしない |
| `E6_C6_POST_DIGEST`（使用の後の源の変化） | FAIL | 今の「the verified copy changed while it was used」と同じ側 |
| `E6_C6_USE`（`_accept_verified` の例外） | FAIL（D-11） | 今は後始末の後に例外を投げる。C6 は例外を `Outcome` にする |
| `CLEANUP_INCOMPLETE` | FAIL | W49 2.3 段 13 |
| `BaseException`（KeyboardInterrupt など） | 処分の後に投げ直す（C6 の今の振る舞い） | lock・主張・lease を残さない |

- 理由の文は、今と同じ「`the retained evidence: `」で始め、C6 の code と detail を続ける。既存の試験の期待の文は、この形に一度だけ直す。

## 3. 型と `evidence_digest` への影響

### 3.1 何の digest が、何から作られるか【確認済み】

| digest | 作る所 | 中身 | パスを含むか |
|---|---|---|---|
| bundle の `evidence_digest` | `_bundle`（687）`digest(evidence)` | `RunEvidence` の dataclass の全欄（型の名 `module.qualname` を含む） | **含む**：`record_path` は `{"path": 文字列}` として入る。`DiagnosticSource`・`P1Snapshot` は `evidence_identity` を持つので、それらのパスは入らない |
| 独立の実行の `evidence_digest`（観測） | `e6_harness.py:493` ほか `digest(ix.evidence)` | DIAG-01 なら `DiagnosticSource` の型の名と `evidence_identity` | 含まない |
| `content_digest`（観測） | 収集の側 `digest(list(verdict.rows))` | C4 の行 | 含まない |
| P1 の `snapshot_digest`（観測） | `e6_p1_journal.dump` の SHA-256 | 正準の dump（表の行の JSON） | 含まない |
| bundle の MAC | `VerifiedRun.body()` と `_BUNDLE_DOMAIN`（v1） | grant、export の digest、`evidence_digest`、replay、`evidence_dir`、`retained` | `evidence_dir` を含む |
| C6 の `VerifiedEvidence` の MAC | `e6_c6._mac`（302） | launch、serial、各ファイルの digest、record_id、head | 含まない |

### 3.2 変わるもの【提案】

1. **`VerifiedRun` の本文を v2 にする**：
   - `launch_id` を入れる（2.1 の `acceptance_pipeline` が `Launch` を引くため）。
   - `retained` を「名 → (大きさ, SHA-256)」にする（C6 の目録は大きさが要る。今は SHA-256 だけ）。
   - `_BUNDLE_DOMAIN` を `agent-core/e6-verified-run/v2` に上げる。v1 の bundle は検証で必ず落ちる（試験 D-2）。
2. **bundle の `evidence_digest`**：
   - W-C3 は `RunEvidence` の欄を変えない（パスの欄も型も残す。使用の段で参照しないだけ）。そのため、W-C3 による変化は無い。
   - ただし**判定器の取り込み（D121）で、`RunEvidence` に `preflight_ledger` の欄が増え、digest は変わる**【確認済み：JB の `e6_cases.py` の差分】。どちらも同じ commit の中で作って照らすので、互換の問題は無い。値を書き込んだ試験も見つからなかった【推測：64 桁の固定の値を grep で探していない】。
3. **観測の `evidence_digest`（DIAG-01）**：変わらない。条件は `DiagnosticSource` と `P1Snapshot` の型の名（module と qualname）と `evidence_identity` の中身を変えないこと。W-C3 ではこの 2 つのクラスを動かさない、名も変えない【提案】。P108 の案（符号化の名を固定の文字列にする）は、型を動かす時まで延ばす（D-12）。
4. **`content_digest`**：
   - C6 は C4 の行を `json.dumps(..., default=str)` で文字にして持ち、`diagnostic_rows()` で `json.loads` する（`e6_c6.py:895`・`:416`）。
   - 行が JSON の値だけなら、往復で digest は変わらない【推測】。`canonical` はリストとタプルを同じに扱い、写像の鍵を並べ替える。
   - JSON でない値が行にあれば `str` に変わり、digest が変わって「the collection content is not the observed one」になる。閉じた側だが、正しい証拠を落とす。**試験 D-1 で先に確かめる**。だめなら C6 に C4 の結果をそのまま（不変の形で）持たせる。
5. **replay と DIAG-01 の照合（N2）**：
   - identity は変わらない。N2-1〜N2-7 の期待はそのまま（W-C4 の範囲）。
   - DIAG-01 の判定は、U3 の置き換えで「source の identity が承認した問いと全部同じ」を求める。同じ収集なら一致するので、N2-1・N2-7 は PASS のまま【推測】。
6. **export の digest（`manifest_sha256`）**：export の形式は変えない。変わらない。

### 3.3 P1 の journal の像【確認済み＋提案】

- C6 の段 8 は、証拠の journal の**バイト**が、起動器の確認した head の像（`journal_head_image`。権威が `VACUUM INTO` で作った、WAL の無い像）と同じことを求める（D118 の追記、`e6_c6.py:861`）。
- B の replay が保持する journal は、export の JSON から `from_dump` で作り直した別の像（`e6_replay.py:209`）。
- 手元で確かめた【確認済み】（`out/image_check_B.txt`）。FC-08 の export の journal を `from_dump` で作り直し、その DB を `VACUUM INTO` した。結果は「正準の dump は同じ、バイトは違う」。どちらもヘッダの 18・19 バイトは 1（rollback 形式）。
- 同じ DB を `VACUUM INTO` しただけでバイトが変わる。したがって、replay の像を保持したままでは、**C6 の段 8 は正しい証拠を必ず `E6_C6_PROVENANCE` で拒む**【推測：起動器の像の作り方から。実の起動器の像で比べてはいない】。
- 【提案】（D-3 の案 A）：
  - 保持する journal を、起動器の head の像そのものにする。
  - `_bundle` は、replay の像の代わりに `journal_head_image(anchor, launch)` を保持のディレクトリに置く。
  - その時に、3 つの値が全部同じことを確かめる。違えば bundle を作らない（`TrustError`）：
    1. 像の正準の dump の digest
    2. export の P1 の snapshot の digest
    3. 最後の読み取りの観測の `snapshot_digest`
  - この確認は「P1 が最後の読み取りの後に何も書いていない」ことも確かめる（閉じた側）。

### 3.4 型の欄の扱い【提案】

- `RunEvidence.record_path`・`DiagnosticSource.record_path`・`P1Snapshot.path` は `Path` の型のまま残す。理由：
  - `accept_e6`（非正式）と、replay の codec と、`evidence_digest` がこの形を使う。
  - 欄を消すと digest と codec の両方が変わる。
- 正式の経路では、2.3 のとおりこの欄を参照しない。その保証は 3 つ：
  - 構造の試験（S-1）
  - 開けない印への置き換え（2.3）
  - 静的の確認（S-4）
- W49 6.1.1 の「使用の段では、照合済みの `bytes` の持ち物（パスを持たない型）に変える」は、`lease`（C6 の `Lease`）がその型に当たる、と読み替える【提案。D-12 で確認】。

## 4. T17-F7（export の digest の真正性）の扱い

### 4.1 今の状態【確認済み】

- C02 の T17-F7（INFORMATIONAL、B）：試験の中で権威が「保持する」export の digest は、export 自身の目録の digest（`manifest_sha256`）。それを呼び手が `ledger.retain(run_id, digest)` か `TrustedLauncher.retain_export(launch, digest)`（`e6_launcher.py:1207`）で渡す。真正性は「export を書いた者のバイト」でしかない。
- 今の B で `retain_export` を呼ぶのは試験だけ。`tests/support` と `tools/e6` には呼ぶ所が無い【確認済み：grep】。E-6 で誰が export を書き、誰が digest を保持させるかは、コードで決まっていない。
- 起動器は `retained`（export の digest）と `verified`（bundle の MAC）の行を `OperationRecord` に書く（MAC の鎖。`verify_record` で VM の外のオーナーが確かめる。`e6_launcher.py:678`）。
- anchor の鍵は、オーナーの鍵から導いた bundle の鍵（`derive_keys(owner).bundle`、910・915）。VM の外のオーナーの写しから、bundle の MAC を作り直せる。

### 4.2 設計担当の決定（Q04）と、そこから決まる形【提案】

決定：「T17-F7 は W-C3 の範囲に入れる。VM から出たものは信じず、VM の外で照らす（B10）とつなげる。」

**W-C3 で作るもの（VM の中の側と、照らす道具）**：

1. `retain_export(launch, export_dir)`：
   - 呼び手から digest の文字列を受けない。
   - 権威が export のディレクトリを記述子から上限つきで一度だけ読み、目録の digest を自分で計算する（`e6_artifacts` の目録の規則を使う）。
   - その値を ledger と `OperationRecord` の `retained` の行に書く。
   - 書いた者が別の digest を名乗っても使わない。食い違いは記録して拒む。
2. bundle の本文の digest を `verified` の行に入れる（今は `bundle_mac` だけ）。これで VM の外で、本文から MAC を作り直して照らせる。
3. VM の外で照らす道具 `offline_check(record_bytes, export_dir, bundle_body, owner_key)` を作る（置き場は 6 章）。VM の中で計算した値は一つも信じない：
   - `verify_record(record_bytes, owner_key, sealed=True, session=…)`：記録が切れていない、並びが正しい、封がある。
   - export の目録の digest を、VM の外に出した export のバイトから**計算し直し**、`retained` の行の値と比べる。
   - bundle の本文から、オーナーの写しで導いた鍵で MAC を**作り直し**、`verified` の行の `bundle_mac` と比べる。本文の `export_digest` が、計算し直した値と同じこと。
   - 【提案。D-14】VM の外で replay をもう一度走らせ、`evidence_digest` と replay の判定が本文と同じことを比べる。
4. 合成の試験 F-1〜F-6（5 章）。

**B10（W-C13）に残すもの**：

- 道具を走らせる手順、場所（オーナーの機械か独立の担当の機械）、担当（OD-W49-13）。
- export と記録を VM の外に出す経路と、保管（OD-W49-8b）。
- 実の E-6 の出力での実行と、その記録。鍵の写しの扱い（W50 K-3・K-8）。

**境目**：W-C3 の合格は「道具が合成の改ざんを全部見つけ、VM の中の値を一つも信じない」まで。実の出力で照らして合格することは B10 の合格。

**防がないもの**【提案】：

- VM の中の root か guest のカーネル（TCB）が、export を書く前に中身を偽ること（1.3 の 4 の範囲の限定）。
- 権威と同じ UID の侵害。
- 道具が見つけるのは、VM を出た後の改ざんと、記録・目録・bundle の食い違い。

## 5. 試験の計画

### 5.1 W49 6.1 の受入の基準の直し【提案。D-12】

- W49 6.1 の W-C3 の受入の基準は「N1 の全件が、訂正の前に失敗し、後に合格」。
- しかし今の D85-B の経路でも、N1-1・N1-2・N1-6・N1-8・N1-9 は合格する見込み【推測：同じ性質の既存の試験 `test_d85_a_use.py`・`test_d83_a_shared.py` は、Q03 で走らせた既定の集合（A `c15d399`、両 UID）に含まれ、合格していた。A はその後、試験を変えていない】。訂正の前に失敗させられない。
- 直し：
  - 新しい性質（下の表で「前：赤」のもの）は、訂正の前に失敗し、後に合格する。
  - すでに守られている性質（「前：緑」）は、前後とも合格する。そのうえで、守りを外す変異（5.4）を殺すことを、訂正の後に確かめる。

### 5.2 N1-1〜N1-12 の書き直し【提案】

共通：

- 正式の経路は、`TrustedLauncher`（D114）と `acceptance_pipeline`。合成の試験は UID 0 と 1000。
- 証拠の形は 4 つ：
  - (a) 代わりの replay に P1 の journal を足したもの（A・B）。
  - (b) DIAG-01（A・B）。
  - (c) 実の replay（FC-08、B）。
  - (d) removal の case の診断を持つ coordinator の run（B。U5 を通す）。
- 差し替えは、`acceptance_pipeline` の `use` を包んで決まった時点で入れる（今の `_wrap` の代わり）。

| # | 何を（今の形） | 期待（後） | 前 | 根拠 |
|---|---|---|---|---|
| N1-1 | 段 9 の発行の後に、保持のディレクトリの同じ名のファイルを rename で入れ替える | 使用は照合した `bytes` のまま。段 12 で不一致を検出して FAIL（`E6_C6_POST_DIGEST`） | 緑（使用は変わらない）＋赤（今は源の変化を使用の後に検出しない） | 今の D85-B は複製を使い、使用の後は複製だけを見直す |
| N1-2 | 発行の後に、保持のディレクトリを作り直す・入れ替える | 使用は変わらない。段 12 は保持した dir_fd から読むので、元のディレクトリを見る。元が変わっていなければ受入、変わっていれば FAIL。前 f の場所の確認は、次の受入で FAIL にする（D-10） | 緑 | `test_d85_a_use.py` の replaced directory の試験 |
| N1-3 | 発行の後に、同じ inode を別のプロセス（同じ UID）がその場で書き換える | 使用は変わらない。段 12 で検出して FAIL | 赤（検出が無い） | 同上 |
| N1-4 | 別の UID の役で、照合の後に源を書き換える | 使用は変わらない。段 12 で検出。合成では UID 1000／0 で代える。実の UID は段階 3 | 赤（同上） | — |
| N1-5 | 別の UID が権威の置き場に書く。権威に ptrace する | OS が拒む | 段階 3 だけ | W49 2.5 |
| N1-6 | 照合の前に内容を変える | FAIL（`E6_C6_DIGEST`） | 緑 | `test_d85_a_inventory.py` |
| N1-7 | 使用の間に源を変え、使用の後に戻さない | 解放の前に検出して FAIL（S-C6-8） | 赤 | 同 N1-1 |
| N1-8 | lock の競合、lock の inode の不一致 | FAIL（`E6_C6_SOURCE`）。lock・主張・lease・記述子を残さない | 緑（今は `_locked_use` が FAIL） | `test_d85_a_use.py` の contention、`test_d83_a_shared.py` |
| N1-9 | シンボリックリンク・FIFO・ソケット・ハードリンク・他の所有者・緩い mode | ブロックせずに FAIL（C2） | 緑の見込み【推測：`_walk` の検査の範囲を全部は照らしていない】 | `test_d85_a_inventory.py` |
| N1-10 | 仮の取得物を消費者に渡す。照合の途中で発行する。`_accept_verified` に `Lease` でないものを渡す | 型で拒む（S-C6-1・7）。`TypeError` か `E6_C6_EVIDENCE` | 赤（今は型の区別が無い） | D115 が C6 の単体で確かめた。正式の経路では新しい |
| N1-11 | 同じ `VerifiedEvidence` の二度目の消費と、並行の消費。**同じ bundle の二度目の正式の受入**（D-8） | 即座に拒む | 赤（今は同じ bundle を二度受け入れる。`test_d85_b_…_used_from_the_verified_copy` は 2 回とも同じ判定を期待する） | — |
| N1-12 | 権威と同じ UID の、使用の間の書き換えと復元 | 範囲の外（N4）。「主張しない」ことの記録 | 記録だけ | — |

### 5.3 新しい試験【提案】

**S：構造の基準**

| # | 何を | 期待 | 前 |
|---|---|---|---|
| S-1 | 使用の段（`_accept_verified` とその下）の、証拠のファイルへのパスの操作を、証拠の形 (a)〜(d) で数える | **0**。許すのは C5 の `sqlite3.connect(":memory:")` だけ | 赤（5・9・9＋stat 22＋その他 10） |
| S-2 | `formal_acceptance` 全体（入口から戻りまで）の操作を数える | パスで開くのは 0。記述子からの相対で開くのは、段 3（lock 1）、段 5（各ファイル 1）、段 12（各ファイル 1）だけ（D115 の参照の計測で 6＋5）。前 f の lstat は 1 回だけ | 赤 |
| S-3 | 計測そのものの確かめ：今の木（または変異 M-C3-1）で、S-1 の数え方が `/proc/self/fd` の複製と記述子の相対の開きを数えること | 0 にならない | — |
| S-4 | 静的の確認：`_accept_verified` から呼ばれる関数に、`.record_path`・`.path`・`.verify(`・`inspect(`・`reconstruct(`・`open(`・`copyfile` の参照が無い（AST） | 0 件 | 赤 |

S-1・S-2 の測り方【提案】（今回の計測の script を土台にする。証拠の枝の `scripts/test_zz_w62_opens.py`）：

- `sys.addaudithook` に、上に挙げた事象を全部登録する。段の旗が立っている間だけ記録する。**パスで絞らない**。
- `os.stat`・`os.lstat`・`os.access`・`os.readlink` を包む（監査の事象が無いため）。
- 記録した各操作を、次のどれかに分ける：
  - 保持のディレクトリ
  - 記述子からの相対
  - 記述子そのもの
  - `:memory:`
  - コード（`.py` など）
  - その他
- 「証拠のファイルへの操作」は、コードと `:memory:` を除く全部。
- 段の旗は試験の側で立てる。`acceptance_pipeline` の `use` を包み、その中だけ `use` にする。
- 両方の UID で走らせる。信号の mask（`SigIgn`）を記録する。

**D：digest と互換**

| # | 何を | 期待 |
|---|---|---|
| D-1 | 同じ診断のバイトで、`verify_diagnostic`（パス）の行の `digest(list(rows))` と、C6 の `lease.diagnostic_rows()` の digest | 同じ（3.2 の 4） |
| D-2 | v1 の bundle、`launch_id` の無い本文、本文の `retained` の大きさを変えた bundle | 検証で落ちる（FAIL） |
| D-3 | DIAG-01 の観測の `evidence_digest` | W-C3 の前の木で計算した値と同じ（一度だけ記録して比べる） |
| D-4 | N2-1・N2-7（別の場所での replay、codec を通した再配置） | PASS のまま（W-C4 と共有） |

**J：P1 の journal**

| # | 何を | 期待 |
|---|---|---|
| J-1 | 保持した journal が起動器の head の像そのもので、その dump の digest が export の snapshot の digest と、最後の読み取りの `snapshot_digest` と同じ | bundle を作る。正式の受入まで通る |
| J-2 | 最後の読み取りの後に P1 が書いた（dump が違う） | bundle を作らない（`TrustError`） |
| J-3 | 同じ journal で、`reconstruct`（パス）と `reconstruct_verified`（C5）の `P1Record` | 全欄が同じ |
| J-4 | P1 の journal が無い run の正式の受入 | 閉じた側（D-2 で FAIL か UNCONFIRMED を決める） |

**B：診断の source の結び付け**

| # | 何を | 期待 |
|---|---|---|
| B-1 | DIAG-01・removal の source の `required`・`approved_empty`・`run_id`・`scope`・`record_id` を 1 つずつ変える | FAIL（承認した収集ではない） |
| B-2 | source の鍵を変える | FAIL |
| B-3 | source の `record_path` を別の場所にする（パスだけ） | 判定は変わらない（パスを見ない）。今の `contained_diagnostic` の FAIL は、構造の保証に置き換わる。**今の `test_d85_a_diag.py` の「moved out of the bundle」の期待は変わる**（D-10） |

**F：T17-F7**

| # | 何を | 期待 |
|---|---|---|
| F-1 | export を書いた者が、書いたバイトと違う digest を名乗る | 権威は自分で計算した値を保持する。食い違いは記録して拒む |
| F-2 | 保持の後に export を 1 バイト変え、VM の外の道具で照らす | FAIL（目録の digest の不一致） |
| F-3 | 記録の行を切る・並べ替える・封を外す | FAIL（`verify_record` の既存の試験を使う） |
| F-4 | bundle の本文の 1 欄を変える | FAIL（MAC の不一致） |
| F-5 | 改ざんの無い合成の run | 道具が PASS |
| F-6 | 道具が、記録の `export_digest` を計算し直さずに使う変異 | 殺される（M-C3-17） |

**C：C6 の結果の写し**

| # | 何を | 期待 |
|---|---|---|
| C-1 | 2.4 の各 code を合成で起こす | 表のとおりの判定 |
| C-2 | 後始末の失敗（lock の解放の失敗など） | FAIL。再試行しない |
| C-3 | 使用の中で KeyboardInterrupt | 処分の後に投げ直す。lock・主張・lease・記述子・一時のファイルを残さない |

**K：既存の回帰（残す性質と、直す手段）**

| ファイル | 試験の数 | 扱い |
|---|---|---|
| A・B `test_d81_a_shared.py` | 13 | 性質は残す。正式の経路の fixture を起動器に移す（D-1） |
| A・B `test_d83_a_shared.py` | 15 | 同上 |
| A・B `test_d85_a_use.py` | 14 | 複製と `/proc` の前提を捨て、N1 の形に書き直す |
| A・B `test_d85_a_diag.py` | 9 | B-3 の期待を直す。ほかは残す |
| A・B `test_d85_a_inventory.py` | 12 | 残す（N1-6・N1-9） |
| A・B `test_d87_a_lease.py` | 10 | 残す（lease は今のまま） |
| B `test_d81_b_real_replay.py`・`test_d83_b_real_replay.py`・`test_d85_b_real_replay.py`・`test_d85_b_diag_codec.py`・`test_d87_b_lease_real_replay.py` | 7・8・6・6・4 | 同上。`test_d85_b_real_replay.py` は N1 に書き直す |
| A・B `test_d72_a_formal.py`・`test_d70_a_independent.py`・`test_d76_a_shared.py`・`test_d89_a_disposal.py`・`test_d91_b_disposal_completion.py`・`test_d114_launcher.py`、B `test_d67_b_export.py`・`test_d74_b_lifecycle_formal.py`・`test_d76_b_corrections.py`・`test_d114_b_launcher_formal.py` | 7・20・27・8・6・30・17・10・19・6（上限。正式の受入を呼ぶ試験はその一部） | OwnerAnchor の正式の受入を呼ぶ試験は、D-1 の決定に従って起動器に移すか、期待を UNCONFIRMED に直す |

- 数は各ファイルの `def test_` の数【確認済み】。直す試験の数は、そのうちの一部になる【推測】。
- 各ファイルの「そのまま／直して／捨てる」の一覧は、①が実装の始めに作り、記録に残す（W-C5 の W14・W15 と同じやり方）。

### 5.4 変異の一覧（実装の前に固定する）【提案】

固定の後に足してよい。外すのは理由を記録した時だけ（W49 6.1.2 と同じ規則）。

| # | 変異 | 殺すべき試験 |
|---|---|---|
| M-C3-1 | `_accept_verified` が記録をパスで読む（`load_record(evidence.record_path)` を残す） | S-1、S-4、N1-1 |
| M-C3-2 | DIAG-01 の判定が `e.verify()`（パス）を呼ぶ | S-1、S-4 |
| M-C3-3 | `content_identity` をパスの読みで計算する | S-1、D-1 |
| M-C3-4 | P1 をパスで写して作り直す（`reconstruct`） | S-1、J-3 |
| M-C3-5 | source の結び付けを、パスの確認（`contained_diagnostic`）だけにする | B-1、B-2 |
| M-C3-6 | 起動器の anchor でも、C6 を通らず D85-B の複製に落ちる（あるいは C6 の段 12 を飛ばす） | S-2（C6 の trace に段 12 と 13 があること）、N1-3、N1-7 |
| M-C3-7 | 正式の判定に、replay の判定か replay の証拠をそのまま使う | N1-1 の変種（保持の後の差し替え） |
| M-C3-8 | C6 の拒否を、表と違う判定に写す（例：`E6_C6_POST_DIGEST` を UNCONFIRMED に） | C-1 |
| M-C3-9 | `CLEANUP_INCOMPLETE` を受入にする | C-2 |
| M-C3-10 | `Config` の問いか鍵を、証拠（`DiagnosticSource`）から取る | B-1、B-2 |
| M-C3-11 | source の identity の比べ方を今の `(record_id, scope)` と `run_id` だけに戻す | B-1 |
| M-C3-12 | 保持する journal を replay の像のままにし、比べ方をバイトから dump に緩める | J-1（像がバイトで同じこと） |
| M-C3-13 | 像の dump の digest と `snapshot_digest` を比べない | J-2 |
| M-C3-14 | 目録の大きさと digest を、bundle ではなく使用の時のディレクトリから取る | N1-6、N1-1 |
| M-C3-15 | 同じ bundle の二度目の正式の受入を許す（D-8 で一回とした場合） | N1-11 |
| M-C3-16 | `retain_export` が呼び手の digest を受ける | F-1 |
| M-C3-17 | VM の外の道具が、記録の `export_digest` を計算し直さずに使う | F-2、F-6 |
| M-C3-18 | VM の外の道具が bundle の MAC を照らさない | F-4 |
| M-C3-19 | v1 の domain、または `launch_id` の無い本文を受ける | D-2 |
| M-C3-20 | 計測の hook を保持のパスで絞る（P108 の絞り方） | S-3 |

- W-C2 の M-C2-6（消費の段でパスを開き直す）は、W-C3 の S-1・S-2 でも殺す。
- **数**：N1 は 12 件（段階 3 だけのもの 1、記録だけのもの 1 を含む）。新しい試験は 24 件（S 4、D 4、J 4、B 3、F 6、C 3）。既存の回帰で見直すファイルは 21（K の表）。変異は 20。

## 6. A と B のどちらに何を入れるか

### 6.1 置き場【提案】

| 部品 | ファイル | A | B | 備考 |
|---|---|---|---|---|
| 正式の経路の付け替え | `e6_trust.py`（`formal_acceptance`、`VerifiedRun` v2、D85-B の複製の削除） | ○ | ○ | 共有。A で先に作り、B に cherry-pick（D85 と同じ「target A first; shared」） |
| C6 の入口 | `e6_launcher.py`（`acceptance_pipeline`、`retain_export(dir)`、`verified` の行に本文の digest） | ○ | ○ | 共有 |
| C6 本体の小さな変更（必要なら） | `e6_c6.py`（C4 の結果を不変の形で持つ。D-1 の結果しだい） | ○ | ○ | 共有。W-C2 の守るもの（S-C6）は変えない |
| 判定の入口の分け | `e6_cases.py`（`_accept_verified`、source の結び付け） | ○ | ○ | 共有。**D121 の判定器の取り込みの後**（同じファイル） |
| DIAG-01 | `e6_independent.py` | ○ | ○ | 共有 |
| P1 の作り直し | `e6_p1_journal.py`（`reconstruct_verified`、像の dump） | ○ | ○ | 共有。C5 の読み手（D-4）しだいで `src/` の変更が要る |
| C5 の読み手（D-4 で案 A の場合） | `src/agent_core/adapters/sqlite_journal.py` | ○ | ○（A から） | W61 の条件（E-6 の commit の `src/` は A と同じ）により、A で先に入れる |
| 保持する journal の差し替え | `e6_trust.py` の `_bundle`（共有）。実の replay で試すのは B | ○ | ○ | A は代わりの replay で試す |
| export の digest の計算（T17-F7） | `e6_artifacts.py`（目録の計算の規則）、`e6_launcher.retain_export` | — | ○ | `e6_artifacts` は B だけ。A は `retain_export` の形だけを共有し、計算は B の規則を呼ぶ |
| VM の外の道具（T17-F7） | `tools/e6/offline_check.py` と `tests/unit/test_w_c3_offline.py` | — | ○ | B だけ（W61 の許された場所 `tools/e6`） |
| 実の replay の試験 | B の `test_d8x_b_*` の書き直し、(c)・(d) の fixture | — | ○ | B だけ |

### 6.2 B だけの部品への影響【確認済み（今の形）＋提案（影響）】

| B だけの部品 | 影響 |
|---|---|
| `e6_replay.py` | 原則として変えない。replay の判定は関門のまま（D-9）。journal の像は `_bundle` が差し替える。**ただし D121 で `preflight_ledger` を運ぶ変更が要る**（1.3） |
| `e6_export.py`・`e6_artifacts.py` | 目録の digest を、権威が記述子から計算する入口を足す（T17-F7）。export の形式は変えない |
| `e6_coordinator.py`・`e6_collect.py` | 変えない。証拠の形 (d)（removal の診断）の fixture に使う |
| `e6_lifecycle.py`・`e6_judged.py`・`e6_requirements.py` | 変えない。T17-F6 の追跡の追記は W-C4 |
| `tools/e6` | 道具を足す |

### 6.3 cherry-pick の順【提案】

1. 前提：①の D120（T11-F3・T11-F4）と D121（判定器の取り込み）が A と B の両方に入っている。`e6_cases.py`・`e6_evidence.py`・`e6_harness.py`・`e6_spec_fixture.py` が A と B で同じ内容に戻っている。B の replay が `preflight_ledger` を運ぶ（1.3）。
2. A で W-C3a を作る。順は次のとおり：
   1. 試験（赤）
   2. C5 の読み手（D-4 が案 A なら `src/`）
   3. `e6_p1_journal`
   4. `e6_c6`（必要なら）
   5. `e6_launcher`
   6. `e6_cases`・`e6_independent`
   7. `e6_trust`
   8. 既存の回帰の書き直し
3. B に W-C3a を同じ順で cherry-pick する。衝突は `docs/STATUS.md` だけの見込み【推測】。
4. B で W-C3b を作る：
   1. `e6_artifacts` の計算
   2. `retain_export` の B の試験
   3. `tools/e6/offline_check.py`
   4. 実の replay の試験の書き直し
   5. 証拠の形 (d) の fixture
5. B の上で S-1・S-2 を (a)〜(d) の全部で両方の UID で走らせ、変異の一覧を走らせる。
6. W61 の決定どおり、E-6 に合格した B の commit を A に merge する。その時、W-C3b（B だけ）も A に入る。

- W-C3 は W-C4（DR-2 の残り）と同じ `VerifiedEvidence` を使う。W-C4 の「診断の検証を C4（bytes）に移す」は、W-C3 の U2〜U5 でほぼ済む。W-C4 に残るのは identity の構成の照らし合わせ、T17-F6、N2【提案】。

## 7. 判断が要る点

### 7.1 設計担当が決めるもの【提案と推奨】

| # | 問い | 案 | 推奨 |
|---|---|---|---|
| D-1 | OwnerAnchor（合成）の正式の受入を、C6 の経路でどう扱うか（C6 の段 1 は `LauncherAnchor` だけを受ける） | A：使用の段に入らず UNCONFIRMED（`E6_NO_TRUSTED_LAUNCHER`）で終える。試験は起動器に移す。B：OwnerAnchor にだけ D85-B の複製を残す | **A**。合成の anchor は今も合格しない。経路が 2 つ残ると、変異 M-C3-6 の面が広がる |
| D-2 | 正式の受入で P1 の journal を必須にするか（C6 の `Layout` は journal を 1 つ以上、確認した head をちょうど 1 つ求める） | A：必須。無ければ FAIL。B：無ければ UNCONFIRMED | **A**（E-6 の対象は Agent Core そのもので、P1 は必ずある）。代わりの replay と DIAG-01 の fixture に journal を足す |
| D-3 | 保持する journal の像（3.3） | A：起動器の head の像を保持し、dump の digest で 3 者を照らす。B：C6 の段 8 の比べ方を dump に緩める | **A**。B は D118 の追記（C5 は head を計算した像そのものに走る）を弱める |
| D-4 | C5 の読み手の不足（`reservation`・`ledger_entries`・正準の dump） | A：`src` の C5 に読み手を足す（A で先に。審査が要る）。B：試験の側で、照合済みのバイトを読み込み専用で deserialize して読む（`src` は変えない） | **A**。B は C5 の防御（authorizer・`query_only`・defensive）の外に、2 つめの解析器を置くことになる。範囲は広がる（オーナーの確認 O-2） |
| D-5 | 診断の問い | A：spec から作る 1 つの問いだけ。source は identity が全部同じでなければ FAIL。B：source ごとに C4 をバイトに対して何度も呼ぶ | **A**。問いは権威の側からだけ来る（M-C3-10） |
| D-6 | C4 の不完全（C6 の段 8 で拒否）を FAIL と UNCONFIRMED のどちらに写すか | UNCONFIRMED（今の振る舞い、N2-2）／FAIL | **UNCONFIRMED** |
| D-7 | 2.4 の写しの表 | 表のとおり／直す | 表のとおり |
| D-8 | 同じ bundle の正式の受入を一回に限るか | A：一回（OD-87-9、「一つの VM で一つの正式の run」）。B：何度でも（今と同じ。N1-11 は C6 の中だけ） | **A**。同じ bundle を 2 回受け入れる既存の試験（少なくとも `test_d85_a_use.py` と `test_d85_b_real_replay.py` の各 1 件）の期待が変わる |
| D-9 | bundle を作る段の replay（パスで export を読み、写しに `accept_e6` をかける）を、W-C3 で C6 の段 5 に移すか（W49 2.3 段 5 の注、P108 の H-03） | A：移さない。replay の判定は関門だけに使い、正式の判定には使わない。S-2 の範囲の外とし、C6-E で見直す。B：W-C3 で移す | **A**。正式の判定は保持した照合済みのバイトから作り直す。replay を偽っても、PASS には届かない（FAIL か UNCONFIRMED） |
| D-10 | 保持のディレクトリの場所の確認（前 f）を残すか | A：lstat で identity を照らす確認として残す（開かない）。B：なくす（保持した記述子だけを信じる） | **A**（閉じた側の追加の検査）。B-3 と `test_d85_a_diag.py` の「moved out of the bundle」の期待の直しは、source のパスについてだけ |
| D-11 | `_accept_verified` の例外 | FAIL の判定にする（C6 の `E6_C6_USE`）／今のように投げる | **FAIL**。`BaseException` は処分の後に投げる |
| D-12 | W49 6.1 の W-C3 の受入の基準と 6.1.1 の型の文の直し（5.1、3.4） | 5.1 の形に直す／今のまま | 5.1 の形に直す |
| D-13 | D121 で、B の replay が `preflight_ledger` を運ぶ方法（1.3。W-C3 の前提） | A：export に含めて replay が読む。B：権威が VM の外の記録から渡す（W53 の「VM の外の運用者の記録。`facts` に入れない」の趣旨） | **B** に近い形を推奨。ただし判定器の設計（W53・W55）の範囲なので、①の D121 の提案を待つ |
| D-14 | T17-F7 の VM の外の道具に、replay のやり直しを含めるか（4.2 の 3） | 含める／記録・目録・MAC の照合だけ | **含める**（`evidence_digest` を VM の外で作り直せる）。道具の実行時間は B8 で測る |

### 7.2 オーナーに聞くもの

| # | 問い | 背景 |
|---|---|---|
| O-1 | VM の外の照合（B10）の道具を、どこで誰が走らせるか。オーナーの機械か、独立の担当の機械か | 4.2。OD-W49-13（独立の担当）と W50 の K-3・K-8（鍵の写し）にかかわる。W-C3 は道具と合成の試験までを作る |
| O-2 | D-4 が案 A の場合：受入済みの C5（`src/`）に、読み手を 3 つ足すことの承認 | 製品のコードの変更。A で先に入れ、審査を経る。E-6 の commit の `src/` は A と同じという W61 の条件は守れる |

## 8. 計測と確かめの記録

- script：`reviews/w62/scripts/`
  - `test_zz_w62_opens.py`（計測。手元の作業木の `tests/unit/` に写して走らせ、終わったら消した。A・B・判定器には入れていない）
  - `run_measure.sh`・`run_all.sh`・`summarize.py`・`image_check.py`
- 出力：`reviews/w62/out/`
  - `json/`（28 件）
  - `run_*.txt`（6 件。各 `SigIgn: 0000000001001000`、`rc=0`）
  - `summary.txt`、`image_check_B.txt`
  - `judge_support.diff`（JB を作るのに当てた差分）
- 確かめていないこと【推測のまま】：
  - 5.2 の「前：緑／赤」の見込み（今回は N1 を書いて走らせていない）。
  - `content_digest` の往復の互換（D-1）。
  - 実の起動器の像と replay の像の比較（同じ DB の `VACUUM INTO` で違うことだけを確かめた）。
  - U5 の計測（静的だけ）。
  - JB は判定器の `tests/support` の差分だけを当てた近似で、①の D121 の取り込みと同じとは限らない。
