# D93：証拠の部品の訂正と、隔離した C5（SQLite の snapshot の消費）

> 文書の状態：**DRAFT**（独立の審査の前）　作成：2026-12-04　指示：D93
>
> - **D93-A**（D92-01、MEDIUM）：C4 の母集団を、上限つきの一つの snapshot として取得し、検査と判定に同じものを使う。
> - **D93-B**（D92-02、MEDIUM）：C3 は `RecordLock` を作り終えるまで記述子を所有し、作る途中の失敗でロックを解放する。
> - **D93-C**（D92-03、LOW）：解放した `RecordLock` に入ることを拒否し、`verify_named` を解放と線形化する。
> - **D93-D**（D92-04、LOW）：C2 の `close` の失敗を誤りの契約に従わせる。
> - **D93-E（C5）**：`SqliteJournal.open_verified_bytes` を隔離して追加した（`sqlite_journal.py` に追加だけ）。
> - **D93-F**：C6 の設計と試験の仕様（文書だけ。実装していない）。
> - D91 の文書の三つの誤りの訂正（9 節）。
> - 許可：OD-87-6（D92 の四つの訂正、D91 の文書の訂正、追加だけの隔離した C5、直接の合成と互換の試験、C6 の設計と試験の仕様だけ）、OD-87-8（SQLite の deserialize による専用の読むだけの消費の界面を、隔離して評価し実装すること。本番の snapshot の取得、DB の権威、配置は承認されていない）、OD-87-12（E-5 の受入を保ち、範囲を絞った互換と影響の評価だけ。E-5 は実行しない。受入を広げない）、OD-87-9（C3 の待たない競合だけ）。**ほかの判断は承認されていない。** 本番の脅威の境界、UID、プロセスの隔離、全体の閾値、launcher の統合、運用の権威は未承認。
> - **変えていないもの**：書き込み側、supervisor の実行、`transition.py`、記録・キーの形式、暗号、依存関係、CI、gate。C6、memfd の統合、本番の権威、外部の worker は実装していない。C2〜C5 は運用の利用者に接続していない。
> - **宣言しないもの**：本番の安全の完成、DR-1・DR-2 の解決、独立の受入、E-6 の受入、SG-1 の合格。

記号：【実験】はこの session で実行して確かめたこと、【静的】はコードを読んで確かめたこと、【提案】は未承認の案。

## 0. 起点（凍結した基準）とコミット

| 項目 | SHA |
|---|---|
| A の基準（`impl/phase-2-evaluation`） | `3cb851860a5ead5eea3fb19279bb03af96fa6a62` |
| B の基準（`dev/weekend-e6-development`） | `22db675e18dc42d3fa2ff370da64fda257bb1209` |
| main | `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c`（変えていない） |
| 設計の参照 | `39d929f7906b9afecfac653718cd5003ff2886f4`（変えていない） |

作業の前に、三つの remote の head が上の SHA と一致することを確かめた【実験】。

| 包 | A のコミット | B のコミット（`cherry-pick -x`、patch-id は A と一致【実験】） |
|---|---|---|
| D93-A | `241141ffca7f70741b677733afc74e80d577999b` | `98d160feca82fbddceadb66b6b72a322ea9e381d` |
| D93-B | `260642929f481041e09409ef60e020a3c0157940` | `24bac607c5f528e44fc8c4cc2f006ba6722e5366` |
| D93-C | `7e10398a4a09a70be9ff00908361ebbeed9e96f4` | `317c7fa999c5d15b1eea098af27388761e270985` |
| D93-D | `3e050d05705dac13025c35a648a3a7992836d168` | `9a86ed63ac4f9655254062c123a9f8c9ae07a331` |
| D93-E（C5） | `531e55737267e40e00da59547886920398fd59a6` | `e835cbb62e064d1cae107de3fb647a9629580094` |

この文書、D91 の文書の訂正、`docs/STATUS.md` は各枝の最後の文書のコミットに入る（その SHA は報告に書く）。この文書と D91 の文書は A と B で同じバイト列である。STATUS は枝ごとに違う。

## 1. D92 の四つの指摘：静的から動的な再現へ

D92 の四つの指摘はコードを読んだ**静的な**指摘だった。D93 では、訂正の前に、それぞれを決定的な小さい再現（注入または決まった点での介入）にした。下の「前」は訂正の前のコードでの結果、「後」は訂正の後の結果で、UID 1000 と UID 0 で同じだった【実験】。

| 指摘 | 再現の方法 | 前 | 後 |
|---|---|---|---|
| D92-01（MEDIUM） | 引数の検査が返った直後に、呼び出し元の `list` を変える（別のスレッドが走りうる点） | 3 failed / 7 passed（判定が上限 1 に対して 2 件を受けた。縮小と置き換えも検査と違うものを判定した） | 10 passed |
| D92-02（MEDIUM） | `flock` の後、`RecordLock` を作り終えた直後に失敗を注入（`Exception` と `BaseException`）、`threading.Lock()` の確保の失敗 | 5 failed ＋ teardown の 5 errors / 2 passed（失敗の後もロックが保持され、記述子が漏れた） | 7 passed |
| D92-03（LOW） | 解放した後に入る。`verify_named` の項目の検索の途中で解放する（同じスレッド、または事象で止めた二つのスレッド） | 3 failed / 4 passed（解放した handle に入れた。検索の途中の解放でも `verify_named` が成功した） | 7 passed |
| D92-04（LOW） | 模擬の `os` で `close` を EIO にする（記述子を実際に閉じてから誤りを返す場合と、閉じない場合） | 6 failed / 2 passed（生の `OSError` が出た。取得の誤りが `close` の誤りに置き換わった） | 8 passed |

