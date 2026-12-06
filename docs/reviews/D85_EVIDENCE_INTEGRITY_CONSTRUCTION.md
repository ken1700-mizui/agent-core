# D85：残る証拠の完全性の構築（D85-A・D85-B（DR-1）・D85-C（DR-2））

> 文書の状態：**DRAFT**（D85 の記録。独立の受入はしていない）
> 作成：2026-12-03　担当：Claude Code（設計・実装・試験）。審査は次の独立の審査を待つ。
> DR-1・DR-2 は**正式には未解決のまま**とする（9章）。HT-SQL-1 は別に追跡する。実の launcher と本番の資格の確認は終わっていない。

## 1. 起点と結果のコミット

| 対象 | ブランチ | 起点（凍結した基準） | D85 のコード・テストのコミット（ローカル。push していない） |
|---|---|---|---|
| A | `impl/phase-2-evaluation` | `211bb5e372daa688a97ccfe612cad853a81a5b9d` | `6372cc391bd72f763449e68233c304856f300cbc`（D85-A）<br>`4fc9e4940af9644295179a9fddcfb80d3974826f`（D85-B）<br>`e7008b79e156ec4807198e57750c14e48fd0ce77`（D85-C）<br>`af400ed5a11096db4d5cbc64a77be1d7471ef748`（D85-A の追加の回帰：ソケット） |
| B | `dev/weekend-e6-development` | `79d976e3761cdf04567a9cc3dc1aae671e007b7e` | `023062b6acccc61d1ece5fbaac27f23a29f1bbc9`（`6372cc3` を `cherry-pick -x`）<br>`bcab5a4b8cbf42d1155a14706398f62fc10c169e`（`4fc9e49` を `cherry-pick -x`）<br>`c30b1929aca89bba7d836b41b37909b652ad0784`（`e7008b7` を `cherry-pick -x`）<br>`a9bdc827303a3bfe635759d494229b2abef33a21`（D85-B の B の回帰）<br>`abd0dd954e5f0af919a64f073e0fb784a8449535`（D85-C の B の回帰）<br>`e633ca26e2b90f62eaf7446c9b8de1c29dd67c95`（`af400ed` を `cherry-pick -x`） |

- 共有の 4 つのコミットは、A と B で `git patch-id --stable` が一致した（`705839483c96…`、`228cc5b88968…`、`f6872f88d938…`、`b922b7b6e66d…`）。
- この文書と `docs/STATUS.md` は、各ブランチで上のコミットの後に、文書のコミットとして加える（SHA は報告に記す）。
- 参照 `39d929f7906b9afecfac653718cd5003ff2886f4`、main `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c`、並行のプロトタイプのブランチ（W24・W25・並行の W26 を含む）は変えていない。
- push・merge・CI・インフラの配備・実環境の実行・有料 API・holdout への接触はしていない。
- D84 の判定：A CONDITIONAL_PASS 48/48、B CONDITIONAL_PASS 70/70。HIGH 0、MEDIUM 0、LOW 1（共有、必須）。D82-01・D82-02・D83-R1 は解消、D80-01 も解消のまま。D84 が確かめた finalizer による自動の後始末（`test_d85_b_a_collected_ledger_closes_its_directory_objects`）と、ソケットの項目の有界な拒否（`test_d85_a_a_socket_in_a_nested_directory_is_still_refused`。試験は外部への通信を止めているので、ソケットの inode は `mknod` で作った）は、D85 の走査でも保たれることを回帰の試験で確かめた。

## 2. 変更しなかったもの

- 製品のコード（`src/`、`agent_core_supervisor` を含む）、supervisor の振る舞い、記録の形式、暗号のプロトコル、オーナーの決定（`OWNER_DECISIONS.md`）、grader・タスクの集合・holdout は変えていない。
- 変えたのは、合成の支援（`tests/support/e6_trust.py`、B の `tests/support/e6_replay.py` の docstring）と試験だけである。

---

## 3. D85-A：保持した一覧がディレクトリの項目を落としていた（D84 の LOW）

