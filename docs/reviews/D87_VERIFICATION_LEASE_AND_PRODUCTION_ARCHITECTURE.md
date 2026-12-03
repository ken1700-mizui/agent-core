# D87：照合の lease と、本番の安全の設計（D87-A〜D87-E）

> 文書の状態：**DRAFT**（独立の審査の前）　作成：2026-12-03　指示：D87
>
> - **D87-A**（照合の lease）：合成の支援のコードと試験だけを実装した。ローカルにコミットした。push はしていない。
> - **D87-B〜D87-E**：設計と提案、合成の試験の仕様だけ。オーナーの承認ではない（**PROPOSED**）。
> - **変えていないもの**：受け入れた製品のコード、supervisor の振る舞い、記録の形式、暗号のプロトコル、依存関係、CI。
> - **宣言しないもの**：独立の受入、DR-1・DR-2 の正式な解決、E-6 の受入、SG-1 の合格。
> - **状態**：E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。HT-SQL-1 は別に追跡する。実の launcher と本番の資格は未完了のまま。
>
> この文書の区別：
> - **【実験】**：この session で実行して得た結果。
> - **【静的】**：コードと文書を読んでの評価。実行していない。
> - **【提案】**：要件と設計の提案。承認されていない。

## 0. 起点（凍結した基準）とコミット

| 対象 | SHA |
|---|---|
| A（`impl/phase-2-evaluation`）の基準 | `3c67fa62671d901b04076f3872e3c42f3a160569` |
| B（`dev/weekend-e6-development`）の基準 | `3a46a0e21deac2329a559cebd9c5c84b3e343026` |
| main | `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c` |
| 設計の参照（`dev/parallel-infrastructure-development`） | `39d929f7906b9afecfac653718cd5003ff2886f4` |

| コミット | 枝 | 内容 |
|---|---|---|
| `bdcc6749c47a986e45f99684aeb15084dc168530` | A | D87-A：検証の lease（共有。`tests/support/e6_trust.py`、`tests/unit/test_d87_a_lease.py`） |
| `4fa6a68eaa03f99cdaed23ebc555a11f2c6e1d51` | B | 上の `cherry-pick -x`（patch-id `f7a6c09791e0` が A と一致） |
| `bcd307ad31643e83cb82087d2db532fb569a7518` | B | B だけの試験。実の replay での lease（`tests/unit/test_d87_b_lease_real_replay.py`） |

- この文書と `docs/STATUS.md` は、上の後の文書のコミットに入る。
  - A：`13d0ee8aa118fd2613bf0000089e0a3071b90123`。
  - B：`e9c022e95d7cf5b29b7683c4c80ad5ee63c28fd1`。
  - この二つは cherry-pick ではなく、別々のコミットである。`docs/STATUS.md` の内容が枝ごとに違うため。この文書は A と B でバイト単位で同じ。
- D87 の preservation の許可（D88 の審査の準備）による、この文書だけの訂正は、A の文書だけのコミット一つで行い、B へ `cherry-pick -x` で移す。SHA は報告に書く。
- 並行の試作の枝と、並行の W28 の開発には触れていない（読んだのは設計の参照 `39d929f` だけ）。

---

## 1. D87-A：照合の lease（実装。合成の支援と試験だけ）

### 1.1 確かめた要件

D86 の MEDIUM（A・B で共有。必須）：

- 保持者（`ExportLedger`）は、bundle ごとに保持したロックの**開いたファイルの記述（OFD）を一つ**だけ持つ。
- `flock` のロックは OFD に属する。そのため、重なった二つ目の `formal_acceptance` は、同じ OFD に `LOCK_EX` を競合なしで再び取れた。
- 先に終わった呼び出しの `LOCK_UN` が、両方のロックを外した。その結果、もう一方の照合が証拠をまだ使っている間に、独立の `sr.acquire_lock` が成功した。
- 照合の間の `release`・`close` が、保持した記述子を閉じることもできた。

D87 の指示から確かめた要件：

1. bundle ごとの照合の lease が、次のすべてを覆う。
   - 保持した記述子への参照の取得
   - ロックの取得
   - 証拠の照合と私的な複製の作成
   - すべての受入の利用者
   - 使用の後の完全性の確認
   - 私的な複製の後始末
   - ロックの解放
2. 重なった呼び出しが、同じ OFD を互いに独立に unlock できないこと。
3. 次の場合を定義し、試験すること。
   - 二つ目の照合の要求
   - 照合の間の release
   - 照合の間の close
   - 例外での終わり
   - 作成の途中の失敗
   - 繰り返しの順の照合
   - 独立の supervisor とのロックの競合
4. 無制限の待ち、deadlock、記述子の早すぎる close、flock の早すぎる解放がないこと。sleep を使わず、決まった同期を使うこと。
5. 独立に開いたロックが、進行中の照合の寿命の全体が終わるまで取れないこと。
6. 既存の同一性・内容の完全性・後始末の保証を保つこと。

### 1.2 実装（`tests/support/e6_trust.py`）

**lease の状態**（`ExportLedger`）：

- `_leases: set[str]`：照合中の bundle。
- `_mutex: threading.Lock`：`repr`・比較の外。

**`_take_lease(where)`**：

- 待たない。mutex の下で、すでに lease があれば理由の文字列を返す：`"a verification of this bundle is already in progress"`。
- 保持したロックかディレクトリのオブジェクトが無ければ、それも理由として返す。
- それ以外は lease を登録し、保持した二つのオブジェクトへの参照を返す。
- 参照の取得そのものが lease の中にある。

**`_end_lease(where)`**：mutex の下で lease を外す。

**`_end(where)`**（保持の終わり）：

- lease があれば、何も変えずに `BundleInUseError`（`TrustError` の派生）を投げる。
- mutex の下で記録から外した後に、記述子を閉じる。

**`_hold`・`_hold_dir`**：mutex の下で登録する。

**`_use_verified`** は次の順で動く：

1. lease を取る。取れなければ、その理由で FAIL。
2. lease の中で `_held_problem`（保持したオブジェクトの検査。D83・D85-B）。D85 では `_retained_problem` の中で lease の外にあったが、これを `_use_verified` の lease の中へ移した。
3. `_locked_use`：flock（`LOCK_NB`。競合は FAIL）→ 私的な複製 → 照合 → 使用 → 使用の後の確認 → 複製の削除 → `LOCK_UN`。
4. `finally` で lease を終える。unlock の後に終えるので、lease はロックの解放までを覆う。

**launcher**：

- `release`：lease の間は `BundleInUseError`。何も変えない。
- `close`：lease の無い bundle は解放する。lease のある bundle の名を集めて `BundleInUseError` を投げる。後でもう一度 `close` すれば残りを解放する。
- `_discard`：先に `_end` を呼ぶ。
  - `BundleInUseError` はそのまま投げ直し、ディレクトリは消さない。
  - それ以外の例外は、記録した上で、discard と rmtree を続ける（D85 までの振る舞い）。

**同期**：mutex の中で待つ操作はない。flock は `LOCK_NB` だけ。lease は待たずに拒否する。したがって、この部品の中に無制限の待ちと deadlock の経路はない【静的】。

### 1.3 変更したファイル

| ファイル | 変更 |
|---|---|
| `tests/support/e6_trust.py` | lease（上記）。共有 |
| `tests/unit/test_d87_a_lease.py` | 新。11 件（10 の関数、うち 1 つは 2 つの位置に parametrize）。共有 |
| `tests/unit/test_d87_b_lease_real_replay.py` | 新。4 件。B だけ |

- A の基準からの差分は 2 ファイル、440 行の追加、20 行の削除。
- 製品のコード（`src/`）、supervisor、記録の形式、暗号は変えていない。