D93-A の並行の性質の試験（書き手のスレッドが母集団を増減する中で 300 回照合する）は、訂正の前にも通った。これは再現ではなく、回帰の見張りである（交互の実行は決定的でない）。再現は決定的な介入の三つの試験である。

## 2. D93-A（D92-01）：C4 の母集団の上限つきの snapshot

### 2.1 欠陥【実験で再現】

`verify_diagnostic_bytes` は、引数の検査で `len(required) <= max_required` を確かめ、後で別に `tuple(required)` を作っていた。二つの操作の間に呼び出し元の `list` が大きくなると、上限を超える母集団が判定に使われた。検査した要素と判定する要素も同じとは限らなかった。

### 2.2 契約

- `required` は `None`、正確な `list`、正確な `tuple` のどれか（D91-C のまま）。
- 取得は**引数の検査の中の一回の切り出し** `tuple(required[: max_required + 1])` だけ。取得の大きさは最大 `max_required + 1` 個で、元の `list` の全体は写さない。
- 取得した数が `max_required` を超えれば、`DiagnosticVerdict` の `rejected: the required inventory exceeds N observations` を返す（D91 と同じ文）。
- 要素の型の検査と判定は、取得した同じ不変の `tuple` だけを使う。その後に呼び出し元の `list` を変えても、判定に影響しない。
- 空（`[]`・`()`）と `None` の意味、approved-empty、パスの振る舞いは変えていない。
- **並行の契約**：上限つきの一回の取得は、任意の並行の変更に対して原子的であることを保証しない。並行の書き手が呼び出しの間に変えた要素は、写しに入るか入らないかのどちらかである（CPython の `list` の切り出しは一つの操作で、上限を超える数は取得されない）。一貫した母集団の識別が要る呼び出し元は、不変の `tuple`（凍結した `RequiredObservation` の要素）を渡し、変えないこと。

### 2.3 試験（`tests/unit/test_d93_a_population.py`、10）

ちょうど上限と一つ超え、検査の後の増加（再現）、縮小、置き換え、不正な要素（上限の内と外）、空、上限つきの取得（50 000 個の参照の `list` を `max_required=3` で照合し、`tracemalloc` の最大が 64 KiB 未満）、並行の書き手（回帰の見張り）、有効 UID の記録。突然変異の確認：切り出しを `tuple(required)` に戻すと、上限つきの取得の試験が失敗した（戻して `cmp` で確かめた）【実験】。

## 3. D93-B（D92-02）：C3 の所有の受け渡し

### 3.1 欠陥【実験で再現】

`acquire_lock_at` は `RecordLock` を後始末の範囲の外で作っていた。`flock` の成功の後、handle を作る途中で失敗すると、記述子は開いたまま、ロックは解放できる者のいない状態で保持された。

### 3.2 契約

- 取得は、handle を作り終えるまで記述子を所有する。作ることを後始末の範囲（`except BaseException`）の中に入れた。
- 作る途中のどの失敗（`BaseException` を含む）でも、この呼び出しの記述子をちょうど一回閉じる。これはこの呼び出しのロックだけを解放する（別の保持者のロックは別の open file description）。
- 元の例外をそのまま伝える。閉じることの失敗は注記（`closing the record lock descriptor also failed (not retried): ...`）として元の例外に付け、再試行しない（Linux では `close` が誤りを返しても番号は解放され、すでに別の者のものかもしれない）。
- 借りた `dir_fd` は閉じない。

### 3.3 試験（`tests/unit/test_d93_b_lock_transfer.py`、7）

作る途中の失敗（`Exception`・`BaseException`）の後にロックが空き、再取得できること（再現）、確保の失敗、ちょうど一回の `close`（`dir_fd` ではない）、閉じる失敗の注記と再試行の不在、別の保持者のロックに触れないこと。記述子の数は fixture が実の `/proc/self/fd` で数える【実験】。

## 4. D93-C（D92-03）：解放した handle

### 4.1 欠陥【実験で再現】

`__enter__` は解放した handle をそのまま返した。`verify_named` は項目を探す**前**だけ `released` を見ていたので、検索の途中の解放の後も成功した。

### 4.2 線形化の契約（handle の内部の mutex による。mutex を持つ間に system call をしない）

- `release`：mutex の下で解放の印を付けた時点で線形化する。記述子は mutex の外で閉じる。繰り返しの `release` は何もしない。
- `__enter__`：mutex の下の検査で線形化する。その前に解放された handle は `SupervisorRecordError("the record lock was released")` で拒否する。`__exit__` は解放する（すでに解放なら何もしない）。
- `verify_named`：検索の**後**の最後の検査（mutex の下）で線形化する。項目が鍵をかけた inode を指し、その時点で解放されていない時だけ成功する。検索と並行の解放は失敗にする。
- 成功した `verify_named` は、その後のことを何も言わない。返った直後に解放されうる。実際の消費を並行の解放や処分から守るのは **C6 の lease** で、`RecordLock` は lease を持たない（実装していない）。

### 4.3 試験（`tests/unit/test_d93_c_released_lock.py`、7）