### 3.1 確かめた要件

- 保持の後に加えた**空の**ディレクトリ、または保持していた空のディレクトリの削除が、一覧（`_contents`）に現れず、受け入れられた。`_contents` が通常のファイルしか数えていなかったためである（訂正の前に自分で再現した。3.4）。
- 要件：予期しない空のディレクトリを検出する。正当な入れ子の構造は保つ。項目の欠落・変更を検出し、項目の種類を区別する。シンボリックリンクと対応しないファイルの拒否、有界な走査、後始末は保つ。

### 3.2 設計と実装

- 保持の根の下の**すべての項目**を、種類とともに一覧に入れる。通常のファイルは内容の SHA-256、ディレクトリは目印 `DIRECTORY`（`"directory"`。64 桁の16進とは衝突しない）。
- 項目の追加・削除・種類の変更（ディレクトリ⇄ファイル）は、どれも「一覧の変更」（`its content is not the verified content`）になる。
- 列挙できないディレクトリは飛ばさない（`os.walk` は既定で誤りを無視する）。D85-A では `onerror` で `the retained evidence cannot be listed: …` とした。D85-B で走査を記述子による 1 回の走査（`_walk`）に置き換えたので、今は `cannot be opened safely: Permission denied` として拒否する。
- 項目の上限（`MAX_RETAINED_ENTRIES`）は、ファイルとディレクトリの両方を数える。

### 3.3 完成した機能

- 入れ子の構造（`nested/deeper/item.txt`、`nested/empty`）を保持し、2 回とも受け入れる（UNCONFIRMED、合成の出所）。
- 根・入れ子・空のディレクトリの中に加えた空のディレクトリ、保持したディレクトリの削除、種類の変更（2 通り）を FAIL にする。
- ディレクトリのシンボリックリンク、入れ子の中の FIFO・ソケットは、引き続きブロックせずに拒否する。
- ソケットの試験の範囲（正確に）：`os.mknod(<保持の証拠>/nested/empty/sock, stat.S_IFSOCK | 0o600)` で、合成の、使われないソケットの inode を 1 つ作るだけである。ソケットのオブジェクトは作らず、bind・connect・通信はしない。デバイスのノード（`S_IFCHR`・`S_IFBLK`）は作らない。試験の環境の制限（`tests/conftest.py` が socket の API を止める）は迂回していない（`mknod` はファイルシステムの操作）。確かめたのは、bundle を作った**後**の照合し直し（A の stand-in の replay の fixture。B では同じ共有の試験を cherry-pick して実行）で、入れ子のディレクトリの中のソケットの項目が `not a regular file` として、D83 のハードアラーム（10 秒）の中で拒否されることだけである。保持のときのソケット、待ち受けている実のソケット、実の replay の証拠の中のソケットは試験していない。
- 保持のときに replay が作った空のディレクトリも一覧に入り、bundle とともに後始末される（記述子・ディレクトリが残らない）。

### 3.4 回帰の結果（訂正の前と後）

| 試験 | 訂正の前（`211bb5e` の `e6_trust.py`） | 訂正の後 |
|---|---|---|
| `test_d85_a_inventory.py`（UID 1000） | 7 failed / 6 passed | 14 passed（ソケットの回帰を加えた後は 15 passed） |
| 同（UID 0） | 7 failed / 6 passed | 14 passed（同 15 passed） |

- ソケットの回帰は、D85 の走査を入れた後に加えた試験で、加えたときから passed（D84 の結果を保つための試験。訂正の前の失敗は示していない）。
- 訂正の前、列挙できないディレクトリは、明示の誤りではなく内容の不一致として FAIL になっていた（UID 1000）。UID 0 はディレクトリの権限を越えて列挙できるので、一覧は損なわれておらず UNCONFIRMED になる（試験は UID ごとに期待を分けている）。

### 3.5 残る制限

