# D81：D80 の訂正（非特権の UID での証拠の照合）

> 文書の状態：**DRAFT**（D81 の記録。独立の受入はしていない）
> 作成：2026-12-03　担当：Claude Code（実装・試験）。審査は Codex の焦点を絞った再審査を待つ。
> D81-F（2026-12-03）：内容の完全性とファイルの同一性を区別するよう、記述を訂正した（14章）。実行の挙動は変えていない。

## 1. 起点と結果のコミット

| 対象 | ブランチ | 起点（凍結した基準） | D81 のコード・テストのコミット |
|---|---|---|---|
| A | `impl/phase-2-evaluation` | `04799c3559d6f6205f3039740b0021c2f491d704` | `ca21267d4d35facebb4dfec7a099f3836a34128c`（共有の訂正） |
| B | `dev/weekend-e6-development` | `a0d6862e410e320e1f0272f6519e6fae498578da` | `60b1abf55092ff3eb13da53363b7bc1bc5cf55a9`（`ca21267` を `cherry-pick -x`）、`ce4f2ad9a2a11a780d31815f7073c254c125ff7c`（B のみ：実の replay での回帰） |

- 参照 `39d929f7906b9afecfac653718cd5003ff2886f4` と main `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c` は変えていない。
- この文書と `docs/STATUS.md` は、各ブランチで上のコミットの後に、文書のコミットとして加える（SHA は報告に記す）。
- push・merge はしていない。CI・実環境の実行・インフラの操作・有料 API・holdout への接触はしていない。
- D80 の判定：A は PASS 70/70、B は FAIL 124/126（HIGH 0、MEDIUM 1、LOW 0）。D79-F は独立に PASS。D81 は D79-F のコード（`e6_coordinator` の pre-drive の finalization）に触れていない。

## 2. D80-01（MEDIUM）：根本原因

- 現象：有効 UID 1000 で、保持した合成の証拠が `main record: the record does not verify: PermissionError` で FAIL。期待は UNCONFIRMED（理由 `synthetic provenance never qualifies`）。
- 経路：
  1. 実の replay（B の `support.e6_replay`）は、自分の私的な写しの主記録を `SupervisorRecord.inspect` で照合する。`inspect` は記録のロックを取る（`src/agent_core_supervisor/record.py:201` → `:74` の `_lock`）。`_lock` はロックのファイル `<record>.lock` を `O_RDWR | O_CREAT | O_NOFOLLOW, 0o600` で開く。これで保持の作業ディレクトリに `deadline-supervisor.log.lock`（空）ができる。
  2. authority（`tests/support/e6_trust.py` の `SyntheticLauncher._bundle`、旧 312 行）は、作業ディレクトリの**すべての**ファイルを `0o400` にした。ロックのファイルも含む。
  3. 正式の受入（`formal_acceptance` → `_accept` → `inspect` → `_lock`）は、`0o400` のロックを `O_RDWR` で開こうとして、非特権の UID では `PermissionError` になる。UID 0 はファイルの権限を迂回するので通る。
- つまり、変わらない証拠と、照合のたびに開かれる可変のロックの状態とを、区別していなかった。UID 0 だけの試験では見えなかった。

## 3. 訂正（最小、合成の証拠の保持の基盤の中だけ）

変えたファイル（正確な一覧）：

| ファイル | 種類 | A | B |
|---|---|---|---|
| `tests/support/e6_trust.py` | 共有の支援コード（訂正） | `ca21267` | `60b1abf` |
| `tests/unit/test_d81_a_shared.py` | 共有の回帰テスト（新規） | `ca21267` | `60b1abf` |
| `tests/unit/test_d81_b_real_replay.py` | B のみの回帰テスト（新規） | — | `ce4f2ad` |
| `docs/reviews/D81_D80_CORRECTION.md`、`docs/STATUS.md` | 文書 | 文書のコミット | 文書のコミット |