解放した後に入ること、文脈の中での解放、解放の後の `verify_named`、同じスレッドでの検索の途中の解放（再現）、二つのスレッドでの検索の途中の解放（事象の待ちは 10 秒で上限。解放が検証の側を待たないことを確かめる）、検証の後の解放でロックが空くこと【実験】。

## 5. D93-D（D92-04）：C2 の close の誤りの契約

### 5.1 欠陥【実験で再現】

`read_at` は `finally` で記述子を閉じていた。読みが成功した後の `close` の失敗は生の `OSError` として出た（`SupervisorRecordError` の契約の外）。取得の誤りの後の `close` の失敗は、その誤りを置き換えた（元の原因は `__context__` にだけ残った）。

### 5.2 契約

- 読みが成功した後の `close` の失敗：`SupervisorRecordError("the record descriptor could not be closed (not retried): ...")`（原因は `__cause__`）。**バイトは返さない**。
- 取得や読みの誤りの後：その誤りが投げられる例外のまま。`close` の失敗は注記として付ける。
- `close` は一回だけ試みる（再試行しない）。借りた `dir_fd` は閉じない。
- 模擬と実の区別：試験の `close` の失敗は模擬である。「回収あり」は記述子を実際に閉じてから EIO を返す（Linux の `close` の誤りの実際の振る舞い：番号は解放される）。「回収なし」は閉じずに EIO を返し、試験が後で閉じる。実の OS の EIO は再現していない（未確認）。

### 5.3 試験（`tests/unit/test_d93_d_read_close.py`、8）

成功の後の `close` の失敗（回収あり・なし）、取得の誤り（上限）が主のまま（回収あり・なし）、読みの誤りが主のまま、成功した読みはちょうど一回閉じること、回収された番号を C2 が再び閉じないこと【実験】。

## 6. D93-E（C5）：`SqliteJournal.open_verified_bytes`

### 6.1 既存の reader の調査【静的】

- `open_read_only`：`RuntimeLock` を取り、`mode=ro` の URI で開き、`_configure_before_inspection`、`BEGIN DEFERRED`、`_inspect_schema`（空なら「no journal to read」）、`_check_database`（`quick_check`・`foreign_key_check`）、各 tenant の `_verify_tenant`、`sqlite_ledger.verify_consistency`、`runtime_owner` の一行、`ROLLBACK`、ファイルの識別の再確認。`sqlite3.Error` は `JournalStorageError("cannot read journal: ...")`。
- 読む method（`read_tenant`・`read_run`・`head`・`verify_tenant`）は、`_require_open`、`_read_transaction`（`_stop`・`_end_read`・`_rollback_quietly` を使う）と module の検証の関数だけを使う。`_check_files` もパスも使わない。
- `capacity_usage` は `os.stat(self._path)` を使うので、パスのない snapshot には出さない。書く method は `_read_only` と `_check_files` に依る。
- 既存の利用者：`tests/support/e6_p1_journal.py`（`open_read_only`・`verify_tenant`・`read_tenant`）、`src/agent_core_cli/environment.py`（`open_read_only`）。どれも変えていない。

### 6.2 契約

**入力**

- `data`：正確な `bytes`（`bytearray`・`memoryview`・`str`・`None` は `JournalArgumentError`）。
- `max_bytes`：呼び出し元が注入する正確な `int`、1 以上（`bool`・`float`・`str`・`None`・0・負は `JournalArgumentError`）。`len(data) > max_bytes` は `JournalArgumentError("the snapshot exceeds N bytes")`。本番の値は未承認。
- 受け入れる形式（SQLite に渡す前にバイトで検査する。6.3）。

**出力**：`VerifiedJournalSnapshot`。`read_tenant`・`read_run`・`head`・`verify_tenant`・`owner_epoch`・`instance_id`・`close`・`closed`・文脈管理だけを持つ。書く method、SQL、接続、パス、ファイル、ロック、`capacity_usage`、`connection_settings` を持たない。直接は作れず（内部の token）、写しと pickle は `TypeError`。

**所有**：snapshot は自分専用の記憶の中の接続を所有する。`close` は冪等で、後の読みは `JournalClosedError`。致命の読みの誤りは snapshot を閉じる（`SqliteJournal` と同じ）。同じスレッドだけ（SQLite の同じスレッドの検査）。生産者の DB の接続、パス、ロックは一度も持たない。

**誤り**：`JournalArgumentError`（型・上限）、`JournalSchemaError`（扱わない形式、別の DB、schema の版）、`JournalCorruptionError`（壊れた像、検証の失敗）、`JournalStorageError`（SQLite のすべての誤り）。失敗のすべての経路で接続を閉じる（**D97 の訂正**：これは過大な主張だった。正しくは「失敗の経路では close を一回**試みる**」。試みは回収の証明ではない。close が失敗すれば、主の誤りに注記を付け、再試行しない。また schema の照合に使う補助の `:memory:` 接続（`_expected_schema_objects`）は `finally` で close しており、close が失敗すると、その誤りが元の誤りを置き換えた（D96-01）。D97-H の 8 節を参照）。ほかの例外（例：注入した `RuntimeError`）はそのまま伝える。修復も、黙った代わりの経路もない。

**D87 の案との違い**：D87 の表は `open_verified_bytes(data: bytes, *, clock, keys=None)` だった。D93 は `(data, *, max_bytes)` にした。理由：snapshot の界面は時刻を使う操作（書く・時刻の観測）と鍵を使う操作（owner の操作・permit）を出さないので、`clock` と `keys` は使われない入力になる。上限は必須の注入にした。返り値は `SqliteJournal` ではなく、読むだけの別の型にした（書く method を構造として持たないため）。この違いはオーナーの確認の対象である。