- 一覧はパス名・種類・内容だけを結ぶ。所有者・権限は D85-B の同じ走査で別に検査する（保持のディレクトリは 0700 の要件を一覧には入れない）。
- 上限（項目数・深さ・ファイルの大きさ）は合成の値であり、本番の閾値ではない（8 章）。

### 3.6 オーナーの判断・ブロッカー

- なし。

### 3.7 変更したファイル

- `tests/support/e6_trust.py`、`tests/unit/test_d85_a_inventory.py`（新規）。

### 3.8 コミット

- A `6372cc391bd72f763449e68233c304856f300cbc`、B `023062b6acccc61d1ece5fbaac27f23a29f1bbc9`（`cherry-pick -x`）。
- 追加の回帰（ソケット）：A `af400ed5a11096db4d5cbc64a77be1d7471ef748`、B `e633ca26e2b90f62eaf7446c9b8de1c29dd67c95`（`cherry-pick -x`）。

---

## 4. D85-B：DR-1、照合から使用までの一貫性

### 4.1 確かめた要件

- 訂正の前の `formal_acceptance` は、保持した証拠を**パスで**照合し、その後で `_accept` が bundle の証拠を使った。`_accept` は同じパスを**開き直す**。照合と使用の間にそのパスで変わったもの（記録の 1 バイト、ディレクトリ全体）が、そのまま使われた。照合と使用の間に、supervisor の記録のロックを持つものもなかった（訂正の前に自分で再現した。4.4）。
- 指示の要件：所有、照合したオブジェクトの同一性、パスの開き直し、照合と使用の間の内容の変化、ロックの同一性と相互排除、承認した入力との対応、途中の失敗と後始末。パスの繰り返しの検査や内容のハッシュだけを、連続した同一性の証明にしない。

### 4.2 設計と実装（照合から使用までの境界）

1. **保持から照合まで（D83 から拡張）**：bundle を作るときに、保持のディレクトリの**オブジェクト**（記述子）とロックのオブジェクトを保持者（`ExportLedger`）が持つ。照合のたびに、パスが指すものが持っているオブジェクト（device・inode）であることを確かめる（`_held_problem`）。開き直しで作り直されたディレクトリは「`the evidence directory is not the retained directory object`」として拒否する。
2. **ロック**：持っているロックの記述子に `flock(LOCK_EX | LOCK_NB)` をかける。supervisor の `acquire_lock` と同じロックなので、取れなければ `SupervisorRecordBusyError` として FAIL にする。照合から使用の終わりまで持ち続ける（相互排除）。
3. **一回の走査**：持っているディレクトリの記述子から、記述子だけを使って（`openat` 相当、シンボリックリンクを辿らず、`O_NONBLOCK`）各項目を 1 度だけ読む。その**同じバイト列**をハッシュし、同時に、受入が所有する新しい私的な複製（`tempfile.mkdtemp(prefix="e6-accept-")`、0700、記述子で保持）へ書く。一覧・保護（所有者・権限）・ロックの同一性は、この同じ走査で確かめる。
4. **使用**：`_accept` には、記録・P1 のスナップショット・その実行の自分の DiagnosticSource を、私的な複製へ移した証拠（`/proc/self/fd/<複製の記述子>/…`）だけを渡す。保持したパスは使わない。
5. **使用の後**：複製をその記述子からもう一度走査する。使用の間に変わっていれば「`the verified copy changed while it was used`」として FAIL にする。複製を記述子で空にして消し、ロックを外す。途中で例外が起きても後始末をし（後始末の失敗は例外の注記として残す）、例外は握りつぶさずに伝える。

- 承認した入力との対応：承認した入力（`runspec.json`）と grant・spec の digest の照合は、bundle を作るときの既存の検査のままである（D83-R1、`MAX_GRANTED_INPUT`）。受入の時点では、bundle の MAC（grant・spec digest・export digest・replay の判定を結ぶ）と、複製した証拠の観測の spec digest・run の照合で対応を確かめる。
- 主張しないこと：同じ実効ユーザーによる無制限の干渉（`_accept` が複製を読む間に書き換え、最後の検査の前に戻す）、本番の攻撃者、`/proc` のない環境や Linux のローカルのファイルシステム以外での保護。干渉は、`_accept` を包んで照合と使用の間に決まった形で入れた。