- 本番のスーパーバイザ（`src/agent_core_supervisor/`）と記録の形式は**変えていない**（`git diff a0d6862 HEAD -- src` は空）。
- `e6_trust.py` の変更：
  - `verification_lock(evidence)`：許すロックの道筋を `record.lock_path(evidence.record_path)` の**ただ 1 つ**に固定する（本番の `lock_path` をそのまま使う）。
  - `_prepare_lock(lock)`：保持のとき、ロックがなければ作り（`O_CREAT | O_NOFOLLOW | O_NONBLOCK`、`0o600`）、通常のファイルで、有効 UID の所有で、空であることを確かめ、`0o600` にする。そうでなければ `TrustError` で拒み、何も保持しない。
  - `_bundle`：ロックを除くすべてのファイルを、これまでどおり `0o400` にする。chmod の前に記号リンクを拒む（chmod はリンクの先を変えるため）。
  - `_retained_problem`：内容の在庫の比較（従来どおり）の**後に**、`_protection_problem` で、すべてのファイルが有効 UID の所有であること、ロックがちょうど `0o600`、他のすべてがちょうど `0o400` であることを確かめる。

## 4. 証拠とロックの保護のモデル

| 項目 | 変わらない証拠（ロック以外のすべて） | 照合のロック（ただ 1 つの可変の状態） |
|---|---|---|
| 道筋 | 作業ディレクトリの下のすべてのファイル | `record.lock_path(evidence.record_path)`＝`<work>/deadline-supervisor.log.lock`。`evidence` は bundle の MAC で縛られ、`record_path` は作業ディレクトリの中（`_inside`） |
| 所有 | 有効 UID | 有効 UID（保持のときと受入のときに確かめる） |
| 権限 | ちょうど `0o400`（受入のときに確かめる） | ちょうど `0o600`（スーパーバイザが自分で作るときの権限と同じ。受入のときに確かめる） |
| 中身 | SHA-256 で在庫に入る（内容の完全性） | **在庫に入る**。空のファイルの SHA-256（内容の完全性）。書き込みと削除は在庫の不一致で、記号リンク・ディレクトリへの置き換えは在庫の走査で拒む。**ファイルの同一性（inode）は記録しない**。同じ有効 UID の所有で `0o600` の、別の空の通常のファイルへの差し替えは検出されないことがある（下の「内容の完全性とファイルの同一性」） |
| 寿命 | 保持のときに作られ、`release`/`close` で消える | replay の照合で作られる（なければ保持のときに作る）。bundle と一緒に保持され、`release`/`close` で作業ディレクトリごと消える |
| 在庫との関係 | 在庫と完全に一致すること | 在庫から**除外しない**。名前で特別扱いするのは権限の値だけ。他の `.lock` という名前のファイル（例：`deadline-supervisor.log.head.lock`、下位ディレクトリの同名）は予期しないファイルとして拒む |

- 内容の完全性とファイルの同一性（区別する）：
  - 在庫が確かめるのは**内容の完全性**である。内容のハッシュは、inode やファイルの**同一性を確立しない**。D81 は同一性を記録していない。
  - そのため、ロックを、同じ有効 UID の所有で `0o600` の、同じ形の空の通常のファイルに差し替えても、検出されないことがある。証拠のファイルも、同じ内容・同じ権限・同じ所有のファイルへの差し替えは同様に区別しない。
  - 確認は bundle を照合するときのものであり、照合から利用までの**連続した同一性を確立しない**（DR-1、未解決）。
  - これらの制約は D81 で解消していない。
- 相互排他：ロックの仕組み（`flock(LOCK_EX | LOCK_NB)`）は変えていない。別の持ち主がロックを持つ間、受入は `SupervisorRecordBusyError` で FAIL になる（試験で確かめた）。`flock` はファイルの中身を変えないので、在庫は変わらない。ただし `flock` は、それを取ったファイルに対するものである。ロックのファイルが差し替えられた場合に相互排他へどう影響しうるかは、**D82 の独立の評価を要する**。解消したとは言わない。
- 変わらないもの：内容の束縛と完全性の照合、予期しない・変わった・失われた証拠の拒否、authority の所有と承認された入力の対応、合成の由来の制限（`synthetic provenance never qualifies`）。
- 弱めていないこと：権限を広く緩めていない（ロック 1 つに、スーパーバイザ自身の `0o600` を許すだけ）。任意のファイルを照合から外していない。

## 5. A が D80 で PASS だったのに、この共有の訂正を要る理由