### 1.4 試験（何を、どう確かめるか）

**同期の部品**：

- 重なりは `threading.Event` で作る。`Pause` が最初の呼び出しを `trust.<name>`（`_accept`・`_remove_copy`）の中で止める。`paused_in` は worker の thread を始め、`reached` を待つ。
- 待つ時間は、どれも `LIMIT = 10.0` 秒で区切る。worker の `join(LIMIT)` も同じで、時間内に終わらなければ失敗として扱う。
- 主 thread の呼び出しは D83 の `bounded()`（SIGALRM、10 秒）の下で動く。
- sleep は使わない。

**独立の lock の検査**：`_independent_lock_is_held(bundle)` は、別の OFD で `sr.acquire_lock(record)` を試みる。`SupervisorRecordBusyError` なら保持中、取れたら閉じて False を返す。

**実際の `formal_acceptance` の経路での再現**：

- 一つ目と二つ目の呼び出しは、どちらも試験の helper の `_formal` を通る。この helper は `trust.formal_acceptance(spec, bundle, anchor=…, collector=…, ledger=…)` を、launcher の保持者（`ledger`）で直接呼ぶ。
  - A：`tests/unit/test_d76_a_shared.py` の `_formal`。D81・D83 の試験から引き継ぐ。
  - B：`tests/unit/test_d76_b_corrections.py` の `_formal`。
- 止めるのは、`formal_acceptance` の中の `_accept`（受入の利用者）と `_remove_copy`（複製の後始末）だけ。照合の経路そのものは変えていない。
- 重なりの再現の順：
  1. 一つ目の `formal_acceptance` を worker の thread で始める。
  2. 一つ目が `_accept` か `_remove_copy` に着いたら、event で止める。
  3. 主 thread で、同じ bundle に二つ目の `formal_acceptance` を呼ぶ（`bounded()` の下）。
  4. 二つ目が戻った後に、別の OFD で `sr.acquire_lock` を試みる。
  5. 一つ目を再開し、`join(LIMIT)` で終わりを待つ。
  6. もう一度 `sr.acquire_lock` を試みる。
- 訂正の前は、4 で独立のロックが取れた。二つ目の呼び出しの `LOCK_UN` が、共有の OFD のロックを外したため。D86 の指摘の結果そのもの。
- 訂正の後は、4 で `SupervisorRecordBusyError`、二つ目は FAIL `IN_PROGRESS`、一つ目は UNCONFIRMED、6 でロックが取れる。

A の 11 件：

| 試験 | 確かめること |
|---|---|
| `…the_effective_uid_is_recorded` | 実効 UID の印字 |
| `…an_overlapping_verification_is_refused_and_the_lock_stays_held[during-use]`・`[at-cleanup]` | 一つ目を `_accept`（使用の中）・`_remove_copy`（後始末の中）で止める。そこで二つ目を呼ぶ。**独立のロックが取れないまま**であり、二つ目が FAIL `IN_PROGRESS` である。一つ目を再開すると UNCONFIRMED（合成の由来）になり、その後に独立のロックが取れる |
| `…a_verification_re_entered_from_a_consumer_is_refused` | 利用者の中からの同じ bundle の再入が FAIL `IN_PROGRESS`。外側の判定は変わらない |
| `…release_during_a_verification_is_refused_until_it_ends` | 照合の間の `release` は `BundleInUseError`（"being verified"）。保持した記述子は `fstat` でき、ディレクトリもある。照合の後の `release` は True で、記述子が 2 つ減る |
| `…close_during_a_verification_releases_the_others_then_refuses` | 照合中でない bundle は解放する。照合中の bundle は拒否する。照合の後の `close` で根が空になる |
| `…the_lease_covers_the_held_descriptor_references` | `_held_problem` の中（参照の取得の後、ロックの前）からの `release` も拒否される |
| `…an_exception_in_a_consumer_ends_the_lease` | 利用者の例外はそのまま伝わる。lease・ロック・複製が残らず、次の照合が通る |
| `…a_partial_construction_failure_ends_the_lease` | `tempfile.mkdtemp` の `PermissionError` が FAIL になる。lease とロックが残らない |
| `…repeated_sequential_verifications_each_take_their_own_lease` | 3 回の順の照合。記述子の数は変わらず、各回の後にロックが取れる |
| `…independent_lock_contention_fails_closed_and_ends_the_lease` | 独立の supervisor がロックを持つ間は FAIL（`SupervisorRecordBusyError`）。lease が残らず、その後の照合が通る |

B の 4 件（実の replay の証拠：supervisor の記録、そのロック、P1 の journal の snapshot）：

- 実効 UID の印字。
- 重なった照合が拒否され、独立のロックが保たれる。
- 照合の間の release が拒否され、journal の snapshot が残る。
- 3 回の順の照合で lease が終わり、記述子が漏れない。

### 1.5 訂正の前と後の結果【実験】

| 実行 | UID 1000 | UID 0 |
|---|---|---|
| A：訂正の前（基準 `3c67fa6` に D87 の試験だけを入れた状態） | **6 failed** / 5 passed（1.49 秒） | **6 failed** / 5 passed（2.86 秒） |
| A：訂正の後（`bdcc674`）、`test_d87_a_lease.py` | 11 passed | 11 passed |
| A：影響範囲（`e6_trust` を使う 10 ファイル）、`bdcc674` | 168 passed（7.95 秒） | 168 passed（7.64 秒） |
| B：訂正の前（基準 `3a46a0e` の一時の worktree に D87 の 2 ファイル） | **8 failed** / 7 passed（2.56 秒） | **8 failed** / 7 passed（2.74 秒） |
| B：訂正の後（`4fa6a68` と B の試験）、D87 の 2 ファイル | 15 passed | 15 passed |
| B：影響範囲（`e6_trust`・`e6_replay` を使う 20 ファイル）、`bcd307a` と同じ木 | 291 passed（28.33 秒） | 291 passed（28.49 秒） |
| B：D80 の元の 2 件（`-k` で個別に） | 2 passed / 34 deselected | 2 passed / 34 deselected |

訂正の前に失敗した試験（両方の UID で同じ集合）：

- A の 6 件：
  - 重なり ×2：`AssertionError: an independent supervisor could take the lock during the first verification`。D86 の結果そのもので、独立のロックが取れた。
  - 再入：FAIL ではなく UNCONFIRMED。
  - release と close：`DID NOT RAISE`。
  - 記述子の参照：拒否の記録が 0 件。
- B の 8 件：上の 6 件と、B の 2 件（実の replay での重なりと release）。重なりは同じく、独立のロックが取れた。

影響範囲の内訳：

- A の影響範囲（10 ファイル）：`test_d70_a_independent`、`test_d72_a_formal`、`test_d76_a_shared`、`test_d81_a_shared`、`test_d83_a_related`、`test_d83_a_shared`、`test_d85_a_diag`、`test_d85_a_inventory`、`test_d85_a_use`、`test_d87_a_lease`。D85・D83・D81 の回帰を含む。
- B の影響範囲は `grep -lE "e6_trust|e6_replay" tests/unit/*.py` の 20 ファイル。D85・D83・D81 の回帰、D80 の 2 件を含むファイル、D87 の 2 ファイルを含む。
- D80 の元の 2 件：`test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic`（`test_d76_b_corrections.py`）と `test_d73_05_the_bundle_comes_from_the_real_replay`（`test_d74_b_lifecycle_formal.py`）。

静的な検査：

- `ruff check`・`ruff format --check`・`mypy`（変更したファイル）は問題なし。
- `lint-imports`：10 kept。
- `tools/secret_scan.py`：index と各コミット。A・B とも 0。

### 1.6 残る制限