### 4.3 完成した機能

- 受入は、照合したバイトの私的な複製だけを読む（複製のハッシュは保持の一覧と一致、0700 のディレクトリ、ロック以外は 0400、使用の後に空）。
- 照合の後の保持のファイルの変更・ディレクトリの置き換えは使用に届かない（次の照合では検出する）。
- 使用の間の複製の変更（書き換え・追加）は FAIL。
- ロックは照合から使用まで持ち、競合は FAIL で何も残さない。
- 走査の途中の拒否（FIFO）、複製を作れないとき、使用の中の例外、解放した証拠、保持の後の失敗、回収された保持者：どれも複製・記述子・ロックを残さない。
- B では、実の replay が保持した証拠（記録・ロック・P1 のジャーナルのスナップショット）で同じ境界を確かめた（`test_d85_b_real_replay.py`）。

### 4.4 回帰の結果（訂正の前と後）

| 試験 | 訂正の前 | 訂正の後 |
|---|---|---|
| A `test_d85_a_use.py`（UID 1000・0） | 8 failed / 5 passed（両 UID） | 15 passed（両 UID） |
| B `test_d85_b_real_replay.py`（UID 1000・0） | 7 failed / 1 passed（両 UID。注：この実行は、DR-1 と DR-2 の試験を 1 つのファイルに入れていた分割の前の版（15 試験）を、`79d976e` に試験だけを置いた一時の worktree で実行したもので、結果は 7 failed / 8 passed。失敗の 7 件はすべて DR-1 の試験で、DR-1 の 8 試験（euid の試験を含む）の内訳が 7 failed / 1 passed） | 8 passed（両 UID） |
| B `test_d83_b_real_replay.py::test_d83_b_release_close_and_failure_end_every_hold` | 共有の cherry-pick の後に 1 failed（`246 == 242 + 2`） | 期待を「bundle ごとにロックとディレクトリの 2 つの記述子」（`+4`）に直し、保持者のディレクトリの保持も空になることを加えて passed |

- 共有の変更の結果として、D81・D83 の試験の期待を 2 つ直した（A `test_d83_a_shared.py`：記述子の数を `+4`／`+2` にし、数える前に `gc.collect()` で finalizer の時機を揃える。D81 の所有者の試験（`geteuid` を差し替える）が、新しく加えた私的な複製の所有者の検査に当たったので、複製の検査は権限（0700）だけにした。保持した証拠の所有者の検査は変えていない）。基準は下げていない（検査する性質は同じで、記述子の数が設計どおり増えた）。

### 4.5 残る制限

- 同じ実効ユーザーは、使用の間に複製を書き換え、最後の走査の前に戻せる。これは主張しない。
- 境界は合成の支援の中にある。本番の supervisor（`agent_core_supervisor.record`・`diagnostic`）はパスで記録を開くので、本番の境界には製品のコードの変更が要る（9.1）。
- 複製は証拠の大きさだけディスクを使い、各バイトを 3 回（保持の読み・複製の書き・使用の後の読み）扱う。本番の予算は未解決（8 章）。
- `/proc/self/fd` に依存する。

### 4.6 オーナーの判断・ブロッカー

- 本番の境界（9.1）：製品のコードの変更が要るので、変えていない。設計と合成の試験の仕様だけを記した。
- 脅威のモデル（同じ UID の干渉を範囲外にすること）と `/proc` への依存は、オーナーの判断を待つ。

### 4.7 変更したファイル

- 共有：`tests/support/e6_trust.py`、`tests/unit/test_d85_a_use.py`（新規）、`tests/unit/test_d83_a_shared.py`、`tests/unit/test_d85_a_inventory.py`。
- B だけ：`tests/unit/test_d85_b_real_replay.py`（新規）、`tests/unit/test_d83_b_real_replay.py`。