- 欠陥は**共有の** `tests/support/e6_trust.py` にあった。A にも同じコードがある。
- A には実の replay（`support/e6_replay.py`）がない。A のテストは replay の代わり（`test_d76_a_shared.py` の `stub_replay`）を使い、それは記録を写すだけで照合しない。だからロックが保持のときにできず、A では欠陥が隠れていた。
- A でも潜在の欠陥が見える：代わりの replay のままでも、最初の受入がロックを**新しく作る**ので、保持した証拠にファイルが 1 つ増え、同じ bundle の 2 回目の受入は「内容が照合した内容でない」で FAIL になっていた（`test_d81_a_lock_the_replay_did_not_create_is_made_at_retention`。訂正の前は UID 0 でも FAIL）。また、実の replay と同じく照合する代わり（`verifying_replay`）では、UID 1000 で D80-01 と同じ `PermissionError` が出た。
- 共有のコードを A と B で同じに保つ決まり（A を先に、B へ `cherry-pick -x`）に従った。

## 6. 加えた回帰テスト

`tests/unit/test_d81_a_shared.py`（共有、25 件。A の代わりの replay を、実の replay と同じく記録を照合するようにした `verifying_replay` を使う）：

- 有効な証拠は provenance の拒否の前に照合され、UNCONFIRMED（理由 `synthetic provenance never qualifies`）。2 回目も同じ（`test_d81_valid_evidence_verifies_before_the_provenance_rejection`）。
- replay が作らなかったロックは保持のときに作る（`..._is_made_at_retention`）。
- 証拠は読み取り専用、ロックがただ 1 つの可変の状態（`0o600`、空、有効 UID、在庫の中）。受入の後も変わらない（`test_d81_the_evidence_is_read_only_and_the_lock_is_the_only_mutable_state`）。
- 変えた証拠（主記録・head・diag）の拒否、削除した証拠とロックの拒否、予期しないファイル（3 通り）の拒否。
- 権限の変更の拒否（証拠を `0o600`・`0o644` に、ロックを `0o400`・`0o640` に）。
- 変えたロック（書き込み・記号リンク・ディレクトリ）の拒否。別の所有者のファイルの拒否（所有者の変更には特権が要るので、有効 UID を変えて模す）。
- ロックを持つ間は受入が `SupervisorRecordBusyError` で FAIL、離せば UNCONFIRMED（相互排他）。
- 解放した証拠は受け入れない。ロックも消える。
- 保持のときに使えないロック（中身あり・記号リンク）は拒み、何も保持しない。
- 実行の有効 UID を出力する（`test_d81_the_effective_uid_is_recorded`）。

`tests/unit/test_d81_b_real_replay.py`（B のみ、10 件。実の replay を使う D76 の `verified` の fixture）：

- 実の replay が作るロックがただ 1 つの可変の状態で、`p1-journal-final.db` を含む他は `0o400`。受入を 2 回しても UNCONFIRMED のまま、保持は変わらない。
- 変えた・消した証拠（diag、P1 の journal）、予期しないファイル（2 通り）、書き込んだロック・`0o400` に戻したロック（D81 の前の保持）、解放した bundle を拒む。ロックを持つ間は受け入れない。

## 7. 実行したコマンドと結果

すべて、明示に選んだファイルだけ。起動の前に、選んだファイルが空でなく存在することを確かめて一覧を出力した。marker は `-m "not privileged and not sandbox and not simulation and not e5 and not e6"`、`-W error::ResourceWarning`。警告の抑制・表明の弱化・テストの skip はしていない。

非特権の実行：`setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=/usr/bin:/bin HOME=/tmp/d81-nonroot ... <worktree>/.venv/bin/python -B -m pytest -q -s -p no:cacheprovider -p euidplug <markers> <files>`。各ワークツリーの固定した Python 3.12 の venv（`uv.lock`、23 パッケージ）をそのまま使った。`euidplug`（コミットしていない、一時の pytest のプラグイン）が、セッションの開始時に `os.geteuid()`/`os.getuid()`/`os.getegid()` を、**各テストの実行の中で** `EUID <euid> <nodeid>` を出力する。UID 0 の実行は `uv run --offline python -B -m pytest ...`（同じ marker と同じプラグイン）。

