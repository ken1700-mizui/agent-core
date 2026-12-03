# D83：D82 の訂正（保持した証拠の完全性と、有界な照合）

> 文書の状態：**DRAFT**（D83 の記録。独立の受入はしていない）
> 作成：2026-12-03　担当：Claude Code（実装・試験）。審査は次の独立の審査を待つ。

## 1. 起点と結果のコミット

| 対象 | ブランチ | 起点（凍結した基準） | D83 のコード・テストのコミット |
|---|---|---|---|
| A | `impl/phase-2-evaluation` | `2a03cff31b09f7d79c0dc9533f59ef5ecbb497a6` | `0ededc2c91264350f1aa96c4f6ded3764188f931`（D82-01・02 の共有の訂正）<br>`e20482ce1958d2f2ce8cd964e1999e962e6eb00e`（関連の経路 D83-R1、共有） |
| B | `dev/weekend-e6-development` | `5495b5d3bc434198ca743519ec89baa3ed13a19a` | `4ec3ab18b756d345b66f65428280c628e5f45c25`（`0ededc2` を `cherry-pick -x`）<br>`48d2330d03d09224b55994ef02f5dbc25cca9814`（`e20482c` を `cherry-pick -x`）<br>`f8e152d3b29c8dd8a4f1c928a2de1cfc927cf18b`（B のみ：実の replay での回帰） |

- 参照 `39d929f7906b9afecfac653718cd5003ff2886f4`、main `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c`、他の並行のブランチは変えていない。
- この文書と `docs/STATUS.md` は、各ブランチで上のコミットの後に、文書のコミットとして加える（SHA は報告に記す）。
- push・merge・CI・実環境の実行・インフラの操作・有料 API・holdout への接触はしていない。
- D82 の判定：A・B とも CONDITIONAL_PASS（A 25/25、B 74/74）。D80-01 は解消、D79-F は保たれた。HIGH 0、MEDIUM 2（共有、必須）、LOW 0。

## 2. 適用性の確認（訂正の前、有界の合成の fixture で）

D82 の 2 つの指摘は静的な審査によるものなので、訂正の前に、凍結した `e6_trust.py` に対して自分で確かめた（有効 UID 1000 と 0 の両方）。

- **D82-01（確認できた）**
  - 同じ道筋・空の中身・同じ所有者・`0o600` の、**別の**ロックのオブジェクト（名前を付け替えて置き換え）が受け入れられた（UNCONFIRMED）。
  - 解放した bundle の作業ディレクトリを、同じ名前・中身・権限で作り直すと、それも受け入れられた（UNCONFIRMED）。
  - 削除してすぐに作り直す置き換えでは、カーネルが解放されたばかりの inode 番号をそのまま再利用し、(device, inode) まで同じになった（`assert (65024, 689255) != (65024, 689255)` で失敗）。**device と inode の値だけでは同一性の証明にならない**ことの実例である。
- **D82-02（確認できた）**
  - 保持のときと、照合し直すときの両方で、保持のディレクトリの FIFO を開くところで処理が止まった。テストの上限（10 秒）で打ち切った。
  - 最初の試みでは、上限の例外を `TimeoutError` にしていた。`TimeoutError` は `OSError` の一種なので、旧コードの `except OSError` に捕まり、「cannot be opened safely: None」という拒否に化けた。止まっていたこと自体は所要時間（52 秒）で分かる。そこで上限の例外を、コードが捕まえられない `BaseException` の派生（`BoundExceeded`）に変えた。取り直した結果では、FIFO の 5 件すべてが `BoundExceeded` で終わった。

## 3. D82-01：根本原因と訂正、ロックの同一性と寿命のモデル

### 根本原因

D81 の確認は、ロックの**中身**（空のファイルの SHA-256）と所有者と権限は縛るが、ロックの**オブジェクト**は縛らない。同じ形の別のファイルを区別できなかった。解放した bundle についても、「作業ディレクトリがない」ことでしか拒めなかった。

### 訂正（`tests/support/e6_trust.py`）

- **保持のとき（`_bundle` → `_prepare_lock`）**
  - authority は、ロックのオブジェクトを読み取り専用（`O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC`）で開き、`flock` は**取らない**。
  - 通常のファイルで、有効 UID の所有で、空であることを確かめ、`0o600` にする。
  - 道筋が開いたオブジェクトを指していることも確かめる（`lstat` と `fstat` の (device, inode) が同じであること）。
  - その記述子を `_HeldLock(fd, dev, ino)` として、authority の台帳（`ExportLedger._locks`、作業ディレクトリ → 保持）に**保持期間のあいだ開いたまま**置く。