### 4.8 コミット

- A `4fc9e4940af9644295179a9fddcfb80d3974826f`、B `bcab5a4b8cbf42d1155a14706398f62fc10c169e`（`cherry-pick -x`）、B `a9bdc827303a3bfe635759d494229b2abef33a21`（B の回帰）。

---

## 5. D85-C：DR-2、DIAG-01 の証拠の再配置

### 5.1 確かめた要件

- DR-2 の元の反例（DIAG-01 の証拠の digest が元のパスを含み、別の場所の replay が一致しない）は、D71-07（W13）で既に直っていた：証拠の同一性（`evidence_identity`）はパスを含まず（記録・収集・run・承認した一覧）、完了した収集の**認証された内容**（`content_identity`）を結ぶ。場所は受入（`contained_diagnostic`：その run 自身の記録を、その run の鍵で）が確かめる。
- 新しく見つけた欠け（訂正の前に自分で再現した。5.4）：保持した記録を読まない diagnostic source が、bundle の中に**受け入れられ**、拒否は後の受入まで遅れていた。照合で bundle から外へ動かした source も、受入まで届いていた。
- `e6_replay.py` の docstring の「Known local gap」は古かった。

### 5.2 設計と実装

- **所有（共有）**：`_inside` が、記録と P1 のスナップショットに加えて、すべての diagnostic source（`executions[].diagnostic`、`independents[].evidence`）が、保持した記録そのもの（絶対パスが同じ）を読むことを要求する。違えば「`a diagnostic source does not read the retained record (unauthorized location)`」。bundle を作るとき（保持のディレクトリを捨て、何も残さない）と、照合のたび（`_retained_problem`）に検査する。
- **許した再配置**：replay による保持への移動と、D85-B による私的な複製への移動（`_relocated`：保持した記録を読む source だけを記録とともに動かす）。どちらも同一性と内容を保つ。
- **許さない変更**：内容の変更、同一性（scope・run_id・record_id）の差し替え、同じ同一性の別の収集、別の鍵、保持した記録の外の場所。どれも PASS にならない。診断の検証（`verify_diagnostic`・`contained_diagnostic`）は弱めていない。
- B：export は source をパスと鍵なしで書き（`e6_artifacts._encode`）、replay は再構築した記録と保持者の鍵に結び直す（`e6_replay._decode`）。docstring を現状に合わせて直した。

### 5.3 完成した機能

- A（形式の経路の全体）：DIAG-01 の run を、replay による保持への移動と D85-B の私的な複製への移動の 2 回の再配置を経て受け入れる。内側の判定は PASS、source は記録とともに動き、path-free の digest と `content_identity` は元と同じ（`content_identity` は使用の間に読んだ。複製は後で消えるため）。最終の判定は合成の出所なので UNCONFIRMED。
- 保持した記録の外の source は、保持で拒否され、何も残らない。照合で bundle の外へ動かした source は使われない。
- 同一性の差し替え 3 通り、同じ同一性の別の収集、保持の前の内容の変更は PASS にならない。保持の後の内容の変更は一覧の不一致として FAIL。
- B（export の codec）：codec を通した再配置で、同一性・内容・PASS を保つ。内容の変更、export の同一性の差し替え 3 通り、別の鍵、別の収集は PASS にならない。

### 5.4 回帰の結果（訂正の前と後）

| 試験 | 訂正の前 | 訂正の後 |
|---|---|---|
| A `test_d85_a_diag.py`（UID 1000・0） | 2 failed / 9 passed（保持での拒否、照合での拒否）（両 UID） | 11 passed（両 UID） |
| B `test_d85_b_diag_codec.py`（UID 1000・0） | `79d976e` で 7 passed（4.4 と同じ分割の前の実行の中の、DR-2 の 7 試験。codec の再配置は D71-07 で既に正しかった。euid の試験は分割の後に加えた） | 8 passed（両 UID） |

### 5.5 残る制限