1. lease は**一つのプロセスの中**のもの（`threading.Lock` と集合）。別のプロセスの保持者や照合者との排除は、独立のロック（`flock`）で別に保たれる。
2. lease は待たずに拒否する。そのため、同時の照合の要求のうち一つは FAIL `IN_PROGRESS` になる。順番待ちの方針（待ち行列、上限つきの待ち）は定めていない。本番で要るかはオーナーの判断（3.6 の OD-87-9）。
3. lease は、保持者のコードを通る操作だけを止める。同じ実効ユーザーの別のプロセスが、記述子を経ずに `/proc/<pid>/fd` やパスで証拠を変えることは止めない。これは D85 の 9.3 の制限 1 のまま（D87-B を参照）。
4. 利用者の中で長く止まった照合は、lease を持ち続ける。これを止める端から端までの期限は無い（D87-D）。
5. 合成の支援のコードで、製品の部品ではない。本番の部品は D87-C。

### 1.7 オーナーの判断

- D87-A そのものに要る判断はない（指示の範囲の中の実装）。
- 同時の照合の方針（拒否か、上限つきの待ちか）は、本番の設計の判断に入れる（OD-87-9）。

### 1.8 本番の実装への依存

本番の受入の部品（D87-C）の lease は、同じ契約を持たなければならない：

- bundle ごとに一つの lease。
- 取得は記述子の参照の取得より前。
- 解放は unlock の後。
- lease の間の release・close の拒否。
- 待たない拒否か、上限つきの待ち。

### 1.9 E-5 への影響【静的】

なし。製品のコードと supervisor を変えていない。変えたのは試験の支援のコードだけで、E-5 の実行の対象（`893f4e6`）の受入の範囲の外。

### 1.10 コミットと次の推奨

- コミット：A `bdcc674`。B `4fa6a68`（cherry-pick）と `bcd307a`。
- 次の推奨：D87-A への焦点を絞った独立の審査（重なり・release・close・再入の 4 つの場合と、lease の範囲）。

---

## 2. D87-B：本番の脅威のモデル（提案。設計だけ）

### 2.1 確かめた要件

- 指示の 8 つの主体を区別する。
- 権威の所有と、書き込みの権限の境界を分ける。
- 推奨の設計は、信頼されない負荷が、使用の間に照合済みの証拠を変えることを防がなければならない。
- 4 つの選択肢を比べる。
- **ディレクトリの権限、保持した記述子、使用の後のハッシュのどれも、それだけで同じ UID の変更を防ぐとは主張しない。**

### 2.2 主体と信頼【提案】

| 記号 | 主体 | 信頼 | 書けてよいもの | 書けてはならないもの |
|---|---|---|---|---|
| P1 | 信頼されない agent のプロセス | なし（敵対的と仮定） | 自分の作業領域 | 証拠、鍵、ロック、受入の状態 |
| P2 | 道具と sandbox の負荷（Docker の container、道具） | なし | sandbox の中、S-R04 の出力の inbox だけ | 証拠の置き場、supervisor の記録、P1 の journal |
| P3 | 証拠の生産者（Deadline Supervisor の記録・診断の writer、P1 の journal、収集の主体） | 自分の出力の**作成**についてだけ信頼。受入については信頼しない | 自分の生産の置き場（封印まで） | 照合済みの snapshot、他の生産者の出力、受入の状態 |
| P4 | 信頼された照合の権威（起動の部品・保持者・照合者） | 信頼する | 照合済みの snapshot、保持の目録、書き出しの digest | 生産者の置き場の内容（読むだけ） |
| P5 | 受入の利用者（`_accept` とその下の reader） | 信頼するコード。ただし入力は照合済みの snapshot だけ | なし（読むだけ） | snapshot、権威の状態 |
| P6 | 管理の運用者 | 準備と配置について信頼する。証拠の黙った変更については信頼しない | 構成、配置、停止の手順（記録される） | 照合済みの snapshot と書き出しの digest（変えれば検出される） |
| P7 | 侵害された、または権限のない同じ UID のプロセス | なし。**範囲の中の敵** | — | — |
| P8 | host の root、カーネルの侵害 | **範囲の外**。VM の外に保った digest の比較で、事後に検出を試みるだけ | — | — |

守る資産：

- 照合済みの証拠のバイト。
- 保持したロックの排除。
- 鍵：オーナーの anchor、収集の鍵、記録の鍵。
- 判定とその理由。
- 書き出しの digest。

### 2.3 同じ UID についての事実【静的】

同じ実効 UID のプロセスは、ふつう次のことができる。

- 同じ UID の所有のファイルの mode を `chmod` で変え、書く。
- `/proc/<pid>/fd/<n>` を通して、他のプロセスの開いた記述子のファイルを開き直す。
- ptrace が許されていれば、他のプロセスの記憶を読み書きする。

したがって、次のどれも、それだけでは同じ UID の変更を防がない。

- `0400`・`0500` の権限：所有者は mode を戻せる。
- 保持した記述子：パスの差し替えは防ぐが、inode の中身の書き込みは防がない。
- 使用の後のハッシュ：検出だけ。しかも、最後の走査の前に元へ戻された変更は見えない（D85 の 9.3 の制限 2）。

### 2.4 選択肢の比較【提案】

| 選択肢 | 防ぐもの | 防がないもの | 依存と費用 |
|---|---|---|---|
| 1. 別の OS の識別と、所有の管理（P1・P2・P3・P4 を別の UID に。証拠の置き場は P4 の所有で、他は書けない） | P1・P2・P3 による照合済みの証拠の変更。P7 のうち P4 以外の UID のもの | P4 と同じ UID の侵害（P7 の一部）。P8 | UID・グループの設計、生産者から権威への受け渡し（下の 2.5）、運用の手順 |
| 2. 不変の、または封印した照合済みの snapshot | 封印の後の内容の変更。同じ UID でも、封印した memfd には書けない（`F_SEAL_WRITE`・`F_SEAL_SHRINK`・`F_SEAL_GROW`・`F_SEAL_SEAL`）。読み取り専用の mount や fs-verity も候補 | snapshot への参照の差し替え（同じ UID が ptrace で権威の記憶を変える場合）。封印の前の差し替え。P8 | Linux の機能（memfd の封印、または対応したファイルシステム）。記憶の量（memfd）。外部の仕様は未確認（8 章） |
| 3. 記述子による読み取りと分離（`openat`・`O_NOFOLLOW`・ディレクトリの記述子、`SCM_RIGHTS` での受け渡し） | パスの差し替え、シンボリックリンク、置き場の外への誘導 | 同じ inode への書き込み（書ける主体がいる限り） | 製品の reader の入口の追加（D87-C） |
| 4. 組み合わせ | 上の和 | P8。P4 そのものの侵害 | 上の和 |

### 2.5 推奨する設計【提案】：選択肢 4（1＋2＋3、プロセスの強化）

1. **識別**：P1/P2（sandbox の UID）、P3（生産者の UID。supervisor と収集の主体）、P4（権威の UID）、P6（運用者）を分ける。P4 の UID のプロセスは権威だけにする。
2. **受け渡し**：生産者は自分の置き場に書き、封印（記録の head、診断の seal、収集の封印）で終える。権威は記述子で開いて読む（選択肢 3）。
3. **snapshot**：権威は読んだバイトを自分の所有の封印した snapshot（第一候補は memfd の封印。代わりは読み取り専用の置き場）へ写す。**封印の後に**照合する。照合済みの snapshot の digest を保持の目録に書く。
4. **使用**：受入の利用者は、封印した snapshot の記述子だけを読む（パスを読まない）。使用の後の digest の確認は残すが、**防止ではなく検出の層**として扱う。
5. **プロセスの強化**：P4 のプロセスは、他の UID から ptrace できないようにする（例：dumpable を切る、Yama の ptrace の範囲）。core dump を切る。値と仕組みは未確認（8 章）。
6. **範囲の外**：P8 は防がない。書き出しの digest を VM の外に保つこと（W14・環境の準備の計画 5 章）で、事後の検出を試みる。