- **照合のとき（`formal_acceptance` → `_retained_problem(bundle, ledger)`）**
  - 内容の在庫と、所有・権限の確認（D81 のまま）の**後に**、台帳の保持と照らし合わせる。
  - 保持がなければ「the verification lock is not retained by the authority」で FAIL。
  - 保持している記述子の (device, inode) が記録と違えば「the held lock object is not the one retained」で FAIL（防御のための確認）。
  - 道筋の (device, inode) が保持しているオブジェクトと違えば「the verification lock is not the retained lock object」で FAIL。
- **同一性の根拠**
  - (device, inode) の値だけでは証明にならない（2章の実例）。
  - authority がオブジェクトを開いたまま保持している間は、その inode は解放されないので、同じ device の他のファイルが同じ inode 番号を持つことはない。
  - だから、道筋の (device, inode) が保持しているオブジェクトと同じなら、道筋はそのオブジェクトそのものを指している。

### 寿命と資源の所有

| 場面 | 保持 |
|---|---|
| bundle を作る | `_prepare_lock` が成功したら、ただちに台帳に入る。拒否のときは記述子を閉じる（`except BaseException: os.close(fd); raise`） |
| bundle を作る途中の失敗（replay の失敗、FIFO、束縛の失敗など） | `verify_run` の `except BaseException` → `_discard` → `ExportLedger._end` で閉じ、作業ディレクトリを消す。`_end` が失敗しても、`finally` で作業ディレクトリは消す |
| `release(bundle)` | `_discard` で閉じ、作業ディレクトリを消す |
| `close()` | 保持しているすべての bundle について `_discard` |
| 台帳が回収されたとき | `weakref.finalize` が残りの記述子をすべて閉じる（最初の失敗を、他の失敗を note として付けて送出する） |
| 同じディレクトリを二重に保持しようとしたとき | 新しい記述子を閉じて `TrustError` |

### 相互排他

- スーパーバイザの相互排他（ロックのオブジェクトへの `flock(LOCK_EX | LOCK_NB)`）は変えていない。authority の記述子は `flock` を持たない。
- 試験では、保持している間もスーパーバイザのロックは自由に取れ、別の持ち主が持つ間は受入が `SupervisorRecordBusyError` で FAIL になり、離せば UNCONFIRMED になった。
- `flock` は、記述子を開いたファイルの記述（open file description）に結び付く。同じファイルの別の記述子を閉じても、他者の `flock` は外れない。
- 置き換えたロックのオブジェクトは、照合のときに拒む。ただし、照合から `_accept` がロックを開くまでの間の置き換えは、DR-1 の範囲で、解消していない（5章）。

### 保持から照合までの同一性と、DR-1（照合から利用まで）の区別

- D83 が確立するのは、**bundle を作ってから照合するまで**、道筋が authority の保持するロックのオブジェクトを指しているという同一性である。
- **照合した後に、`_accept`（`SupervisorRecord.inspect`）が道筋でロックを開いて `flock` を取る**までの間に、道筋が別のオブジェクトに変わらないことは確立しない。これは **DR-1（照合と利用の一貫性）**で、**未解決**である。
- 内容のハッシュは、ファイルの同一性を確立しない。D83 の同一性の確認は、内容のハッシュではなく、保持している記述子による。
- ロック以外の証拠のファイルは、これまでどおり内容で縛る（同一性は縛らない）。使われるのは中身なので、内容の完全性で足りる。ただし DR-1 の隙は同じく残る。

## 4. D82-02：根本原因と訂正、有界性の保証

### 根本原因

`sha256_file` は、保持した各エントリを `O_RDONLY | O_NOFOLLOW` で開いた（`O_NONBLOCK` なし）。書き手のいない FIFO を開くと、無期限に止まる。読み取りにも上限がなかった。

### 訂正（`tests/support/e6_trust.py`）

- `sha256_file`：
  1. 開く前に `lstat` で調べ、通常のファイル（または、後の `O_NOFOLLOW` で従来どおり拒む記号リンク）以外は「not a regular file」で拒む。
  2. `O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC` で開く。調べた後に FIFO に替えられても、開くところで止まらず、開いた記述子の `fstat` で拒む。
  3. 開いた記述子が調べたオブジェクトであること（(device, inode) が同じ）を確かめる。
  4. `MAX_RETAINED_FILE`（256 MiB、replay の写しの上限と同じ）を超えれば拒む。読み取りも同じ上限で打ち切る。
  5. 読み取りの間にファイルが変わっていない（読んだ大きさ、大きさと mtime が読む前と後で同じ）ことを確かめる。
  6. 記述子はすべての経路で閉じる（`finally`）。