### 6.3 受け入れる単一の DB の像の形式

| 検査（バイトの位置） | 条件 | 違反 |
|---|---|---|
| 長さ | 100 以上 | `JournalCorruptionError` |
| 0–15 | `SQLite format 3\0` | `JournalSchemaError` |
| 16–17 | page の大きさ：512〜65536 の 2 の冪（1 は 65536） | `JournalCorruptionError` |
| 18・19 | 1・1（rollback journal の形式）。2・2（WAL）は「its committed WAL content may be missing」として拒否。ほかは扱わない版 | `JournalSchemaError` |
| 21–23 | 64・32・32（payload の割合） | `JournalCorruptionError` |
| 長さ | page の大きさの整数倍 | `JournalCorruptionError` |
| 92–95 と 24–27 | version-valid-for が change counter と等しい（header の page の数が有効） | `JournalCorruptionError` |
| 28–31 | header の page の数 ＝ 長さ ÷ page の大きさ | `JournalCorruptionError` |
| 44–47 | schema の形式 4 | `JournalSchemaError` |
| 56–59 | 文字の符号化 1（UTF-8） | `JournalSchemaError` |
| 68–71 | application id `0x41434A31` | `JournalSchemaError` |
| 60–63 | user_version ＝ `JOURNAL_SCHEMA_VERSION`（8） | `JournalSchemaError` |

20 番（予約の領域）は検査しない（SQLite の本体が扱う）。WAL の形式の像は**直さない**（18・19 を書き換えれば読めるが、C5 は修復しない）。DB と WAL のバイトはつなげない（つないだものは header が WAL の形式なので拒否される）。

### 6.4 SQLite と WAL の snapshot の証拠【実験】

合成の journal（`SqliteJournal.open`、WAL の形式、三つの事象を追加、書き手は開いたまま）で確かめた。SQLite 3.45.1、Python 3.12.3。

| 方法 | header 18・19 | 結果 |
|---|---|---|
| main のファイルだけの写し（書き手が開いている間） | 2・2 | WAL は 395 552 バイト、main は 4 096 バイト。写しには `events` の表が無い（コミット済みの行は WAL にだけある）。**main の写しは完全ではない** |
| main のファイルだけを `deserialize` | 2・2 | `OperationalError`（unable to open database file） |
| 読むだけの接続（`mode=ro`）の読みの transaction での `serialize()` | 2・2 | `deserialize` は失敗。18・19 を 1 にすると事象 3 件が見える（WAL の内容は入っている）が、C5 は修復しないので拒否 |
| `backup` で `:memory:` へ | 2・2 | `deserialize` は失敗 |
| 書き手を閉じた後の main のファイル | 2・2 | WAL は消えるが header は 2・2 のまま。拒否 |
| 読むだけの接続からの `VACUUM INTO` | 1・1 | 単独で `deserialize` でき、事象 3 件（WAL のコミットを含む）。315 392 バイト（4 096 × 77 page）。change counter 1、valid-for 1、schema 形式 4、UTF-8、application id `0x41434A31` |
| 読むだけの接続からのファイルへの `backup` の後、写しで `journal_mode=DELETE` | 1・1 | 単独で読め、事象 3 件（WAL のコミットを含む） |

- 二つの生成の方法（`VACUUM INTO` と backup＋`journal_mode=DELETE`）は、**合成の試験の fixture だけ**で使う。どちらも本番の取得の仕組みとして承認されていない。本番の収集と source の認証は C5 の外（C6・未承認の OD-87-3）。
- 試験は、書き手が開いたままの WAL の行（main には無い）が snapshot に入り、C5 で読めることを示す。生産者のファイルを消した後でも同じ（C5 は生産者の DB を使わない）。

### 6.5 読むだけの消費と隔離（多層の防御）

`query_only` や `deserialize` の存在だけを隔離の証拠にしない。C5 は次を重ねる。

1. **制限した界面**：snapshot の型は読む method だけを持つ（6.2）。接続は界面から得られない。
2. **接続の制限**（像を読む前）：`SQLITE_LIMIT_ATTACHED = 0`、`SQLITE_DBCONFIG_DEFENSIVE` 有効、`TRUSTED_SCHEMA`・`ENABLE_TRIGGER`・`ENABLE_VIEW`（journal はどちらも持たない）・`ENABLE_LOAD_EXTENSION`・`WRITABLE_SCHEMA` 無効。
3. **`PRAGMA query_only = ON`**。
4. **authorizer の許可の一覧**：`SELECT`、`main` の `READ`、関数 `count`・`like`、引数のない `PRAGMA application_id`・`user_version`・`quick_check`・`foreign_key_check`、transaction の `BEGIN`・`COMMIT`・`ROLLBACK` だけ。ほかはすべて拒否（`ATTACH`、書き込み、pragma の設定、拡張の読み込み、`VACUUM`、ほかの関数）。一覧は、`open_read_only` と同じ検証と四つの読む method を記録して決めた【実験】。

層ごとの実験【実験】（同じ snapshot、11 の文：INSERT・DELETE・UPDATE・CREATE・DROP・ATTACH・`query_only = OFF`・`writable_schema = ON`・`journal_mode = WAL`・`load_extension`・`VACUUM INTO`）：