この設計で、信頼されない負荷（P1・P2）と生産者（P3）は、照合済みの証拠を使用の間に変えられない。理由は二つある。照合済みの snapshot はそれらの UID から書けない（選択肢 1）。封印の後は権威の UID からも内容を書けない（選択肢 2）。

残るのは、P4 の UID の侵害（P7 のうち P4 と同じ UID のもの）と P8 である。

### 2.6 オーナーの判断（正確な項目）

| 記号 | 判断 |
|---|---|
| OD-87-1 | 脅威のモデルの範囲：P7（同じ UID の侵害）を範囲の中にすること、P8 を範囲の外にすること |
| OD-87-2 | OS の識別の配置：UID の数と役割（sandbox・生産者・権威・運用者）、グループ、置き場の所有 |
| OD-87-3 | snapshot の仕組み：memfd の封印、読み取り専用の置き場、fs-verity のどれか。Linux に固有の依存（`/proc`、memfd）を受け入れるか |
| OD-87-4 | プロセスの強化の要件（ptrace の制限、core dump） |
| OD-87-5 | 使用の後の digest の確認を、検出の層として残すこと |

### 2.7 本番の実装への依存

D87-C（記述子の入口と、bytes からの照合）、D87-E（起動の部品の host と UID）、環境の準備の段階 2・3（配置と適格の確認）。

### 2.8 E-5 への影響【静的】

この提案そのものは E-5 を変えない。OD-87-2 で supervisor を別の UID で動かす場合、それは E-5 で受け入れた配置（実行の対象 `893f4e6`）と違う。そのため、E-5 の再度の適格の確認が要るかを、オーナーが決める（OD-87-12）。

### 2.9 コミット

文書のコミットだけ（報告に SHA を書く）。

### 2.10 次の推奨

- OD-87-1〜5 の判断。
- 判断の後、選択肢 2 の仕組みを合成の試験で確かめる（2.11）。

### 2.11 合成の試験の仕様（許可が出たときに先に書く試験）

- **S-B1**：封印した memfd に、同じプロセスの別の書き込み可能な記述子から書くと失敗し、内容が変わらない。`ftruncate` も失敗する。
- **S-B2**：封印の前に変えた内容は、封印の後の照合で FAIL になる。
- **S-B3**：snapshot の digest は、保持の目録の digest と一致したときだけ使われる。
- **S-B4**（環境が要る。合成では UID 1000 と 0 だけで代える）：別の UID のプロセスは、権威の置き場に書けない。

---

## 3. D87-C：本番の記述子の設計（設計だけ。製品のコードは変えない）

### 3.1 確かめた要件

- 照合から使用までの連続した一貫性のための、本番の最小の変更。
- 正確なファイル、interface、呼び出し元、影響する要件を示す。
- 対象：
  - supervisor の記録の reader
  - 診断の reader
  - P1 と snapshot の reader
  - 記述子による所有
  - 照合済みの証拠の消費
  - パスによるロックとの互換
  - ロックの寿命と同時の解放
  - 誤りと後始末
  - 移行と互換
- DR-1・DR-2 との関係、E-5 への影響、合成の試験の仕様。

### 3.2 現状（読んだ範囲）【静的】

| 部品 | 今の入口 | 読み方 |
|---|---|---|
| `src/agent_core_supervisor/record.py` | `acquire_lock(path)`（`_lock`：`lock_path` を `O_RDWR｜O_CREAT｜O_NOFOLLOW` で開き、`flock(LOCK_EX｜LOCK_NB)`）。`SupervisorRecord.inspect(path, key)`（ロックを取って `_read` で記録と head を読み、`_load(data, head_raw)`）。`inspect_locked(path, key)`（ロックを持つ呼び出し元用） | パスで `os.open(O_RDONLY｜O_NOFOLLOW)`、`_check_file`（通常のファイル・所有者・mode）、1 MiB ずつ全体を読む。**全体の大きさの上限なし** |
| `src/agent_core_supervisor/diagnostic.py` | `verify_diagnostic(record_path, key, record_id, scope, …)`（例外を投げず、`DiagnosticVerdict`） | `_load(record_path, key)` が `_read(diag_path(record_path))`（パス、`O_NOFOLLOW`、`_check`：通常・`st_nlink == 1`・所有者・mode）。上限なし |
| `src/agent_core_supervisor/transition.py` | `TransitionLease`（`acquire_lock` で保持し、`inspect_locked` で読む。mutex つき） | パス |
| `src/agent_core/adapters/sqlite_journal.py` | `SqliteJournal.open_read_only(path, clock=…, keys=…)` | SQLite がパスで開く |
| 試験の支援（本番ではない） | `tests/support/e6_evidence.py` の `load_record` は `SupervisorRecord.inspect`、`verify_diagnostic` を呼ぶ。`tests/support/e6_p1_journal.py` は `sqlite3.connect(…?mode=ro)` と `open_read_only(copy)` | D85-B は `/proc/self/fd/<fd>/…` のパスを渡して、製品を変えずに使う |

本番の呼び出し元（`src/` の中）：

- `supervisor.py`：`SupervisorRecord.create`・`open`。書き込み側。
- `transition.py`：`acquire_lock`・`inspect_locked`。
- `__main__.py`：`DiagnosticWriter`。書き込み側。

`verify_diagnostic` と `inspect` は、`src/` の中では照合の側から呼ばれていない。呼ぶのは試験の支援だけ。

### 3.3 提案する最小の変更【提案】

原則：

- **照合を「バイトの検証」と「バイトの取得」に分ける。**
- 既存の `_load(data, head_raw)`（記録）は、すでにバイトを受け取る。
- 照合済みの snapshot（D87-B）のバイトを、同じ検証の関数で調べられれば、パスを読まずに使える。
- 書き込み側、記録の形式、MAC と連鎖の暗号のプロトコルは変えない。

| # | ファイル | 追加する interface（既存は残す） | 目的 |
|---|---|---|---|
| C1 | `record.py` | `SupervisorRecord.verify_bytes(data: bytes, head_raw: bytes, key: bytes) -> tuple[str, list[dict], bool]`（`_load` をそのまま使う。ロックもファイルも触らない） | snapshot のバイトの検証 |
| C2 | `record.py` | `read_at(dir_fd: int, name: str, what: str, *, limit: int) -> bytes`（`openat` に `O_RDONLY｜O_NOFOLLOW｜O_NONBLOCK｜O_CLOEXEC`。`fstat` で通常のファイル・`st_nlink == 1`・所有者・mode。上限を超えたら誤り） | 記述子による取得。FIFO などでブロックしない |
| C3 | `record.py` | `acquire_lock_at(dir_fd: int, record_name: str) -> int`（`openat` で `record_name + ".lock"`。`O_NOFOLLOW`、`flock(LOCK_EX｜LOCK_NB)`。返す前に、開いた lock の `(st_dev, st_ino)` を呼び出し元へ渡せるようにする） | パスのロックとの互換 |
| C4 | `diagnostic.py` | `verify_diagnostic_bytes(diag: bytes, head: bytes, key, record_id, scope, *, required, approved_empty, run_id) -> DiagnosticVerdict`（今の `_verify` を、`_read` と分ける） | snapshot のバイトの検証。DR-2 |
| C5 | `sqlite_journal.py` | `SqliteJournal.open_verified_bytes(data: bytes, *, clock, keys=None)`（`sqlite3.Connection.deserialize` で記憶の中の DB に読み、`open_read_only` と同じ検証をする。書く method は拒否） | P1 の snapshot をパスなしで使う |
| C6 | 新しい部品（例：`src/agent_core_evaluation/verified_evidence.py`。置き場はオーナーの判断） | `VerifiedEvidence`：権威が封印した snapshot の記述子と digest を持つ。`acquire`・`use`・`release` は D87-A の lease と同じ契約 | 照合済みの証拠の消費の唯一の入口 |