- `_contents`：エントリ（ファイルとディレクトリ）が `MAX_RETAINED_ENTRIES`（4096）を超えれば拒む。記号リンクの拒否はそのまま。
- 内容の完全性の確認（在庫との一致）は変えていない。

### 保証すること（D83-F で範囲を正確にした）

- **試験で確かめたこと**：保持と照合し直しの両方で、FIFO は**開くところで止まらずに**拒まれた（試験では 1.5 秒で 19 件を通過。訂正の前は FIFO の 5 件が 10 秒の上限で打ち切られた）。
- **設計の性質（網羅的に試験で確かめた保証ではない）**：通常のファイル以外のエントリは、開く前の `lstat` の確認と、`O_NONBLOCK` で開いた記述子の `fstat` の確認で拒む設計である。試験で確かめたのは FIFO だけで、ソケットとデバイスのファイルでの挙動は未検証である。
- 一つのファイルの読み取りは 256 MiB まで、在庫のエントリは 4096 までで止まる。
- これらの個々の上限は、照合全体が実用的な時間内に終わること（端から端までの照合の期限）を**確立しない**。個々の上限のもとでの内容の読み取りの量は、理論上、1 回の照合でおよそ 1 TiB（256 MiB × 4096）に達しうる。端から端までの照合の期限は、実装も試験もしていない（9章）。
- 拒否のときに、記述子と保持は残らない（6章）。

## 5. 関連の経路の点検

保持・ハッシュ・在庫・ロック・解放の、すぐ隣の経路を同じ種類の欠陥について点検した。

| 番号 | 経路 | 見つけたこと | 扱い |
|---|---|---|---|
| D83-R1 | `read_verified`（承認された RunSpec の入力の読み取り） | `O_NONBLOCK` なしで開き、上限なしで最後まで読んでいた。入力の場所に FIFO があると、`verify_run` が何かを保持する前に無期限に止まる（有界の試験で確認。両 UID で `BoundExceeded`） | **訂正した**（別のコミット `e20482c`／`48d2330`）。`O_NONBLOCK` で開き（特殊なファイルは開いた記述子の確認で拒む。この確認は前からあった）、`MAX_GRANTED_INPUT`（16 MiB）まで読む |
| — | 解放した bundle の作り直し | 解放した後に同じ内容で作り直したディレクトリが受け入れられた | D82-01 の訂正で解消（保持がなければ拒む） |
| — | `_prepare_lock` | ロックの場所の FIFO は、前から `O_NONBLOCK` で止まらずに拒んでいた | 回帰テストを加えた（変更なし） |
| — | `_protection_problem` | エントリの数の上限がない走査 | 常に `_contents`（上限あり）の後に呼ばれるので、上限を超えるときは先に拒まれる。変更なし |
| — | `_discard` | 作業ディレクトリが記号リンクに替えられていると、`shutil.rmtree` が `OSError` を送出する（`release`/`close` が失敗する） | 保持はその前に閉じ、`_live` からも外すので、その bundle が後で受け入れられることはない（保持がない）。失敗は送出され、飲み込まれない。変更なし（観察として記録） |
| — | B の `e6_artifacts.read_source`（export の読み取り） | 前から `O_NONBLOCK`・上限・変化の検出がある | 変更なし |

本番のスーパーバイザ、記録の形式、依存関係、CI には触れていない。

## 6. 資源の後片付けの確認

- 記述子の数（`/proc/self/fd` の項目の数）を、各場面の前後で数えた。
  - bundle を 2 つ保持すると +2、1 つ解放すると +1、`close()` で元の数に戻る。
  - 保持のときの FIFO による拒否、ロックを保持した後の失敗（証拠の束縛の失敗）、実の replay の途中の失敗では、元の数のまま。台帳の保持は空、作業ディレクトリも残らない。
- `-W error::ResourceWarning` のもとで、警告による失敗はなかった。
- 台帳の回収のときの `weakref.finalize` の経路は、直接には試験していない（未検証の項目）。

## 7. 変更したファイル（正確な一覧）