| 構成 | 結果 |
|---|---|
| すべての層 | 11 すべて拒否（not authorized） |
| authorizer だけ | 11 すべて拒否 |
| 接続の制限＋`query_only`（authorizer なし） | 書き込みは readonly、ATTACH と `VACUUM INTO` は attach の上限で拒否。pragma の設定（`query_only = OFF` など）は通る（authorizer が担う） |
| `query_only` だけ | 書き込みは拒否されるが、**`VACUUM INTO` は誤りを返しつつ出力のファイルを作った**。ATTACH も通る |
| 接続の制限だけ | 書き込みは通る（記憶の中の写しが変わる） |

→ `query_only` だけでは隔離にならない（試験 `test_d93_e_query_only_alone_is_not_isolation` で固定）。authorizer だけ、または制限＋`query_only` だけでも、書き込み・ATTACH・ファイルの出力は拒否される（試験で固定）。製品の接続で制限と `query_only` が有効なことも試験で確かめる。

**信頼と資源の前提**：

- SQLite の解析器は、信頼しない像を同じプロセスの中で解析する。SQLite 3.45.1 の壊れた DB への頑健さと防御の mode に依る。SQLite の記憶の安全の欠陥はプロセスの中に及ぶ。別のプロセスでの照合（OD-87-11）は未承認。
- 記憶：`deserialize` は `data` を一回写す（呼び出し元のバイト＋SQLite の写しで、少なくとも長さの 2 倍）。上限は入力のバイトだけで、SQLite の内部の確保（page の cache、解析）は制限していない。
- 時間：`quick_check` は DB の大きさに、tenant の検証は事象の数に、ledger の一致は ledger の行の数に比例する。C5 の中に期限は無い（SQLite の progress handler も使っていない）。期限とプロセスの記憶の上限は外部の監督（C6 の後の統合、OD-87-10・11）の範囲。
- `quick_check` は `integrity_check` より弱い（索引と表の内容の一致を全部は確かめない）。`open_read_only` と同じ検証に合わせた。

### 6.6 消費者が検出できることと、信頼できる取得が要ること

| C5 が検出する | C5 が検出できない（信頼できる取得と C6 が要る） |
|---|---|
| 扱わない形式・WAL の形式の像・page の数の不一致・切り詰め・余分な page | どこから、どう集めたか（provenance）。成功した open は provenance の証拠ではない |
| 別の DB・application id・schema の版・schema の object の不一致 | 古いが一貫した committed の状態の像（後でコミットされた行の欠落）。試験で、古い snapshot が少ない事象で検証を通ることを固定した |
| SQLite の構造の破損（`quick_check`）、外部キー | 期待した journal・head・digest との結び付き（`instance_id`・`owner_epoch`・`head` を返すので、呼び出し元が比べられる） |
| 事象の hash の鎖、head、run の鎖、ledger との一致、`runtime_owner` の一行 | 内部で一貫した偽の journal（事象の hash は鍵のない hash）。真正性は取得と権威の側の問題 |

### 6.7 試験（`tests/unit/test_d93_e_verified_snapshot.py`、55）

- 環境（euid、SQLite の版、`deserialize` の存在）。
- WAL の前提：コミット済みの行が WAL にだけあること、二つの生成の方法で WAL のコミットが snapshot に入ること、生産者のファイルを消した後の消費。
- 形式と provenance：main の写し（書き手が開いている間と閉じた後）の拒否、`serialize` の WAL の形式の像の拒否（修復しない）、DB＋WAL の連結の拒否、古い一貫した snapshot は検出できないこと、別の DB、schema の版、切り詰めと壊れた像の 7 通り、内容の 1 バイトの変更。
- 上限：ちょうどの上限と一つ下、`bytes` だけ、上限の型。
- 一致：`open_read_only` と同じ結果（全事象、head、`verify_tenant`、`read_run` の 2 通り、epoch と instance）、同じ壊れたバイトを同じ型の誤りで拒否。
- 読むだけ：界面に書く method や SQL が無いこと、私的な接続でも 11 の変更の文が拒否され、出力のファイルが作られないこと、層ごとの拒否、`query_only` だけでは隔離にならないこと、制限が有効なこと。
- 所有と後始末：20 回の開閉で記述子の数が変わらないこと（冪等の `close`）、閉じた後の 4 つの読みの拒否、写し・pickle・直接の作成の拒否、失敗（壊れた page、検証、ledger）の後に作った接続がすべて閉じていること（ledger の `RuntimeError` はそのまま）、致命の読みの誤りで閉じること。

前：49 failed / 2 passed（その時点の 51 件。2 件は WAL の前提と環境の試験で API を使わない。失敗はすべて API が無いこと）。その後、層の試験と制限の試験の 4 件を加えた（これらは赤を実行していない。内部の関数が無ければ失敗する）。後：55 passed（両方の UID）【実験】。

突然変異の確認【実験】（一つずつ外して戻し、`cmp` で確かめた）：WAL の形式の検査（2 failed）、authorizer（3）、接続の制限（1）、header の page の数（2）、SQLite の誤りの時の close（1）、ほかの例外の時の close（2）、上限の比較（1）、tenant の検証（3）。`query_only` を外すと最初は検出されなかった（authorizer が同じ文を拒否するため）。製品の接続の `query_only` を直接確かめる検査を加え、検出されるようにした（1 failed）。

### 6.8 停止の条件の確認