**パスのロックとの互換**：

- `flock` は inode に付き、OFD ごとに保持される。`acquire_lock_at` で開いた lock と `acquire_lock(path)` で開いた lock は、同じ inode なら互いに排除する。
- 権威は `acquire_lock_at` の inode が保持の目録の lock の inode と同じことを確かめる。
- 外部の supervisor は今のまま `acquire_lock(path)` を使える。

**ロックの寿命と同時の解放**：

- 権威は bundle ごとに一つの OFD を持つ。その上に D87-A の lease を置く。
- lease の間は release・close を拒否する。unlock は lease の中の最後の操作。

**誤りと後始末**：

- C2 と C3 は、失敗のときに開いた記述子を閉じてから誤りを投げる。
- C6 は、例外のときも snapshot の記述子とロックを解放する。解放の失敗は注記（`add_note`）で元の例外に付ける。
- 例外を握りつぶさない。上限での失敗は D87-D の型のある理由。

**移行と互換**：

- 既存の `inspect`・`inspect_locked`・`acquire_lock`・`verify_diagnostic`・`open_read_only` は残し、意味を変えない。`TransitionLease` は変えない。
- 新しい入口は追加だけ。
- 試験の支援（`e6_trust`・`e6_evidence`・`e6_p1_journal`）は、許可が出た後に新しい入口へ移す。古い入口の試験は残す。

### 3.4 DR-1・DR-2 との関係【静的】

- **DR-1**（照合から使用までの一貫性）：
  - C1・C4・C5 で、利用者は照合済みの snapshot のバイトだけを検証して使う。
  - C6 と D87-B の封印で、使用の間の変更を防ぐ。
  - D85-B の合成の境界（`/proc/self/fd` の私的な複製）は、本番の C6 に置き換わる。
  - DR-1 の正式な解決は、C1〜C6 の実装と、D87-B の判断、独立の審査の後。今は未解決。
- **DR-2**（DIAG-01 の再配置）：
  - C4 で、診断の検証はパスの再配置に依らなくなる。照合済みのバイトとその識別（record_id・scope）だけで決まる。
  - D85-C の拒否（保持した記録を読まない diagnostic source）は、C6 の中で「snapshot の外の source は無い」という構造で保たれる。
  - 正式には未解決のまま。

### 3.5 残る制限

- C5 は SQLite の deserialize の機能に依る。この session では、Python 3.12.3 の `sqlite3.Connection.deserialize` が**属性として存在する**ことだけを確かめた。SQLite 3.45.1。振る舞いは試していない。
- C2 の `O_NONBLOCK` は FIFO の open での待ちを避ける。NFS などのネットワークのファイルシステムでの `read` の待ちは避けない（D87-D）。
- 同じ UID の侵害への防止は、C だけでは成り立たない（D87-B）。

### 3.6 オーナーの判断

| 記号 | 判断 |
|---|---|
| OD-87-6 | 製品のコードの変更 C1〜C6 の許可（範囲と順番） |
| OD-87-7 | C6 の部品の置き場（パッケージ）と、import-linter の契約の追加 |
| OD-87-8 | C5 の SQLite の deserialize への依存を受け入れるか。代わりは、memfd の `/proc/self/fd` のパスと `immutable=1` |
| OD-87-9 | 同時の照合の方針（拒否か、上限つきの待ちか） |

### 3.7 本番の実装への依存

- D87-B の OD-87-1〜3（snapshot の仕組み）。
- D87-D（C2 の上限と予算の受け渡し）。

### 3.8 E-5 への影響【静的】

- C1〜C4 は `agent_core_supervisor` に入口を加える。E-5 は実行の対象 `893f4e6` で受け入れられた（OWNER_DECISIONS の D53）。
- その後、`record.py`・`diagnostic.py` などはすでに変わっている（`893f4e6..HEAD` で supervisor の 5 ファイル）。
- C1〜C4 は読む側の追加だけで、supervisor の書き込みと停止の経路（E-5 の 41 の対象）を変えない。
- それでも、受け入れた結果は `893f4e6` に結び付いている。変更の後のコードに E-5 の結果を広げるかどうかは、オーナーが決める（OD-87-12）。
- 推奨：変更した reader の焦点を絞った合成の回帰と、E-5 の対象の経路が変わっていないことの静的な差分の確認を、判断の材料にする。

### 3.9 コミット

文書のコミットだけ。

### 3.10 次の推奨と、合成の試験の仕様

次の推奨の実装パッケージ：**C1＋C4（バイトの検証の入口）**。

- 書き込み・ロック・ファイルに触れない純粋な関数で、E-5 の経路への影響が最も小さい。
- これで試験の支援の利用者を、パスの再配置からバイトの検証へ移せる。
- 許可の後に実装する。

合成の試験の仕様（許可が出たときに先に書く）：

- **S-C1**：`verify_bytes` の結果は、同じバイトの `inspect` の結果と同じ。MAC・連鎖・head の改変は、`inspect` と同じ誤りになる。
- **S-C2**：`read_at` は、シンボリックリンク・FIFO・ソケット・デバイス・ハードリンク（`st_nlink > 1`）・他の所有者・group や others が読める mode を、ブロックせずに拒否する（D83 のハードアラームの下）。上限を超える大きさは型のある誤り。
- **S-C3**：`acquire_lock_at` と `acquire_lock(path)` は、両方向に排除する。パスの lock が差し替えられた場合は、inode の不一致で拒否する。
- **S-C4**：`verify_diagnostic_bytes` の結果は、同じバイトの `verify_diagnostic` と同じ。別の記録の diagnostic、scope の違い、必須の観測の欠けは、完全ではない。
- **S-C5**：`open_verified_bytes` は、`open_read_only` と同じ検証の結果を返す。書く method は拒否する。壊れたバイトは拒否する。パスに触れない。
- **S-C6**：`VerifiedEvidence` は、D87-A の 11 件と同じ場合（重なり・再入・release・close・例外・作成の途中の失敗・繰り返し・独立の競合）を満たす。UID 1000 と 0 で、記述子・ロック・snapshot が残らない。

---

## 4. D87-D：照合の全体の予算の設計（設計だけ。数値の本番の閾値は置かない）

### 4.1 確かめた要件

対象：

- 読みと書きの合計のバイト
- ディレクトリの列挙
- 項目の数と走査の深さ
- 繰り返しの走査
- 承認した入力の読み取り
- ハッシュと私的な複製の作成
- 私的な複製のディスクの容量
- 端から端までの期限
- 後始末の時間と資源の予約

あわせて、次も示す。

- アプリケーションの数え上げがあってもブロックしうる操作。
- 使い果たしたときの閉じた側への失敗と、部分的な照合が受入にならないための方法。
- 本番の閾値の測り方と承認の方法。

### 4.2 今の合成の上限【静的】（**どれも承認された本番の閾値ではない**）