| ファイル | 内容 | A | B |
|---|---|---|---|
| `tests/support/e6_trust.py` | 共有の訂正（D82-01・02、D83-R1） | `0ededc2`、`e20482c` | `4ec3ab1`、`48d2330` |
| `tests/unit/test_d83_a_shared.py`（新規、19 件） | 共有の回帰テスト | `0ededc2` | `4ec3ab1` |
| `tests/unit/test_d81_a_shared.py` | docstring だけ（D83 を指す。AST は同じ） | `0ededc2` | `4ec3ab1` |
| `tests/unit/test_d83_a_related.py`（新規、4 件） | 関連の経路の回帰テスト | `e20482c` | `48d2330` |
| `tests/unit/test_d83_b_real_replay.py`（新規、10 件） | 実の replay での回帰テスト | — | `f8e152d` |
| `docs/reviews/D83_D82_CORRECTIONS.md`、`docs/STATUS.md` | 文書 | 文書のコミット | 文書のコミット |

`src/`、`pyproject.toml`、`uv.lock`、`.github` の差分はない。

## 8. 実行したコマンドと結果

- すべて、明示に選んだファイルだけで実行した。起動の前に、選んだファイルが空でなく存在することを確かめ、一覧を出力した。
- marker は `-m "not privileged and not sandbox and not simulation and not e5 and not e6"`、`-W error::ResourceWarning`。
- 有効 UID 1000 の実行は、`setpriv --reuid=1000 --regid=1000 --clear-groups` で、各ワークツリーの固定した Python 3.12 の venv を使った。UID 0 の実行は `uv run --offline`。
- 一時のプラグイン（コミットしていない）が、セッションの開始時と**各テストの実行の中で** `os.geteuid()` を出力した。
- 止まりうる場合は、すべてテストの中の上限（`bounded`、SIGALRM、10 秒）のもとで実行した。

| 実行 | ファイル | 有効 UID（実測、テストごと） | 結果 |
|---|---|---|---|
| A 訂正の前（凍結した `e6_trust.py` に一時的に戻して実行し、その後戻した） | `test_d83_a_shared.py` | 1000（19/19） | 14 failed, 5 passed（51.6 秒。FIFO の 5 件は `BoundExceeded`） |
| 同上 | 同上 | 0（19/19） | 14 failed, 5 passed（51.7 秒） |
| A 訂正の後 | 同上 | 1000（19/19） | 19 passed（1.5 秒） |
| 同上 | 同上 | 0（19/19） | 19 passed（2.0 秒） |
| A R1 の訂正の前 | `test_d83_a_related.py` | 1000（4/4） | 3 failed, 1 passed（FIFO の入力 2 件は `BoundExceeded`。通った 1 件はロックの場所の FIFO で、前から拒んでいた） |
| 同上 | 同上 | 0（4/4） | 3 failed, 1 passed |
| A 影響範囲 | `test_d70_a_independent.py`、`test_d72_a_formal.py`、`test_d76_a_shared.py`、`test_d81_a_shared.py`、`test_d83_a_shared.py`、`test_d83_a_related.py` | 1000（116/116） | 116 passed |
| 同上 | 同上 | 0（116/116） | 116 passed |
| B 訂正の前（`5495b5d` の `e6_trust.py` に一時的に戻して実行し、その後戻した） | `test_d83_b_real_replay.py` | 1000（10/10） | 8 failed, 2 passed（FIFO の 3 件は `BoundExceeded`、同じ形のロックと作り直しは UNCONFIRMED で受け入れられた） |
| B 影響範囲 | `test_d70_a_independent.py`、`test_d70_b_export.py`、`test_d70_b_scenarios.py`、`test_d72_a_formal.py`、`test_d72_b_lifecycle.py`、`test_d74_b_lifecycle_formal.py`、`test_d76_a_shared.py`、`test_d76_b_corrections.py`、`test_d81_a_shared.py`、`test_d81_b_real_replay.py`、`test_d83_a_shared.py`、`test_d83_a_related.py`、`test_d83_b_real_replay.py` | 1000（219/219） | 219 passed |
| 同上 | 同上 | 0（219/219） | 219 passed |

**D80 で失敗した 2 つのテスト（B）**

選択は 2 ファイルと `-k "test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic or test_d73_05_the_bundle_comes_from_the_real_replay"`（2 selected、34 deselected）。

| テスト | UID 1000 | UID 0 |
|---|---|---|
| `test_d76_b_corrections.py::test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic` | PASSED（EUID 1000） | PASSED（EUID 0） |
| `test_d74_b_lifecycle_formal.py::test_d73_05_the_bundle_comes_from_the_real_replay` | PASSED（EUID 1000） | PASSED（EUID 0） |