| 実行 | ファイル | 有効 UID（実測） | 結果 |
|---|---|---|---|
| A 訂正の前 | `test_d81_a_shared.py` | 1000（25/25 件のテストで 1000） | 11 failed, 14 passed（D80-01 と同じ `main record: the record does not verify: PermissionError` を含む） |
| A 訂正の前 | 同上 | 0（25/25 件で 0） | 8 failed, 17 passed（有効な証拠の試験は UID 0 では通る＝UID 0 だけの試験では不十分であることの実証） |
| A 訂正の後 | 同上 | 1000（25/25） | 25 passed |
| A 訂正の後 | 同上 | 0（25/25） | 25 passed |
| A 影響範囲 | `test_d70_a_independent.py`、`test_d72_a_formal.py`、`test_d76_a_shared.py`、`test_d81_a_shared.py` | 1000（93/93） | 93 passed |
| A 影響範囲 | 同上 | 0（93/93） | 93 passed |
| B 訂正の前 | `test_d81_b_real_replay.py`（`e6_trust.py` を `a0d6862` の版に一時的に戻して実行、その後戻した） | 1000（10/10） | 5 failed, 5 passed（失敗：`verification_lock` がない 4 件、ロックの `PermissionError` 1 件。通った 5 件は、前から拒否されていた変更・予期しないファイルの保護と UID の記録） |
| B 影響範囲 | `test_d70_a_independent.py`、`test_d70_b_export.py`、`test_d70_b_scenarios.py`、`test_d72_a_formal.py`、`test_d72_b_lifecycle.py`、`test_d74_b_lifecycle_formal.py`、`test_d76_a_shared.py`、`test_d76_b_corrections.py`、`test_d81_a_shared.py`、`test_d81_b_real_replay.py` | 1000（186/186） | 186 passed |
| B 影響範囲 | 同上 | 0（186/186） | 186 passed |

- A の訂正の前の UID 0 の実行は、`importlib` で fixture を読む形に直す前のテストのファイルで行った（テストの中身は同じ）。A の訂正の前の UID 1000 の実行は、最終のテストのファイルで、`e6_trust.py` を `04799c3` の版に一時的に戻して取り直した（11 failed, 14 passed、同じ内訳）。戻した後の差分がないことを確かめた。
- 影響範囲の選び方：`e6_trust` か D76 の B の fixture を使うテストのファイル（`grep -l`）。D79-F の `test_d79f_b_predrive.py` は `e6_trust` を使わず、D81 の変更の影響を受けないので実行していない。
- 静的な確認（A・B とも）：`ruff check`・`ruff format --check`（変えたファイル）通過、`mypy`（変えたファイル）問題なし、`lint-imports` 10 kept・0 broken、`secret_scan.py` worktree・index・commit で 0、`uv lock --check --offline` Resolved 23 packages。
- 共有の対応：`git patch-id --stable` が `ca21267` と `60b1abf` で同じ（`79ade336…`）。

## 8. D80 で失敗した 2 つのテスト（B、有効 UID 1000）

| テスト | 訂正の前（`e6_trust.py` を `a0d6862` の版で） | 訂正の後 |
|---|---|---|
| `tests/unit/test_d76_b_corrections.py::test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic` | FAILED（455 行：`assert 'FAIL' == 'UNCONFIRMED'`）、EUID 1000 | PASSED、EUID 1000 |
| `tests/unit/test_d74_b_lifecycle_formal.py::test_d73_05_the_bundle_comes_from_the_real_replay` | FAILED（252 行：`assert 'FAIL' == 'UNCONFIRMED'`）、EUID 1000 | PASSED、EUID 1000 |

選択：上の 2 ファイルと `-k "test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic or test_d73_05_the_bundle_comes_from_the_real_replay"`（2 selected、34 deselected）。UID 0 でも、B の影響範囲の 186 件の中で通っている。

## 9. 順序の契約（D80 の推奨の記録）

- D80 の推奨：提案した final の P1 outcome の順序の規則（final の P1 outcome は、その最終の読み取りの完了の記録の前）は、**今の、最終の読み取りが 1 つだけの証拠のモデル**に合う。
- 将来、読み取りが複数のモデルにするなら、各 outcome と、その読み取りとの**明示の対応**が要る。
- 認証された順序番号（seq）での順序と、時刻の包含は保つ。D81 では証拠のモデルを広げていない（D81 は `e6_lifecycle` に触れていない）。

## 10. 延期した要求と、未検証の項目（解消していない、追跡を続ける）