| 定数 | 値 | 場所 | 性質 |
|---|---|---|---|
| `MAX_RETAINED_FILE` | 256 MiB | `e6_trust.py` | ファイルごと |
| `MAX_RETAINED_ENTRIES` | 4096 | `e6_trust.py` | bundle の項目数 |
| `MAX_RETAINED_DEPTH` | 32 | `e6_trust.py` | 深さ |
| `MAX_GRANTED_INPUT` | 16 MiB | `e6_trust.py` | 入力ごと |
| `MAX_SNAPSHOT_BYTES` | 64 MiB | `e6_p1_journal.py` | 合成の局所の上限 |
| `MAX_SNAPSHOT_DEPTH` | 8 | `e6_p1_journal.py` | — |
| D83 `bounded()` | 10 秒 | 試験だけ | 試験のハードアラーム |

製品の `record._read`・`diagnostic._read` には、大きさの上限がない（3.2）。合計のバイト、端から端までの期限、ディスクの上限はない。

### 4.3 提案する設計【提案】

`VerificationBudget` を、照合の 1 回（D87-A の lease の 1 回）の始めに作り、すべての段に渡す。

- **時計**：`time.monotonic_ns()` の期限 `deadline`。そこから後始末の予約 `cleanup_reserve` を先に引いた `work_deadline`。
- **数え上げ**：
  - 読みのバイト（保持の走査・入力・使用の後の走査を別に数え、合計もとる）
  - 書きのバイト（複製）
  - ハッシュのバイト
  - 項目の数、ディレクトリごとの項目の数、深さ
  - 走査の回数
  - 複製のディスクの使用量
- **差し引きの点**：
  - 各 chunk の読み・書き（今の 1 MiB の単位）
  - 各 `scandir` の項目
  - 各ディレクトリへの入り
  - 各段の始め
- **超えたとき**：型のある理由で、閉じた側に失敗する。
  - 例：`budget exhausted: read bytes`、`budget exhausted: deadline`
  - 部分の結果は判定に使わない。判定は FAIL で、理由に段と量を書く。
- **部分の照合を受入にしないための仕組み**：
  - 判定を作れるのは、全段が完了の印を返したときだけ。
  - `_accept` に渡す証拠の型に「全走査が完了した」ことを示す値を持たせ、その値が無ければ受入の関数が拒否する。
  - 例外も予算の失敗も、この値を作らない。
- **ディスク**：
  - 複製の前に、置き場の空き（`os.statvfs`）が、保持の目録の合計の大きさ＋余裕を満たすことを確かめる。
  - 書く途中の `ENOSPC` も、型のある失敗にする。
  - 封印した memfd を使うなら、記憶の上限（cgroup の `memory.max`）を同じ予算に入れる。
- **繰り返し**：
  - bundle ごとの受入の回数の上限と、同時の照合の数（D87-A では bundle ごとに 1）を数える。
  - 権威の全体の同時の数は、別の上限にする。
- **後始末の予約**：
  - `cleanup_reserve` の中で、複製の削除・記述子の close・unlock をする。
  - 超えたときは、残ったもの（パス・記述子の番号）を理由と記録に書く。予算の失敗と後始末の失敗の両方を報告する。

### 4.4 数え上げがあってもブロックしうる操作【静的】

| 操作 | 待つ場合 | 提案する対処 |
|---|---|---|
| `open` | FIFO（書き手がいない）、デバイス、ネットワークのファイルシステム、自動 mount | `O_NONBLOCK`・`O_NOFOLLOW`・`O_NOCTTY`。開いた後に `fstat` で種類を確かめる。ネットワークのファイルシステムを置き場に使わない（構成の要件） |
| `read` | NFS・FUSE の応答の待ち、壊れたディスク | 置き場をローカルのファイルシステムに限る。照合を子プロセスに置き、外から期限で止める（下の注） |
| `fsync` | ストレージの遅れ | 期限の外に出さない。子プロセスでの実行と外からの停止 |
| `flock` | `LOCK_NB` なしの場合 | いつも `LOCK_NB`（今もそう） |
| `rmtree`・`unlink` | 大きな木、ストレージの遅れ | 目録の項目の数で上限。予約の時間で区切る |
| `/proc` の読み | プロセスの状態（D状態）で待つことがある | 使う場所を限る（`/proc/self/fd` の解決だけ） |
| ディスクが一杯のときの `write` | `ENOSPC` は待たないが、遅いストレージでは待つ | 事前の `statvfs`。子プロセスと外からの期限 |
| SQLite の読み | ロック（`busy`）、大きな DB、`deserialize` の大きさ | 読む前に大きさの上限。busy の timeout を 0。読み取り専用 |
| `hashlib` のハッシュ | CPU の時間（待ちではないが長い） | chunk ごとに期限を確かめる |

注：

- アプリケーションの数え上げは、一つの system call の中の待ちを止められない。
- SIGALRM は主 thread だけで働き、system call によっては戻らない。
- そのため、本番の端から端までの期限は、**照合を別のプロセスに置き、権威が外から期限で止める（SIGKILL）** ことで守ることを提案する。
- 止めた照合は FAIL として扱う。残ったもの（複製の置き場）は、権威が後で消す。

### 4.5 本番の閾値の測り方と承認【提案】

- 値は、承認された実環境での**事前に登録した測定**から決める。合成の fixture の値は使わない。
  - 証拠の大きさ・項目の数・深さ・ファイルの数の分布と、上位の分位。
  - 照合の段ごとの時間。
- 端から端までの期限は、supervisor の期限と評価の全体の時間の予算（D64-04 の時間の予算の整合）に従わせる。
- 次はオーナーが決める（OD-87-10）。
  - 余裕の倍率
  - 上限で失敗したときの扱い（再試行しない・人の判断に回す）
  - ディスクの余裕
  - 後始末の予約
- 各上限について、上限で失敗する場合と後始末を、合成の試験で確かめる。実環境での測定は、承認の後に別にする。
- **この文書は、数値の本番の閾値を置かない。** 合成の試験で値を使うときは、「未承認の合成の値」と書く。

### 4.6 残る制限

- 予算の部品は実装していない（設計だけ）。
- 4.4 の対処の一部（子プロセスでの照合、置き場のファイルシステムの制限）は、環境と配置に依る。

### 4.7 オーナーの判断

| 記号 | 判断 |
|---|---|
| OD-87-10 | 予算の値の決め方（測定の事前の登録、分位、余裕の倍率、失敗の扱い、後始末の予約） |
| OD-87-11 | 照合を別のプロセスに置き、外から期限で止める構成を採るか |

### 4.8 本番の実装への依存

- D87-C の C2（上限つきの読み）と C6（予算の受け渡し）。
- 環境の準備の段階 3（適格の確認）での測定。

### 4.9 E-5 への影響【静的】

なし（受入の側の設計だけ）。C2 の上限が supervisor の reader に入るときは、3.8 のとおり。

### 4.10 次の推奨と、合成の試験の仕様

次の推奨：予算の部品を、合成の支援の中で試験から作る（許可が要る）。

合成の試験の仕様（値は**未承認の合成の値**）：

- **S-D1**：合計の読みのバイトの上限を、ファイルごとの上限より小さくする。複数のファイルの合計で超えると FAIL（`budget exhausted: read bytes`）。複製・記述子・ロックが残らない。
- **S-D2**：項目の数・深さ・ディレクトリごとの項目の数の、それぞれの上限での FAIL。
- **S-D3**：期限：注入した時計で、段の途中で期限を過ぎると FAIL。部分の結果は `_accept` に渡らない（`_accept` の呼び出しが 0 回）。
- **S-D4**：後始末の予約：注入した遅い `rmtree` で予約を超えると、予算の失敗と後始末の失敗の両方を報告し、残ったパスを書く。
- **S-D5**：ディスク：注入した `statvfs` の空きの不足で、複製の前に FAIL。書く途中の `ENOSPC` の注入で FAIL。部分の複製が残らない。
- **S-D6**：繰り返し：bundle ごとの受入の回数の上限を超えると FAIL。
- **S-D7**：完了の印の無い証拠を、受入の関数が拒否する。