依存関係の変更、追加の製品のファイル、権威の統合、未承認の snapshot の仕組みは、どれも要らなかった。変更は `sqlite_journal.py` への追加だけ（既存の行の変更は `typing` の import に `cast` を加えた一行だけ）。契約は弱めていない。

## 7. 互換（凍結した基準との比較）

| 既存の入口 | 結果 | 根拠 |
|---|---|---|
| `verify_diagnostic`（パス） | 同じ | `_rejected` を使うのは `verify_diagnostic_bytes` だけ【静的】。D91 の凍結した D89 との比較の試験が変えずに通る【実験】 |
| `verify_diagnostic_bytes`（C4） | 母集団の取得だけ違う（2.2 の意図した違い）。署名は同じ | D91-C の試験が変えずに通る |
| `acquire_lock_at`・`RecordLock`（C3） | 作る途中の失敗の後始末、解放した handle の拒否、`verify_named` の線形化が違う（意図した違い） | D91-E の 27 の試験が変えずに通る |
| `read_at`（C2） | `close` の失敗の誤りの型と、取得の誤りが主のままであることが違う（意図した違い） | D91-D の試験が変えずに通る |
| `SqliteJournal`（`open`・`open_read_only`・`repair_projections`・読み書き） | 同じ | 既存の method は変えていない。SQLite の journal の互換の集合（8 ファイル）が通る |
| `SupervisorRecord`・パスのロック・`DiagnosticWriter` | 同じ | 変えていない。互換の集合（9 ファイル） |

C2〜C5 を呼ぶ製品のコードは無い【静的】（`grep` で、変えた関数は定義した module の外から使われていない）。

## 8. D93-F：C6 の設計と試験の仕様【提案、実装しない】

> **D95 の訂正の注記**：D94 の審査で、この節の順序に欠陥が見つかった。(1) S-C6-1 は目録の結び付け（段 6）と権威（段 7）の前に `VerifiedEvidence` を作る。(2) 使用の後の検出（段 11）が処分（段 10）の後にある。(3) 予算と期限（段 12・13）が最後で、取得の前から働かない。(4) 仮の取得物と照合済みの証拠の区別が無い。(5) 照合の未完了・worker の喪失・不確かな後始末の扱いが無い。訂正した 13 段の寿命、状態の遷移と資源の所有の表、訂正した S-C6-1〜15 は `docs/reviews/D95_C5_CORRECTIONS_AND_C6_FOUNDATION.md` の 7 節。以下の本文は履歴として変えずに残す。

### 8.1 C6 の範囲

C6 は、統合した照合済みの証拠の部品：所有、権威、不変の snapshot、寿命。C1〜C5 は部品で、C6 が初めてそれらを一つの流れにし、権威と結び付ける。置き場は未定（OD-87-7）。

### 8.2 依存の順の設計

| 段 | 内容 | 使う部品 | 依存する未承認の判断 |
|---|---|---|---|
| 1 | 記録のロックの取得と識別 | C3 `acquire_lock_at`（`RecordLock.identity`、`verify_named`） | OD-87-9（全体の並行の方針） |
| 2 | ロックの下での取得 | C2 `read_at`（`AcquiredBytes.identity`、上限、読む間の変化の検出） | OD-87-10（上限の値） |
| 3 | 上限つきの不変の snapshot | 候補：`memfd_create(MFD_CLOEXEC｜MFD_ALLOW_SEALING)` に取得したバイトを写し、大きさは予算の内 | OD-87-3（snapshot の仕組みと Linux 依存） |
| 4 | 封印と封印の確認 | `F_SEAL_WRITE｜F_SEAL_GROW｜F_SEAL_SHRINK｜F_SEAL_SEAL`、`F_GET_SEALS` で確認。照合と使用は封印した同じ記述子のバイトだけ | OD-87-3 |
| 5 | 照合 | C1（記録）・C4（diagnostic）を封印したバイトに。journal は C5 を封印した像に | — |
| 6 | 記録と目録の結び付け | C2・C3 の識別を、保持の目録（D85-A）の項目、run・scope・record id と結ぶ | OD-87-2 |
| 7 | 信頼できる承認と権威の識別 | 権威だけが `VerifiedEvidence` を発行する。権威の識別と鍵（D66-01 の信頼できる承認） | OD-87-13（鍵の配送と保管）、OD-87-2 |
| 8 | 一回の消費 | mutex の下で使用の印。プロセスをまたぐ再使用の防止には永続の記録が要る（置き場は未定） | OD-87-7 |
| 9 | 使用中の lease | D87-A の lease の契約。lease の間は解放と処分を拒否または待つ | OD-87-9 |
| 10 | 処分と後始末 | memfd を閉じ、ロックを解放する順。失敗は注記。完了は確かめた不在（D91-B） | — |
| 11 | 使用の後の検出 | 使用の後に digest を再確認（検出の層） | OD-87-5 |
| 12 | 全体の予算 | snapshot のバイトの合計、数、時間 | OD-87-10 |
| 13 | 外部の期限の監督 | 照合を別のプロセスに置き、期限で止める | OD-87-11、OD-87-4 |

### 8.3 OS の識別・鍵・プロセスの強化への依存と、検出と防止の区別