- 合成の DIAG-01 の run と合成の鍵だけで確かめた。実の診断の収集・実の replay の環境では確かめていない。
- 鍵の一致は受入（`contained_diagnostic`）が確かめる。保持の検査は場所だけである。

### 5.6 オーナーの判断・ブロッカー

- なし（製品のコード・記録の形式・暗号は変えていない）。

### 5.7 変更したファイル

- 共有：`tests/support/e6_trust.py`、`tests/unit/test_d85_a_diag.py`（新規）。
- B だけ：`tests/support/e6_replay.py`（docstring）、`tests/unit/test_d85_b_diag_codec.py`（新規）。

### 5.8 コミット

- A `e7008b79e156ec4807198e57750c14e48fd0ce77`、B `c30b1929aca89bba7d836b41b37909b652ad0784`（`cherry-pick -x`）、B `abd0dd954e5f0af919a64f073e0fb784a8449535`（B の回帰）。

---

## 6. 試験の環境

- Python 3.12.3（各 worktree の `.venv`、`uv.lock` で固定、`uv run --offline`）。Linux 6.18.44。マーカー `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。
- 有効 UID 1000（`setpriv`、venv の python。セッションと各試験で実効 UID を印字して確かめた：`SESSION euid=1000 uid=1000 egid=1000`）と、UID 0（`SESSION euid=0 uid=0 egid=0`）。
- 実際の命令（セッションの scratchpad の 2 つのスクリプト。ファイルだけを受け付け、存在しないファイルは拒否する）：
  - UID 1000：`setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=/usr/bin:/bin HOME=/tmp/d81-nonroot PYTHONPATH=/tmp/d81-nonroot <worktree>/.venv/bin/python -B -m pytest -q -s -p no:cacheprovider -p euidplug -m "<上のマーカー>" -W error::ResourceWarning <選んだファイル>`
  - UID 0：`PYTHONPATH=/tmp/d81-nonroot uv run --offline python -B -m pytest -q -s -p no:cacheprovider -p euidplug -m "<上のマーカー>" -W error::ResourceWarning <選んだファイル>`
  - `euidplug` は、セッションと各試験の実効 UID を印字する小さな pytest のプラグインである。D80 の 2 件だけの実行は、2 つのファイルを選び `-k` で 2 つの試験を選んだ。
- 外側の時間の上限（`timeout`）：単独のファイルと小さな選択は 300 秒、A の影響範囲（156 件・157 件の実行）は 900 秒、B の影響範囲は 1200〜1500 秒。どれも上限に達していない（A の影響範囲は約 7〜9 秒、B は約 20〜27 秒）。ブロックしうる場合は、試験の中の D83 のハードアラーム（10 秒）の下で実行した。
- 選んだファイルだけを実行し、外側の時間の上限（`timeout`）をかけた。リポジトリ全体・ディレクトリ全体の実行、資源を使い果たす実験はしていない。ブロックしうる場合は D83 のハードアラームの下で実行した。

| 実行 | UID 1000 | UID 0 |
|---|---|---|
| A：`e6_trust` を使う試験の全ファイル（9 ファイル：D70・D72・D76・D81・D83×2・D85×3） | 157 passed | 157 passed |
| B：基準 `79d976e`（`e6_trust` を使う 13 ファイル） | 219 passed | 219 passed |
| B：共有の cherry-pick の直後（同じ 13 ファイルと D85 の共有の 3 ファイル） | 1 failed / 258 passed（4.4 の記述子の数） | 同じ |
| B：最終（`e6_trust`・`e6_replay` を使う 18 ファイル） | 276 passed | 276 passed |
| B：D80 の 2 件（`test_d75c_02_…retained_then_synthetic`、`test_d73_05_…from_the_real_replay`）を `-k` で個別に実行（共有の cherry-pick と、分割の前の B の D85 の試験を入れた後） | 2 passed | 2 passed |

- 最終の実行の時点：A は `af400ed`、B は `e633ca2`（その後は文書のコミットだけ）。D80 の 2 件は、B の最終の 276 件の実行にも含まれ、失敗はなかった。
- 静的な検査：`ruff check`・`ruff format --check`・`mypy`（変更したファイル）、`lint-imports`（10 kept、0 broken。A・B）、`tools/secret_scan.py`（index と各コミット。A・B とも 0）。

## 7. 資源の後始末の結果

- 試験の中で、記述子の数が元に戻ること、私的な複製の置き場が空であること、保持者の根が空であること、保持者のロックとディレクトリの保持（`_locks`・`_dirs`）が空であることを確かめた。`ResourceWarning` は誤りとして扱い、出なかった。
- 全実行の後、既定の一時ディレクトリに `e6-accept-*` は残っていない（0 件）。訂正の前の B の結果を得るための一時の worktree（`79d976e`）は、実行の後に `git worktree remove` と `prune` で消した。各試験の `tmp_path` の下のファイル（保持の根・合成の記録・ソケットの inode を含む）は、pytest の既定の basetemp（`/tmp/pytest-of-<user>/`）に、pytest 自身の保持の決まりのとおりに残る。

## 8. 本番の照合の予算（**未解決の本番の資格の要件**。解決したとは言わない）

### 8.1 要件

本番の照合は、次をすべて含む一つの予算で、決まった時間と資源の中で終わるか、閉じた側に失敗しなければならない：

1. 合計のバイトの予算（保持した証拠の全体。今はファイルごとの上限 `MAX_RETAINED_FILE` しかない）。
2. ディレクトリの列挙と走査（項目数・深さ・ディレクトリごとの項目数。今は合成の `MAX_RETAINED_ENTRIES`・`MAX_RETAINED_DEPTH`）。
3. 繰り返しの走査（D85-B は照合ごとに、保持の読み、複製の書き、使用の後の複製の読みをする。受入を何度も呼べばその回数だけ増える）。
4. 承認した入力の読み取り（今は `MAX_GRANTED_INPUT`、入力ごと）。
5. 端から端までの期限（今はない。ファイルごと・項目ごとの上限は、端から端までの期限ではない）。
6. 上限での失敗と後始末（後始末そのものに使える時間と、後始末の失敗の記録）。

### 8.2 提案する設計（PROPOSED）

- **一つの予算のオブジェクト**（例：`VerificationBudget`）を、照合の一回の呼び出しの始めに作り、走査・読み取り・書き込み・入力の読み取り・診断の検証のすべてに渡す。単調な時計の期限、合計のバイト（読み・書きを別に数える）、項目数、深さ、ディレクトリごとの項目数、走査の回数、複製のためのディスクの使用量を持つ。
- **途中での確認**：各 chunk・各項目・各ディレクトリで差し引き、超えたら型のある理由（例：`budget exhausted: bytes`）で閉じた側に失敗する。部分的な結果は判定に使わない。
- **後始末の予約**：期限の中に、後始末だけに使う時間の枠を先に取っておく。後始末が枠を超えたときは、残ったもの（パス・記述子）を記録して失敗を伝える。
- **ディスク**：私的な複製の前に、置き場の空きが証拠の大きさと余裕を満たすことを確かめる。
- **繰り返し**：一つの bundle の受入の回数と、同時に行う照合の数を数え、予算の外にしない。

### 8.3 決め方の基準（任意の値は置かない）

- 値は、実の証拠の大きさ・項目数・深さの**事前に登録した測定**（分布と上位の分位）から決める。合成の fixture の値は使わない。
- 端から端までの期限は、supervisor の期限と、評価の全体の時間の予算（D64-04 の時間の予算の整合）に従属させる。
- 余裕の倍率、失敗したときの扱い（再試行しない・人の判断に回す）、ディスクの余裕は、オーナーが決める。
- 上限で失敗する場合と後始末を、各上限について、合成の試験と、承認された実環境での測定で確かめる。

### 8.4 状態

- 未解決。D85 では、合成の深さの上限（`MAX_RETAINED_DEPTH = 32`）を加えただけで、これも本番の閾値ではない。

## 9. 制限された領域・オーナーの判断・ブロッカー

### 9.1 本番の照合から使用までの境界（製品のコードの変更が要る。変えていない）

- 理由：`agent_core_supervisor.record`（`SupervisorRecord.inspect`・`acquire_lock`）と `agent_core_supervisor.diagnostic`（`verify_diagnostic`）は、パスで記録を開く。D85-B の合成の境界は `/proc/self/fd/<fd>/…` のパスを渡して、これらを変えずに使っている。本番では、受入された製品のコードを変える必要がある。
- 必要な変更（案）：
  1. `SupervisorRecord` と `verify_diagnostic` に、持っているディレクトリの記述子と名前で開く入口（`dir_fd` を受け、`O_NOFOLLOW`・`O_NONBLOCK`、`fstat` で同一性と種類を確かめる）を加える。
  2. 受入の側の私的な複製を、製品の側の部品（記述子で作り、記述子で消す）にする。
  3. ロックを、持っている記述子で取る入口（`acquire_lock_fd`）を加える。
- 合成の試験の仕様（製品のコードを変える許可が出たときに、先に書く試験）：
  - パスが置き換えられても、`dir_fd` で開いた記録が照合したものと同じであること（置き換えの後に開く・ディレクトリの置き換え）。
  - `dir_fd` の入口がシンボリックリンク・FIFO・ソケット・デバイスを、ブロックせずに拒否すること（ハードアラームの下）。
  - `acquire_lock_fd` が、パスの `acquire_lock` と相互に排除すること（両方向）。
  - 途中の失敗で、記述子とロックが残らないこと（UID 1000 と 0）。
- 記録の形式・暗号のプロトコルの変更は要らない。

### 9.2 オーナーの判断を待つもの

- 本番の照合の予算の値と方針（8 章）。
- DR-1 の脅威のモデル：同じ実効ユーザーの干渉を範囲外にすること、`/proc` への依存。
- 9.1 の製品のコードの変更の許可。

### 9.3 残る制限（明示）

1. DR-1 は、同じ実効ユーザーによる無制限の干渉からの保護を確立しない。
2. 使用の後の比較は、使用の間の一時的な変更と、その後の元への復元を、すべて検出するわけではない（最後の走査の前に戻された変更は見えない）。
3. 私的な複製の実装は Linux の `/proc`（`/proc/self/fd`）に依存する。
4. 本番の記述子による入口（`agent_core_supervisor` の `record`・`diagnostic`、9.1）は実装していない。
5. 脅威のモデルは、オーナーの承認を待つ。
6. DR-2 は、合成の証拠と合成の鍵でだけ確かめた。
7. 再配置の digest の元の問題（パスを含む同一性）は、D85 ではなく、以前に D71-07 で訂正されていた。
8. 合計の照合の予算と、端から端までの期限は実装していない（8 章）。
9. HT-SQL-1 は未解決である。
10. 実の launcher と本番の資格の確認は終わっていない。

### 9.4 正式な状態（変えない）

- **DR-1・DR-2 は正式には未解決のまま**とする。D85 は合成の支援と試験の範囲での構築であり、独立の受入はしていない。
  - 範囲（D113 で追記）：ここでの「未解決」は、D85 の時点の正式な状態（独立の受入をしていないこと）の範囲の記録である。DR-2 の反例（証拠の digest が診断の記録の元の path を含み、別の path での replay が一致しない）は、D72 の訂正（096103a、D71-07）で既に解消していた（P108 の W-C0 で確認、agent-core-evidence claude/p108-evidence 00985c5。D78 6 章の DR-2 の注記）。DR-1 はこの範囲の外で、変わらない。
- HT-SQL-1 は未解決で、別に追跡する。
- 実の launcher と本番の資格の確認は終わっていない。
- E-5 は受入済みのまま。SG-1 は受入していない。Phase 2 は 9/15 のまま。E-6 は受入していない。
- 独立の受入を宣言しない。push・merge は別の許可を待つ。