---

## 5. D87-E：実の launcher の統合の計画（計画だけ。配置・用意・運用はしない。E-5・E-6 は実行しない）

### 5.1 確かめた要件

- 既存の launcher と環境の準備の設計を、必要な範囲で読む。
- 次を示す：
  - 要る interface
  - 依存の順
  - 環境の前提
  - 信頼の境界
  - 失敗の扱い
  - 要る合成の適格の確認
  - 要る実環境の適格の確認

読んだもの（設計の参照 `39d929f`）：

- `docs/reviews/PARALLEL_INFRASTRUCTURE_DEVELOPMENT.md` の W14〜W17。
- `docs/e6/ENVIRONMENT_PREPARATION_PLAN.md` の 1・5・6 章。

あわせて、B の `tests/support/e6_trust.py` の `SyntheticLauncher` も読んだ。

### 5.2 今あるもの【静的】

| 部品 | 場所 | 状態 |
|---|---|---|
| 合成の起動の部品（承認の検証、入力の一度の上限つきの読み、実行ごとの収集の鍵、書き出しの digest の一度の保持） | 設計の参照の `tests/support/e6_launcher.py`（W14） | 試作。同じプロセスの契約で、隔離ではない |
| 収集の主体と権威の分離（子プロセス、64 KiB の frame、封印） | `e6_collector_process.py`・`e6_separation.py`（W15） | 試作。同じ UID で、OS の隔離を主張しない |
| 実の adapter の環境に依らない部品 | `e6_real_adapters.py`（W16） | 環境の源が無い |
| 環境の準備の雛形と段階の関門 | `deploy/e6/preparation.example.json`・`e6_preparation.py`（W17） | 雛形だけ |
| 保持者・照合・受入（D81〜D87-A） | A・B の `e6_trust.py` | 合成。lease は D87-A |
| 実の入口 | `real_launcher()` | `E6_NO_TRUSTED_LAUNCHER`（到達できない） |

### 5.3 要る interface【提案】

| # | interface | 責任 | 主体（D87-B） |
|---|---|---|---|
| E1 | `OwnerAnchorClient` | VM の外のオーナーの anchor の公開の材料を取り、取り消しの一覧を照合する | P4 |
| E2 | `TrustedLauncher.launch(authorization) -> LaunchSession` | W14 の順の検証。入力を一度、記述子で上限つきに読み、封印した snapshot にする | P4 |
| E3 | `CollectorChannel` | 収集の鍵の配送（実行ごと）、frame の上限、封印、中断の不完全（W15） | P4↔P3 |
| E4 | `EvidenceIntake` | 生産者の置き場から記述子で読み、封印した snapshot にする（D87-B 2.5、D87-C C2・C3） | P4 |
| E5 | `VerificationAuthority.verify(bundle, budget) -> Verdict` | D87-A の lease、D87-D の予算、D87-C の C1・C4・C5・C6 | P4 |
| E6 | `ExportRetention` | 書き出しの digest の一度の保持と、VM の外への写し | P4 |
| E7 | `EmergencyStop`・`Cleanup` | 外部の緊急の停止と、検証された後始末（W16） | P6 の環境 |

### 5.4 依存の順【提案】

1. D87-B の判断（OD-87-1〜5）。
2. D87-C の C1・C4 → C2・C3 → C5 → C6（各段で合成の試験を先に書く）。
3. D87-D の予算の部品（合成）。
4. E2・E4・E5 の合成の統合（同じ host。UID の分離は代わりの試験）。
5. 環境の準備の段階 1（準備の文書。オーナーの承認）。
6. 段階 2（配置。オーナーの承認）。
7. 段階 3（適格の確認。PF-01〜PF-15 と、本番の閾値の測定。オーナーの承認）。
8. 段階 4（正式な E-6。実行ごとのオーナーの承認）。

どの段も、前の段の完了と承認の参照が無ければ始めない（`stage_blockers`）。

### 5.5 環境の前提【提案。未確認を含む】

- Linux で、cgroup v2・systemd・Docker が使えること。
- memfd の封印、または代わりの snapshot の仕組み（OD-87-3）が使えること。
- 証拠の置き場がローカルのファイルシステムであること。
- 別の UID の作成（OD-87-2）。
- ptrace の制限（OD-87-4）。
- VM の外の保管と anchor の配送（環境の準備の計画 6 章の未確認の項目）。

### 5.6 信頼の境界【提案】

D87-B の 2.2・2.5 のとおり。

- P4（権威）だけが、anchor の検証の材料、収集の鍵の片方、保持の目録、照合済みの snapshot を持つ。
- P3（生産者）は、自分の出力を封印して渡すだけ。
- P1・P2 は、鍵も証拠の置き場も持たない。
- 起動の部品の host、anchor と収集の鍵の配送の手段は、オーナーの判断（OD-87-13）。

### 5.7 失敗の扱い【提案】

- どの段の失敗も、閉じた側（FAIL か UNCONFIRMED）。部分の結果を受入にしない（D87-D の完了の印）。
- 承認の欠け・不正・期限切れ・取り消し・再使用は、起動の前に拒否する（W14）。
- 収集の中断は、封印の無い不完全として扱う（W15）。
- 予算の失敗、ロックの競合、lease の競合は、型のある理由の FAIL にする。後始末の失敗は、残ったものを記録する。
- 外部の緊急の停止が応答しないときは、結果不明として扱い、受入にしない。

### 5.8 要る合成の適格の確認【提案】

- D87-A の 11＋4 件、D85・D83・D81 の回帰、D80 の 2 件。
- S-B1〜S-B4、S-C1〜S-C6、S-D1〜S-D7（UID 1000 と 0）。
- W14〜W17 の試験（取り込みはオーナーの判断）。

### 5.9 要る実環境の適格の確認【提案】

段階 3 で、承認の後に行う：

- PF-01〜PF-15。
- 別の UID の書き込みの拒否（S-B4 の実環境の版）。
- snapshot の封印の振る舞い。
- 予算の測定（D87-D 4.5）。
- 外部の緊急の停止の試験。
- VM の外の保管への写し。

この session では、どれも実行していない。

### 5.10 オーナーの判断・E-5 への影響・コミット・次の推奨

- オーナーの判断：
  - OD-87-13：起動の部品の host、anchor と収集の鍵の配送と保管の手段。
  - OD-87-14：W13〜W17 の試作の A・B への取り込み。
  - 環境の段階 1〜4 の各承認。
- E-5 への影響【静的】：計画だけで、影響なし。実の launcher が supervisor の配置（UID）を変えるときは OD-87-12。
- コミット：文書のコミットだけ。
- 次の推奨：D87-C の C1＋C4 の許可の後、その合成の統合（5.4 の 2）。

---

## 6. オーナーの判断の一覧（この文書の提案。承認ではない）

| 記号 | 内容 | 章 |
|---|---|---|
| OD-87-1 | 脅威のモデルの範囲（P7 は中、P8 は外） | 2.6 |
| OD-87-2 | OS の識別の配置 | 2.6 |
| OD-87-3 | snapshot の仕組みと、Linux に固有の依存 | 2.6 |
| OD-87-4 | プロセスの強化 | 2.6 |
| OD-87-5 | 使用の後の digest の確認を、検出の層として残す | 2.6 |
| OD-87-6 | 製品のコードの変更 C1〜C6 の許可 | 3.6 |
| OD-87-7 | C6 の置き場と import-linter の契約 | 3.6 |
| OD-87-8 | SQLite の deserialize への依存 | 3.6 |
| OD-87-9 | 同時の照合の方針 | 1.7・3.6 |
| OD-87-10 | 予算の値の決め方 | 4.7 |
| OD-87-11 | 照合を別のプロセスに置く構成 | 4.7 |
| OD-87-12 | 製品の reader の変更と配置の変更の後の、E-5 の結果の扱い（再度の適格の確認の要否） | 2.8・3.8 |
| OD-87-13 | 起動の部品の host、鍵の配送と保管 | 5.10 |
| OD-87-14 | W13〜W17 の試作の取り込み | 5.10 |