| 性質 | 防止に要るもの | それが無い時に残るもの |
|---|---|---|
| 照合と使用の間に記録が変わらない | 封印した memfd（段 3・4） | C2 の読む間の変化の検出だけ（同じ大きさと時刻の書き換えは検出できない） |
| agent が証拠を作れない・書けない | OS の識別の分離（記録の書き手と agent の UID、OD-87-2） | 同じ UID では協調的なロックと検出だけ |
| 権威を偽れない | 鍵の所有と保管（OD-87-13）、権威のプロセスの強化（OD-87-4：ptrace の拒否、dumpable=0 など） | MAC の検証は鍵を読める者に対して無力 |
| 使用の後の改ざん | 封印（防止） | digest の再確認（検出だけ、OD-87-5） |
| 資源の枯渇 | 別のプロセスと外部の期限（OD-87-11）、全体の予算（OD-87-10） | 入力の上限だけ（6.5・9 節） |

### 8.4 試験の仕様（S-C6、実装の前に書く）

> **D95 の訂正の注記**：S-C6-1・4・6・7・8・9 は D95 の 7.4 節で訂正し、S-C6-11〜15 を加えた。この一覧は D93 の時点の履歴。

- **S-C6-1**：段 1〜5 を順に通した結果だけが `VerifiedEvidence` になる。どの段の失敗でも、記述子・memfd・ロックが残らない（UID 1000 と 0 で記述子の数を数える）。
- **S-C6-2**：封印の確認：封印が欠けた memfd は拒否。封印の後の書き込み・伸長・縮小が EPERM。
- **S-C6-3**：照合したバイトと使用するバイトが同じ記述子であること（別の記述子や再読込を拒否）。
- **S-C6-4**：一回の消費：二度目の消費と並行の消費（二つのスレッド、事象で決定的に）の一つだけが成功。
- **S-C6-5**：lease：D87-A の 11 の場合（重なり・再入・release・close・例外・作成の途中の失敗・繰り返し・独立の競合）。lease の間の処分の拒否。
- **S-C6-6**：処分：後始末の失敗は注記で、再試行しない。完了は確かめた不在。
- **S-C6-7**：権威：権威の識別と承認の無い `VerifiedEvidence` は作れない。別の run・scope・record の証拠を拒否。
- **S-C6-8**：使用の後の digest の不一致を検出して記録する（検出であって防止ではないことを試験の名に示す）。
- **S-C6-9**：予算：全体の上限のちょうどと一つ超え。期限の超過で照合のプロセスが止まり、結果は不合格。
- **S-C6-10**：C5 の統合：封印した journal の像を C5 で消費し、`instance_id`・head を期待と比べる。古い snapshot を期待の head との不一致で拒否する。

### 8.5 承認と未承認

C6 の実装、memfd の統合、本番の権威、外部の worker は承認されていない。D93 はこの設計を提案するだけで、何も承認しない。

## 9. D91 の文書の訂正

`docs/reviews/D91_DESCRIPTOR_ACQUISITION_AND_D90_CORRECTIONS.md` の元の文を残し、その場所に【D93 訂正】の注を付けた（冒頭にも訂正の要約）。試験の結果は変えていない。

1. **4.2 の署名の例**：`max_record_bytes` は C1 の引数で、C4 には無い。位置引数とキーワード引数の区別と順も違っていた。実際の署名を記した。あわせて、4.2 の「数の検査の後に `tuple` に写す」が D92-01 の原因だったことと、D93-A の訂正を記した。
2. **4.3 の資源の記述**：「照合の記憶と時間はこれらに比例する」は広すぎた。入力のバイトの上限、母集団の上限、行の上限、解析の増幅、掛け算の照合の費用（要求の数 × 観測の行の数）、SQLite の処理の費用、プロセスの記憶と期限の強制（C4 はしない）を区別する表にした。
3. **C5・C6 の対応**（1・11・12 節）：D91 は C6 を「不変の snapshot」、C5 を「権威」としていた。D87 の定義では C5 が SQLite の snapshot の消費、C6 が統合した証拠の所有・権威・不変の snapshot・寿命。順序も C5 → C6。

## 10. E-5 への影響【静的】

- E-5 の受入は、commit `893f4e64195df7d731fd60db331ed09986e9f721`、run `46296763971`、artifact `15323849764` の範囲だけで、変わらない。E-5 は実行していない。受入を広げない。
- D93 で変えた関数（C2 `read_at`、C3 `acquire_lock_at`・`RecordLock`、C4 `verify_diagnostic_bytes` の内部、C5 の追加）は、定義した module の外から使われていない。E-5 の経路（sandbox、Deadline Supervisor の実行、記録の書き手、パスの API）は変えていない。
- したがって D93 は E-5 の結果の根拠を変えない。製品の reader を運用に接続する時（C6 の後）には、OD-87-12 の再度の適格の確認の要否をオーナーが決める。

## 11. 試験の環境・命令・結果【実験】