- **DR-1**（証拠の照合と利用の一貫性、verification-to-use）：**未解決**。`_retained_problem` の照合（内容・所有・権限）と `_accept` での利用の間の隙は残る。D81 の所有・権限の確認も照合のときの確認である。実の authority の有効化と、正式の E-6 の受入の前に解消する（`D78_D77_CORRECTIONS.md` 6章）。
- **DR-2**（DIAG-01 の再配置の一貫性）：**未解決**。正式の E-6 の受入の前に解消する（同 6章）。
- **HT-SQL-1**（古いテストの SQLite の後片付け）：E-6 とは別に追跡（B の `D79F_D79_CORRECTION.md` 7章）。
- **実の launcher と本番の資格**：未実装・未検証。anchor は合成で、`E6_NO_TRUSTED_LAUNCHER` のまま。D81 は合成の証拠の保持の基盤だけを直した。
- 未検証の項目：
  - 非特権の実行は UID 1000（`ubuntu`）だけで確かめた。他の UID、別の umask、ACL・SELinux のある環境、ネットワークのファイルシステムでは確かめていない。
  - 所有者の違うファイルの拒否は、有効 UID を変えて模した（実際に所有者を変えるには特権が要る）。
  - **明示の制約（特殊なファイル）**：名前付きパイプなど特殊なファイルが保持のディレクトリに置かれた場合、`sha256_file` が開くときに止まる可能性がある（D81 の前からの性質。ロックについては `O_NONBLOCK` で開く。D81 では範囲の外として扱い、変えていない。解消していない）。
  - **明示の制約（ファイルの同一性）**：内容のハッシュは inode やファイルの同一性を確立しない。同じ有効 UID の所有の、同じ形の空の通常のファイルへのロックの差し替えは検出されないことがある。照合から利用までの連続した同一性も確立しない（DR-1）。差し替えが相互排他に与えうる影響は D82 の独立の評価を要する（4章）。
- E-6 の正式の受入は宣言しない。

## 11. 共有の修正の対応（A ↔ B）

| 内容 | A | B |
|---|---|---|
| 共有の訂正（`e6_trust.py`、`test_d81_a_shared.py`） | `ca21267d4d35facebb4dfec7a099f3836a34128c` | `60b1abf55092ff3eb13da53363b7bc1bc5cf55a9`（`cherry picked from commit ca21267…`、patch-id 同じ） |
| 実の replay での回帰（`test_d81_b_real_replay.py`） | —（A に実の replay がない） | `ce4f2ad9a2a11a780d31815f7073c254c125ff7c` |

## 12. Codex の焦点を絞った再審査への準備

- 準備はできている（ローカルのコミット。push は別の許可を待つ）。見てほしい点：
  1. 保護のモデル（4章）：ロック 1 つだけを `0o600` で許し、在庫から除外しないこと。他の `.lock` の名前が特別扱いされないこと。
  2. 相互排他：ロックを持つ間は受け入れないこと（試験で確かめた）。あわせて、内容のハッシュがファイルの同一性を確立しないこと、ロックのファイルの差し替えが相互排他に与えうる影響の独立の評価（4章・10章）。
  3. 本番のスーパーバイザと記録の形式が変わっていないこと。
  4. 非特権の試験の方法（7章）：各テストの中で有効 UID を出力していること。
- 範囲：A は `04799c3..ca21267`（＋文書）、B は `a0d6862..ce4f2ad`（＋文書）。

## 13. 状態

- D81 は独立に受け入れられていない。
- E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。

## 14. D81-F：記述の正確さの訂正

- 起点：D81 の push の前の確認で、コミット済みの記述が、内容のハッシュでロックのファイルの差し替えを検出できるかのように書いていたことを見つけ、push を止めた（`tests/support/e6_trust.py` のコメント、`tests/unit/test_d81_a_shared.py` の docstring、D81 の報告）。
- 訂正：内容の完全性とファイルの同一性を区別して書き直した（`e6_trust.py` のコメント、`test_d81_a_shared.py` の docstring、この文書の 4章・10章・12章）。
- 変えていないもの：実行の挙動、テストの表明、ファイルの権限、ロックの仕組み、本番のスーパーバイザのコード。コメント・docstring・文書だけの訂正なので、pytest は実行していない。
- 解消していないもの：ファイルの同一性、照合から利用までの連続した同一性（DR-1）、差し替えが相互排他に与えうる影響（D82 の評価を要する）、特殊なファイルの扱い。