---

## 7. 試験の環境・命令・時間の上限・後始末

### 7.1 環境

- Python 3.12.3（各 worktree の `.venv`、`uv.lock` で固定、`uv run --offline`）。Linux 6.18.44。
- `uv.lock` で固定した版：pytest 9.2.0、ruff 0.17.6、mypy 1.20.2、import-linter 2.17。Python の `sqlite3` の SQLite は 3.45.1。
- マーカー：`-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。
- 実効 UID を印字して確かめた。
  - UID 1000：`SESSION euid=1000 uid=1000 egid=1000`（`setpriv`、venv の python）
  - UID 0：`SESSION euid=0 uid=0 egid=0`

### 7.2 実際の命令

session の scratchpad の 2 つのスクリプトを使った。ファイルだけを受け付ける。試験の選択は `-- -k "…"`。

- UID 1000：
  `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=/usr/bin:/bin HOME=/tmp/d81-nonroot PYTHONPATH=/tmp/d81-nonroot <worktree>/.venv/bin/python -B -m pytest -q -s -p no:cacheprovider -p euidplug -m "<上のマーカー>" -W error::ResourceWarning <選んだファイル>`
- UID 0：
  `PYTHONPATH=/tmp/d81-nonroot uv run --offline python -B -m pytest -q -s -p no:cacheprovider -p euidplug -m "<上のマーカー>" -W error::ResourceWarning <選んだファイル>`
- `euidplug` は、session と各試験の実効 UID を印字する小さな pytest のプラグイン。
- 訂正の前の B の結果は、基準 `3a46a0e` の一時の worktree に D87 の 2 ファイルを置いて得た。
  - **環境の準備の問題と、その解決**：
    - 新しい一時の worktree には `.venv` が無い。そのため、UID 1000 のスクリプト（`<worktree>/.venv/bin/python` を直接使う）が、最初は試験の前に失敗した。
    - 試験の結果ではないので、訂正の前の結果には数えていない。
    - 解決として、先に UID 0 のスクリプトを実行した。`uv run --offline` が `uv.lock` から `.venv` を作る。その後に UID 1000 のスクリプトを実行した。
    - 上の訂正の前の B の結果（8 failed / 7 passed）は、どちらもこの後の実行の結果。
  - 実行の後、`git worktree remove` と `prune` で消した。

### 7.3 時間の上限

**外側（`timeout`）**：

| 対象 | 上限 |
|---|---|
| 単独のファイルと小さな選択 | 300 秒 |
| A の影響範囲 | 900 秒 |
| B の影響範囲 | 1500 秒 |

どれも上限に達していない。A は約 8 秒、B は約 28 秒。

**試験の中**：

- ブロックしうる呼び出しは、D83 のハードアラーム（`bounded()`、SIGALRM、10 秒）の下で動かした。
- event の待ちと worker の `join` は、`LIMIT = 10.0` 秒で区切った。
- sleep は使っていない。

**範囲**：選んだファイルだけを実行した。リポジトリ全体やディレクトリ全体の実行、資源を使い果たす実験はしていない。

### 7.4 後始末の結果【実験】

試験の中で次を確かめた：

- 記述子の数が元に戻ること。
- 独立のロックが照合の後に取れること。
- lease が残らないこと（次の照合が通る）。
- 保持者の `_locks`・`_dirs` が、release の後に空であること。
- `ResourceWarning` は誤りとして扱い、出なかった。

全実行の後：

- 既定の一時ディレクトリに `e6-accept-*` は 0 件。
- 一時の worktree は消して prune した。
- 各試験の `tmp_path` の下のファイルは、pytest の既定の basetemp（`/tmp/pytest-of-<user>/`）に、pytest 自身の保持の決まりのとおり残る。

### 7.5 静的な検査【実験】

- `ruff check`・`ruff format --check`・`mypy`（変更したファイル）：A・B とも問題なし。
- `lint-imports`：10 kept。
- `tools/secret_scan.py`：index と各コミット。0。

---

## 8. 未確認の外部の仕様（推測しない）

- memfd の封印（`F_SEAL_WRITE`・`F_SEAL_SHRINK`・`F_SEAL_GROW`・`F_SEAL_SEAL`）の、対象のカーネルでの正確な振る舞い。共有の書き込み可能な mmap がある場合の `F_SEAL_WRITE` の失敗の条件も含む。
  - この session では、Python の `os.memfd_create` と `fcntl.F_ADD_SEALS` などの定数が**存在する**ことだけを確かめた。振る舞いは試していない。
- fs-verity・読み取り専用の bind mount の、対象の環境での可用性。
- Yama の ptrace の範囲と `PR_SET_DUMPABLE` の、対象の環境での既定値と効き方。
- SQLite の `deserialize` の、対象の環境の SQLite での可用性と上限。
  - この session では、Python 3.12.3 の `sqlite3.Connection.deserialize` の存在と、SQLite 3.45.1 だけを確かめた。
- ネットワークのファイルシステムでの `open`・`read` の待ちの振る舞い。
- 環境の準備の計画 6 章の項目：
  - 提供者・地域・価格
  - カーネルの版
  - 外部の緊急の停止の手段
  - 保管先
  - 起動の部品の host と鍵の配送

## 9. 明示の開示（D87 の preservation の許可の項目）

1. lease は**プロセスの中だけ**のもの（`threading.Lock` と集合）。別のプロセスとの排除は flock だけに依る。
2. 重なった照合は、**待たずに拒否**する（FAIL `IN_PROGRESS`）。
3. 照合の間の release は拒否する（`BundleInUseError`）。進行中の bundle は何も変わらない。
4. 照合の間の close は、**進行中でない他の bundle を先に解放してから**、進行中の bundle を拒否する。
5. 同じ実効 UID の敵対的な変更は、確立した保護の**外**にある。
6. 端から端までの照合の期限は**実装していない**。
7. 本番の記述子の入口（D87-C の C1〜C6）と、封印した snapshot（D87-B）は**提案**である。
   - 別の UID による所有、memfd の封印、記述子による本番の reader は、どれも**実装していない**。
8. 照合の全体の予算（D87-D）は**実装していない**。
9. OD-87-1〜14 の **14 項目は、すべて未承認**である。
10. 過去の E-5 の受入は、受け入れた実行とその証拠に限られる（OWNER_DECISIONS の D53）。
    - 実行の対象 `893f4e64195df7d731fd60db331ed09986e9f721`、run `46296763971`、artifact `15323849764`。
    - それ以後のコードや、提案した変更には及ばない。
11. 本番の資格と実の launcher は**未完了**である。
12. DR-1・DR-2 は、**正式には解決していない**。

## 10. 状態

- **DR-1・DR-2**：正式には未解決のまま。D87-A は D86 の MEDIUM（DR-1 の合成の境界の同時性の欠け）への合成の訂正で、独立の審査の前。
- **HT-SQL-1**：別に追跡する。
- **実の launcher と本番の資格**：未完了。
- **E-5**：受入済みのまま。
- **SG-1**：未受入のまま。
- **Phase 2**：9/15 のまま。
- **E-6**：未受入のまま。
- **push・merge**：していない。CI、基盤の配置、実環境での実行、有料の API、holdout への接触はしていない。