- 環境：Linux 6.18.44、Python 3.12.3（固定の `.venv`）、SQLite 3.45.1、pytest 9.2.0、ruff 0.17.6、mypy 1.20.2、import-linter 2.17。有効 UID 1000（`setpriv --reuid=1000 --regid=1000 --clear-groups`、`env -i`）と UID 0。各試験の有効 UID を plugin で記録し、全件が期待の UID であることを数えた。
- 印：`-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。外部の時間の上限（`timeout`）。ディレクトリの全体や全体の実行はしていない。資源の枯渇の実験、E-5・E-6 の実行はしていない。
- 選んだファイル：
  - A（40）：D91 の A の最終の集合（27：A の影響の範囲 11、D85、D87 の lease、D89 の A・B・C、D91 の 5 ほか）＋互換の集合（9）＋SQLite の journal の互換（8）＋D93 の 5（重複を除く）。
  - B（50）：B の影響の範囲（`e6_trust`・`e6_replay`・`test_d87_a_lease` を含む 22）＋互換の集合＋SQLite の journal の互換＋D91 の 5＋D93 の 5＋D89 の B・C＋D85 の diag（重複を除く）。D80 の 2 つの試験は別に実行。

| 枝 | UID 1000 | UID 0 |
|---|---|---|
| A（40 ファイル） | 1120 passed（1120 件すべて EUID 1000） | 1120 passed（1120 件すべて EUID 0） |
| B（50 ファイル） | 1243 passed（1243 件すべて EUID 1000） | 1243 passed（1243 件すべて EUID 0） |
| B の D80 の 2 つ | 2 passed（34 deselected、EUID 1000） | 2 passed（34 deselected、EUID 0） |

- 静的な検査：変えたファイルの `ruff format`・`ruff check`・`mypy`、`lint-imports`（10 kept、0 broken）、秘密の走査（index と各コミット）が通った。

## 12. 変更したファイル

- 製品：`src/agent_core_supervisor/diagnostic.py`（D93-A）、`src/agent_core_supervisor/record.py`（D93-B・C・D）、`src/agent_core/adapters/sqlite_journal.py`（D93-E、追加だけ）。
- 試験：`tests/unit/test_d93_a_population.py`、`test_d93_b_lock_transfer.py`、`test_d93_c_released_lock.py`、`test_d93_d_read_close.py`、`test_d93_e_verified_snapshot.py`（新しいファイルだけ。既存の試験は変えていない）。
- 文書：この文書、`docs/reviews/D91_DESCRIPTOR_ACQUISITION_AND_D90_CORRECTIONS.md`（訂正の注だけ）、`docs/STATUS.md`。

## 13. 残る制限と未確認

- DR-1・DR-2 は開いたまま。C1〜C5 は不変の snapshot と権威（C6）を与えない。
- C4 の母集団の取得は上限つきだが、並行の変更に対して原子的ではない（2.2）。
- C3 の `verify_named` の成功は、その後の保護を意味しない（4.2）。
- C2 の `close` の失敗は模擬だけで、実の OS の EIO は再現していない（5.2）。
- C5：provenance、古い snapshot、内部で一貫した偽の journal は検出できない（6.6）。SQLite の解析は同じプロセスの中。記憶は入力の 2 倍以上で、内部の確保と時間は制限していない（6.5）。`quick_check` は `integrity_check` より弱い。検証の手順は `open_read_only` と同じ順を写したもので、共有の関数ではない（変える時は両方を変える必要がある。一致の試験が見張る）。D87 の署名の案との違い（6.2）はオーナーの確認が要る。
- 二つの snapshot の生成の方法は合成の fixture だけで、本番の取得として承認されていない。
- 本番の権威、全体の予算、実の launcher、本番の資格は未完了。HT-SQL-1 は別に追跡する。独立の受入はない。

## 14. OD の状態

> **D95 の注記**：D95 での状態と候補は `docs/reviews/D95_C5_CORRECTIONS_AND_C6_FOUNDATION.md` の 9 節。OD-87-6 は D95 の package だけに、OD-87-8 は訂正した隔離した C5 の消費の界面だけに拡張された。OD-87-9 は隔離した寿命の方針として即座の拒否を使える。以下の表は D93 の時点の履歴。

| OD | 内容 | D93 での状態 |
|---|---|---|
| OD-87-1 | 脅威のモデルの範囲 | 未承認（C6 の防止の範囲を決める） |
| OD-87-2 | OS の識別の配置 | 未承認（C6 の段 6・7） |
| OD-87-3 | snapshot の仕組みと Linux 依存 | 未承認（C6 の段 3・4、本番の取得） |
| OD-87-4 | プロセスの強化 | 未承認（C6 の段 13） |
| OD-87-5 | 使用の後の digest の確認 | 未承認（C6 の段 11） |
| OD-87-6 | 製品のコードの変更 | D93 の範囲（D92 の四つ、C5 の隔離した追加、C6 の設計だけ）で許可。C6 の実装は未承認 |
| OD-87-7 | C6 の置き場と import-linter の契約 | 未承認 |
| OD-87-8 | SQLite の deserialize への依存 | 隔離した評価と実装だけ許可。本番の取得・DB の権威・配置は未承認 |
| OD-87-9 | 同時の照合の方針 | C3 の待たない競合だけ許可。全体は未承認 |
| OD-87-10 | 予算の値 | 未承認 |
| OD-87-11 | 照合を別のプロセスに置く構成 | 未承認 |
| OD-87-12 | E-5 の結果の扱い | 受入を保ち、影響の評価だけ（10 節）。再度の適格の確認の要否は未決 |
| OD-87-13 | 起動の部品の host、鍵の配送と保管 | 未承認 |
| OD-87-14 | W13〜W17 の試作の取り込み | 未承認 |

## 15. 状態

- E-5：受入済み（`893f4e6`、run `46296763971`、artifact `15323849764` の範囲だけ）。
- SG-1：未受入。Phase 2：9/15。E-6：未受入。
- DR-1・DR-2：開いたまま。HT-SQL-1：別に追跡。
- 本番の権威、全体の予算、実の launcher、本番の資格：未完了。
- CI、配置、実の環境での実行、有料の API、holdout は使っていない。独立の受入は宣言しない。