有効な合成の証拠は、どちらの UID でも UNCONFIRMED（理由 `synthetic provenance never qualifies`）に達した。

**静的な確認（A・B とも）**：`ruff check`・`ruff format --check`（変えたファイル）通過、`mypy`（変えたファイル）問題なし、`lint-imports` 10 kept・0 broken、`secret_scan.py` index・commit で 0、`uv lock --check --offline` Resolved 23 packages。

**共有の対応**：`git patch-id --stable` は、`0ededc2` と `4ec3ab1` が同じ（`cc6e639a…`）、`e20482c` と `48d2330` が同じ（`9c514928…`）。

## 9. 残る制約（解消していない、追跡を続ける）

- **DR-1**（照合と利用の一貫性）：**未解決**。照合の後に `_accept` が道筋でロックと記録を開くまでの間の置き換えは、確立していない。D83 は保持から照合までの同一性だけを扱った。
- **DR-2**（DIAG-01 の再配置の一貫性）：**未解決**。
- **HT-SQL-1**（古いテストの SQLite の後片付け）：**未解決**。E-6 とは別に追跡する。
- **実の launcher と本番の資格**：未実装・未検証。anchor は合成で、`E6_NO_TRUSTED_LAUNCHER` のまま。
- **同一性の前提**：
  - 記述子を開いている間は inode が解放されず、番号が再利用されないという、ローカルのファイルシステムでの POSIX の性質に依る。
  - inode 番号が安定しないファイルシステム（一部のネットワーク・FUSE など）では確かめていない。
  - authority の過程が終われば保持も終わる（bundle も過程の中だけのもの）。
- **特殊なファイル**：FIFO の拒否は試験で確かめた。ソケットとデバイスのファイルでの挙動は**未検証**である（ソケットは `lstat` の確認で開く前に拒む設計で、デバイスのファイルは作るのに特権が要る）。特殊なファイルの拒否は設計の性質であって、網羅的に試験で確かめた保証ではない。
- **端から端までの照合の期限**：**未解決**。1 ファイルの大きさとエントリの数の上限は、それだけでは、照合全体が実用的な時間内に終わることを確立しない。個々の上限のもとで、内容の読み取りの量は理論上 1 回の照合でおよそ 1 TiB（256 MiB × 4096）に達しうる。端から端までの照合の期限は、実装も試験もしていない。
- **変化の検出**：読み取りの間の変化は、大きさと mtime で検出する。同じ大きさ・同じ mtime の書き換えは、読み取りの間の確認では区別しない。ただし在庫の内容との比較で拒まれる。
- **新しい上限**：`MAX_RETAINED_FILE`（256 MiB）、`MAX_RETAINED_ENTRIES`（4096）、`MAX_GRANTED_INPUT`（16 MiB）は、合成の試験の基盤の安全のための上限である。承認された本番の閾値でも、受入の基準でもない。
- **未検証の項目**：
  - 台帳が回収されたときの `weakref.finalize` の経路は、直接には試験していない。
  - 非特権の実行は UID 1000 だけで確かめた。
- E-6 の正式の受入は宣言しない。

## 10. 状態

- D83 は独立に受け入れられていない。
- E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。

## 11. D83-F：文書の正確さの訂正（文書のみ）

D83 の push の前の確認で、端から端までの照合の期限についての記述がないことが分かり、push を止めた。所有者の許可のもとで、この文書だけを次のように訂正した。コード・テスト・`docs/STATUS.md` は変えていない。

- 4章「保証すること」：試験で確かめたこと（FIFO）と、設計の性質（通常のファイル以外の拒否。網羅的に試験で確かめた保証ではない）を分けた。ソケットとデバイスのファイルの挙動は未検証と明記した。
- 4章・9章：1 ファイルの大きさとエントリの数の上限は、端から端までの照合の期限を確立しないこと、内容の読み取りの量が理論上 1 回の照合でおよそ 1 TiB に達しうること、端から端までの照合の期限は実装も試験もしていないことを明記した。
- 9章：HT-SQL-1 を「未解決（E-6 とは別に追跡）」と明記した。新しい上限は、合成の試験の基盤の上限であって、承認された本番の閾値でも受入の基準でもないと明記した。
- DR-1・DR-2 は未解決のまま。他の開示した制約（`weakref.finalize` の経路は直接には試験していない、非特権の実行は UID 1000 だけ、など）はそのまま。端から端までの照合の問題を解決したとは主張しない。
