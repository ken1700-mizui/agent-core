# D89：本番向けの最初の証拠の照合の部品（D89-A・D89-B（C1）・D89-C（C4））

> 文書の状態：**DRAFT**（独立の審査の前）　作成：2026-12-03　指示：D89
>
> - **D89-A**（D88 の LOW、共有、必須）：合成の処分の所有を一つの原子的な判断にした。合成の支援と試験だけ。
> - **D89-B（C1）**：`SupervisorRecord.verify_bytes(...)` を追加した（`record.py`。追加だけ）。
> - **D89-C（C4）**：`verify_diagnostic_bytes(...)` を追加した（`diagnostic.py`）。取得と検証を分けた。
> - 許可：OD-87-6（C1・C4、直接の互換の試験、D88 の合成の処分の訂正）と、OD-87-12（E-5 の受入を、その正確な範囲のまま保つ）だけ。**ほかの OD-87 の判断は未承認のまま。**
> - **変えていないもの**：`transition.py`、書き込み側（`DiagnosticWriter` の書く処理、supervisor）、記録とキーの形式、暗号、依存関係、CI、gate。C2・C3・C5・C6、memfd の封印、UID と配置、全体の予算、launcher の統合は実装していない。
> - **宣言しないもの**：本番の安全の完成、DR-1・DR-2 の受入、独立の受入、E-6 の受入、SG-1 の合格。
> - **状態**：E-5 はその範囲で受入済みのまま。SG-1 は未受入。Phase 2 は 9/15。E-6 は未受入。HT-SQL-1 は別に追跡する。本番の権威、実の launcher、本番の資格は未完了。
>
> この文書の区別：
> - **【実験】**：この session で実行して得た結果。
> - **【静的】**：コードと文書を読んでの評価。実行していない。
> - **【提案】**：要件と設計の提案。承認されていない。

## 0. 起点（凍結した基準）とコミット

| 対象 | SHA |
|---|---|
| A（`impl/phase-2-evaluation`）の基準 | `732cb3c2e5f4420f02684c0c8a1f01132487d2f4` |
| B（`dev/weekend-e6-development`）の基準 | `148ab03bc4855252979a81b91291ec047c431909` |
| main | `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c` |
| 設計の参照 | `39d929f7906b9afecfac653718cd5003ff2886f4` |

作業の前に、リモートの A・B の先頭が上の基準と同じことを `git ls-remote` で確かめた【実験】。

| コミット（A） | コミット（B、`cherry-pick -x`） | patch-id（`--stable`、A と B で同じ） | 内容 |
|---|---|---|---|
| `59a21155399a754cb68462a6d5cb9c2d3fd89817` | `cb543ebed006bc33c421758c4beed3c0afbe92c4` | `d8471467a622` | D89-A：処分の所有（`tests/support/e6_trust.py`、`tests/unit/test_d89_a_disposal.py`） |
| `1080363acfeda02a2dad680f9f9f1fa6e21532e2` | `b74ce07d5a9bcd308771d28b513e6b5e4a90a807` | `0ab842957b33` | D89-B（C1）：`record.py`、`tests/unit/test_d89_b_record_bytes.py` |
| `3e166f996f1d353fe3a86b8873deae1c6d2f5a85` | `239bb5188c780a0c9c76b1726464c9512c124999` | `dbb2ad4785ee` | D89-C（C4）：`diagnostic.py`、`tests/unit/test_d89_c_diagnostic_bytes.py` |

- この文書と `docs/STATUS.md` は、上の後の文書のコミットに入る。A と B で別々のコミットにする（`docs/STATUS.md` の内容が枝ごとに違うため）。この文書は A と B でバイト単位で同じ。文書のコミットの SHA は報告に書く。
- 基準からの A の変更は 6 ファイルだけ：`src/agent_core_supervisor/record.py`、`src/agent_core_supervisor/diagnostic.py`、`tests/support/e6_trust.py`、新しい試験 3 ファイル（文書のコミットの前の時点）【実験】。
- 並行の試作の枝と、並行の W29 の開発には触れていない。

---

## 1. D89-A：合成の処分の所有（D88 の LOW。合成の支援と試験だけ）

### 1.1 要件と許可

- D88：`release` と `close` が、「この bundle はまだ保持されている」（`_live`）を、ledger の mutex の**外**で判断していた。同じ bundle の二つの処分が重なると、両方がその判断を通った。一方が保持の記述子を回収し、何も回収しなかった他方もディレクトリを消して成功を返した。
- 許可：OD-87-6 の「D88 の合成の処分の訂正」。合成の支援と試験だけ。製品のコードは変えない。

### 1.2 設計と契約

- **一つの原子的な判断**：`ExportLedger._claim_disposal(where, live)` が ledger の mutex の中で、D87 の lease の検査と**同じ境界**で、処分の所有者を一人だけ決める。
  - lease がある（照合の途中）：`BundleInUseError`。何も変えない（D87 の lease を保つ）。
  - 別の呼び出し元が処分の途中：`DisposalInProgressError`。何も変えない。
  - 保持されていない、かつ再試行する失敗の記録もない：`None`（`release` は `False`）。
  - それ以外：この呼び出し元が所有者になる。bundle を `live` から外し、`_disposals[where] = "disposing"` を記録し、保持の記述子（lock と dir）を ledger から外して所有者に渡す。
- **所有者だけ**が、mutex の**外**で記述子を閉じ、ディレクトリを消す（`shutil.rmtree`）。その後 `_end_disposal(where, failed=...)` で結果を記録する。mutex を握ったまま、止まりうる後始末をしない。
- **定義された結果**：
  - 所有者：`release` は `True`、`close` は普通に戻る。
  - 負けた呼び出し元：`DisposalInProgressError`（所有者の処分の途中）、または `False`（処分の後）。何も変えない。
  - 処分の途中に始まった照合は、何も保持せずに FAIL（`the verification lock is not retained by the authority`）。
- **部分的な失敗**：記述子が閉じない、またはディレクトリが残る。ほかの手順をすべて行った後に `DisposalError` を投げる（最初の原因を `__cause__` に付ける）。保持は終わっている。ディレクトリが残るときは `failed` を記録し、後の `release`・`close` が除去を再試行する。残った証拠は受け入れられない（照合は FAIL）。
- **`close`**：mutex の中で `live ∪ ledger._disposals` の写しを取る。自分が所有できるものをすべて処分してから、`DisposalError`（自分の失敗）＞`BundleInUseError`＞`DisposalInProgressError` の順で一つを投げ、残りを注記（`add_note`）に付ける。

### 1.3 変更したファイル

- `tests/support/e6_trust.py`：`DisposalInProgressError`・`DisposalError`（`TrustError` の子）、`_DISPOSING`・`_DISPOSAL_FAILED`、ledger の `_disposals`、`_end` を `_claim_disposal`・`_end_disposal` に置き換え、`release`・`close`・`_discard`、`_bundle` の失敗のときの後始末（`_discard` の `TrustError` を注記に付けて元の例外を投げ直す）。
- `tests/unit/test_d89_a_disposal.py`（新しい。11 の試験）。

### 1.4 試験

- 重なりは、最初の処分を、保持の lock の記述子を閉じる直前で `threading.Event` で止めて決定的に作る（sleep を使わない）。待ちと join はすべて上限つき（10 秒）。主スレッドの待ちは D83 の hard alarm の下。
- release/release、release/close、close/release、close/close（4 通り）：負けた側はディレクトリを消さない。`DisposalInProgressError`。除去はちょうど一回、所有者のスレッドだけ。記述子は 2 つ戻る。ledger は空。後の `release` は `False`。
- `close` は自分の bundle を先に処分し、他者が所有する bundle は消さずに `DisposalInProgressError` で名前を挙げる。
- 処分の途中の照合は何も保持しない（FAIL、lease なし）。照合の途中の処分は lease で拒否され、何も割り当てない（D87）。
- 除去の失敗（`PermissionError` の注入）：記述子は回収、ledger は空、残った証拠は FAIL、後の `release` が除去する（除去は 2 回）。`DisposalError`。
- 記述子の close の失敗（`OSError` の注入）：ディレクトリは消え、`DisposalError`。
- 3 回の繰り返し：bundle ごとに除去が一回、記述子の漏れなし。lease は働く。

### 1.5 前と後の結果【実験】

| 実行 | UID 1000 | UID 0 |
|---|---|---|
| 訂正の前（新しい試験だけ） | 10 failed / 1 passed | 10 failed / 1 passed |
| 訂正の後（D89-A＋D87 の lease の試験） | 22 passed | 22 passed |
| 訂正の後（A の影響の範囲、11 ファイル） | 179 passed | 179 passed |

- 訂正の前の 10 の失敗のうち 7 は意味のある assertion の失敗：重なり 4 通り（「a losing disposal caller removed the evidence directory」。D88 の競合を決定的に再現した）、close が他者の bundle を消した、除去の失敗が再試行されない、記述子の close の失敗が `OSError` のまま。残り 3 は `_disposals` の属性がないこと（収集の失敗はない）。
- 訂正の前の A の影響の範囲の全体の実行は、別に記録していない。

### 1.6 制限

- 合成の支援だけ。本番の権威の処分ではない。
- 同じ ledger を共有する launcher の `close` は、ledger に記録された除去の失敗を、自分の bundle でなくても再試行する（再試行の所有も同じ原子的な判断で決まる）。
- 所有者のスレッドが止まったまま戻らないとき、その bundle は `disposing` のまま残り、他の呼び出し元は `DisposalInProgressError` を受け取り続ける（後始末の時間の上限は、本番の設計（D87-D）の範囲）。

---

## 2. D89-B（C1）：`SupervisorRecord.verify_bytes`（`record.py`）

### 2.1 要件と許可

- OD-87-6：C1。追加だけの純粋な interface。パスを開かない、変更・修復しない、ロックしない、暗黙のファイルの操作をしない、権威を持たない。
- 構造、MAC、連鎖、head の対応、部分的な行と壊れた行の扱い、既存の例外の意味を保つ。入力の長さとパーサの資源の契約を、注入された上限で明示する。本番の閾値を作らない。

### 2.2 API の契約

```python
class SupervisorRecordLimitError(SupervisorRecordError): ...

@classmethod
def verify_bytes(cls, data: bytes, head_raw: bytes, key: bytes, *,
                 max_record_bytes: int, max_head_bytes: int, max_lines: int,
                 ) -> tuple[str, list[dict[str, Any]], bool]
```

- 戻り値：`(record_id, events, partial)`。`inspect` と同じ。
- 検証：既存の `_load(data, head_raw)` を**変えずに**呼ぶ（構造、連鎖、MAC、genesis、head の MAC、record id、head の対応、一行遅れの head、部分的な最後の行）。部分的な最後の行は報告するだけで切らない。一行遅れの head は受け入れるだけで動かさない。
- 入力の契約（**解析の前に**検査する）：
  - `data`・`head_raw`・`key` は `bytes`（違えば `TypeError`）。16 バイト未満の key は `ValueError`。
  - 上限は呼び出し元が注入する。既定値はなく、どれも承認された本番の閾値ではない。それぞれ `int`（`bool` を除く）で 1 以上（違えば `TypeError`・`ValueError`）。
  - `len(data) > max_record_bytes`、`len(head_raw) > max_head_bytes`、完全な行（`\n` の数）が `max_lines` を超える：`SupervisorRecordLimitError`（`SupervisorRecordError` の子）。何も解析しない。
- **上限は、呼び出し元がバイトを取得・確保したことを制限しない**。この関数が呼ばれた時点で、バイトはすでに記憶の中にある。
- 実装：`cls(Path(), key, -1, -1, [])` の上で `_load` を呼ぶ。パス・記述子・ロックは使わない。

### 2.3 変更したファイル

- `src/agent_core_supervisor/record.py`：74 行の追加、削除 0。既存のコードは一行も変えていない【実験】（`git show --stat`）。
- `tests/unit/test_d89_b_record_bytes.py`（新しい。39 の試験）。

### 2.4 前と後の結果【実験】

| 実行 | UID 1000 | UID 0 |
|---|---|---|
| 互換の集合（変更の前の基準、9 ファイル） | 337 passed | 337 passed |
| 実装の前（新しい試験） | 37 failed / 2 passed（すべて API がないことによる） | 37 failed / 2 passed |
| 実装の後（新しい試験） | 39 passed | 39 passed |
| 互換の集合＋C1 | 376 passed | 376 passed |

### 2.5 互換（古いものと新しいもの）

- 21 の場合で、`inspect` と `inspect_locked` の結果（または例外の型と文）が、同じバイトの `verify_bytes` と同じことを確かめる：正しい記録、部分的な最後の行、一行遅れと二行遅れの head、空の記録、部分的な行だけ、壊れた行、object でない行、不正な MAC、変えられた event、切れた連鎖、genesis でない最初の行、完全な行の欠け、別の行を指す head、偽の head、別の key の head、別の記録の head、空の head、JSON でない head、object でない head、MAC のない head。
- パスの API は変わらない：head がないとき、lock が保持されているときの `inspect`・`inspect_locked` の結果は同じ。
- 解析の前に上限を検査する（`_load` を失敗に置き換えて確かめる）。上限ちょうどの入力は検証される。不正な引数は `TypeError`・`ValueError`。
- ファイルを使わない：record の module の `os`・`fcntl` と、読む・ロックする・同期する helper を、使えば試験が失敗するものに置き換えて確かめる。
- **明示する振る舞いの違い（新しい API だけ）**：
  1. パーサの資源の失敗（パーサの再帰の上限を超える JSON の入れ子）は、`verify_bytes` では `SupervisorRecordError("a line nesting exceeds the parser's bound")`。`inspect` は今のまま `RecursionError` を通す（変えていない）。
  2. 型・key の長さ・上限の検査（`TypeError`・`ValueError`・`SupervisorRecordLimitError`）は新しい API だけのもの。
- 既存の `inspect`・`inspect_locked`・`open`・書き込みの振る舞いは変えていない。

### 2.6 制限

- バイトが「ある時点のあるファイルのバイト」であることは確かめない（取得する側の責任。C2・C3・C6 の範囲）。
- 上限は解析する量だけを制限する。読み込みの資源は制限しない。
- 本番の閾値は置いていない（試験の値 1 MiB・4096・1000 は合成の値で、承認されていない）。

---

## 3. D89-C（C4）：`verify_diagnostic_bytes`（`diagnostic.py`）

### 3.1 要件と許可

- OD-87-6：C4。追加だけの純粋な `verify_diagnostic_bytes(...)`。取得と検証を分ける。
- 保つもの：認証された内容、記録の同一性、scope・run・episode の対応、必要な観測と網羅、approved-empty の意味、head の完全性、`DiagnosticVerdict` と誤りの契約。上限つきの入力の契約。ファイルを開かない、書かない、ロックしない、修復しない、権威を持たない。

### 3.2 構造の変更（取得と検証の分離）

| 関数 | 役割 | 純粋か |
|---|---|---|
| `_parse_lines(data, key)` | 完全な行の構造・連鎖・MAC、genesis。部分的な最後の行の有無 | 純粋（I/O なし） |
| `_parse_head(head_raw, key)` | head の構造と MAC。`None`・壊れた・偽の head は `None` | 純粋 |
| `_load(record_path, key)` | 取得（`_read`）して上の二つに渡す。順序（ファイル → 行 → head）と例外の扱いは前と同じ | I/O あり（変えていない意味） |
| `_judge(lines, head, partial, ...)` | 判定（record id、切れた行、head の対応、scope、run と目録の結びつき、必要な観測、網羅、approved-empty、余分な観測） | 純粋 |
| `_verify(record_path, ...)` | `_load` → `_judge`。`(OSError, DiagnosticError)` は前と同じ `unreadable: {exc}` | 変えていない意味 |

- 解析のコードは文字どおり移しただけ。head の取得の失敗は、前と同じ例外の組 `(OSError, ValueError, DiagnosticError)` で `None` にする。組に入らない例外（例：非 ASCII の MAC での `TypeError`、深い入れ子での `RecursionError`）は前と同じく外へ出て、`verify_diagnostic` の外側の捕捉で `unreadable: <型>: <文>` になる。
- 書き込み側の再開（`DiagnosticWriter._open`）は同じ `_load` を使う。署名と意味は変わらない。

### 3.3 API の契約

```python
def verify_diagnostic_bytes(data: bytes, head_raw: bytes | None, key: bytes,
                            record_id: str, scope: str, *,
                            max_diagnostic_bytes: int, max_head_bytes: int, max_lines: int,
                            required: Iterable[RequiredObservation] | None = None,
                            approved_empty: bool = False, run_id: str = "",
                            ) -> DiagnosticVerdict
```

- `verify_diagnostic` と同じ検証と同じ `DiagnosticVerdict`。`verify_diagnostic` と同じく**例外を投げない**。証明できないものは不完全。
- `head_raw is None`：呼び出し元が head を持たない。`no valid head` になる。
- 入力の契約（**解析の前に**検査する。失敗は不完全の判定で、問題は一つ、`rejected:` で始まる）：
  - `data` は `bytes`、`head_raw` は `bytes` か `None`、`key` は `bytes`。`bytearray` などは拒否する（key の型の誤りは、`verify_diagnostic` では `unreadable: TypeError: ...` になる。新しい API だけの違い）。
  - 各上限は `int`（`bool` を除く）で 1 以上。注入された値で、既定値はなく、どれも承認された本番の閾値ではない。
  - `len(data) <= max_diagnostic_bytes`、`len(head_raw) <= max_head_bytes`、`data.count(b"\n") <= max_lines`（完全な行。切れた最後の行はバイトの上限だけで制限する）。
- **上限は、呼び出し元がバイトを取得・確保したことを制限しない。**
- パーサの資源の失敗（深い JSON の入れ子）は、`verify_diagnostic` と同じ不完全の判定（`unreadable: RecursionError: ...`）。**C4 では振る舞いの違いはない**（C1 と違い、`verify_diagnostic` がもともと例外を投げないため）。
- key の長さは検査しない（`verify_diagnostic` も検査しないため、意味を保つ）。

### 3.4 変更したファイル

- `src/agent_core_supervisor/diagnostic.py`：149 行の追加、9 行の削除（削除はすべて、移した `_load` と `_verify` の行）【実験】。module の docstring に D89-C の段落を足した。
- `tests/unit/test_d89_c_diagnostic_bytes.py`（新しい。37 の試験）。

### 3.5 試験

- 古いものと新しいもの：20 の場合 × 10 の問い合わせで、`verify_diagnostic`（ファイル）と `verify_diagnostic_bytes`（同じバイト）の判定が**等しい**（`DiagnosticVerdict` の比較。rows を含む）。
  - 場合：正しい、切れた最後の行、解析できない行、壊れた行、object でない行、不正な MAC、非 ASCII の MAC（`TypeError` の経路）、切れた連鎖、genesis がない、末尾の欠け、head がない、空の head、JSON でない head、UTF-8 でない head、object でない head、キーの組が違う head、偽の head（seq の変更）、別の key の head、別の記録の head、前の行を指す head。
  - 問い合わせ：完全、別の記録、別の run、別の目録、目録なし、承認された空（完全）、承認されない空、目録なしで始めた scope、目録の外の観測、始まっていない scope。
  - 各場合で、古い判定が意図した問題を含むことも確かめる（空の比較にしない）。
- 深い入れ子：両方が同じ `unreadable: RecursionError` の判定。
- 上限は解析の前：module の `json` を、使えば失敗するものに置き換えて、`rejected:` の判定だけが返ることを確かめる。上限ちょうどは検証される。切れた最後の行は行に数えない。
- 不正な引数（8 通り）は例外を投げずに `rejected:` の判定。
- ファイルを使わない：module の `os`、`_read`、`_check`、`_load`、`diag_path`、`diag_head_path` を、使えば失敗するものに置き換えても、判定は古いものと等しい。
- パスの API：ない file の `unreadable: [Errno 2]`、私的でない head（0644）の `no valid head`、書き込み側の再開と続きの書き込みは変わらない。
- 突然変異の確認：`verify_diagnostic_bytes` が head を無視するように一時的に変えると、8 の試験が失敗した（試験は差を検出する）。変更は元に戻し、`cmp` で同じことを確かめた【実験】。

### 3.6 前と後の結果【実験】

| 実行 | UID 1000 | UID 0 |
|---|---|---|
| 実装の前（新しい試験） | 35 failed / 2 passed（すべて API がないことによる。収集の失敗なし） | 35 failed / 2 passed |
| 実装の後（新しい試験） | 37 passed | 37 passed |
| 互換の集合＋C1＋C4 | 413 passed | 413 passed |
| 突然変異（head を無視） | 8 failed / 29 passed | （実行していない） |

### 3.7 制限

- バイトが「ある時点のあるファイルのバイト」であることは確かめない（取得する側の責任）。
- 上限は解析する量だけを制限する。
- 本番の閾値は置いていない。

---

## 4. 互換のまとめ

| 既存の入口 | 結果 | 例外 | ロック | 根拠 |
|---|---|---|---|---|
| `SupervisorRecord.inspect` | 同じ | 同じ | 変えていない | 既存のコードは変えていない。21 の場合の比較【実験】 |
| `SupervisorRecord.inspect_locked` | 同じ | 同じ | 同じ（保持中は同じ誤り） | 同上 |
| `verify_diagnostic` | 同じ | 投げない（同じ） | もともとなし | 20×10 の比較、D59・D61・D63・D65 の互換の試験【実験】 |
| `DiagnosticWriter` の再開 | 同じ | 同じ | 変えていない | `_load` の署名と意味は同じ。再開の試験【実験】 |

- 明示する振る舞いの違いは、新しい API の入力の契約だけ：C1 の二点（2.5）と、C4 の型と上限の拒否（`rejected:`。3.3）。既存の入口の振る舞いの違いはない。
- 互換の集合（9 ファイル）：`test_d34_unit_stop_settings`、`test_d59_diagnostic_and_transition`、`test_d59_supervisor_timing`、`test_d61_corrections_a`、`test_d63_corrections_a`、`test_d63_corrections_b`、`test_d65_corrections_a`、`test_d65_corrections_b`、`test_sr01_deadline_supervisor`。

## 5. E-5 への影響【静的】

- 受入済みの範囲（OD-87-12）：コミット `893f4e64195df7d731fd60db331ed09986e9f721`、run `46296763971`、artifact `15323849764`。この受入は**その範囲のまま**で、D89 のコミットへ広げない。E-5 は再実行していない。
- `893f4e6` は A の基準の祖先である。`893f4e6` の時点では `diagnostic.py` は存在しない。`record.py` は `893f4e6` と A の基準ですでに違う（D89 より前のコミットによる）【実験】（`git rev-parse <commit>:<path>`）。
- D89 の変更は、受け入れた範囲のコードを変えない。`record.py` は追加だけ。`diagnostic.py` は読む側の内部の分割と追加で、書く側・supervisor・停止の経路は変えていない。
- よって、受け入れた E-5 の結果の意味は変わらない。D89 の後のコードについて E-5 の受入を主張しない。

## 6. 試験の環境・命令・時間の上限・後始末

- 環境【実験】：Linux 6.18.44、Python 3.12.3（各 worktree の固定の `.venv`）、pytest 9.2.0、ruff 0.17.6、mypy 1.20.2、import-linter 2.17、SQLite 3.45.1。
- UID：各試験の集合を、UID 1000（`setpriv --reuid=1000 --regid=1000 --clear-groups`、`env -i`）と UID 0（`uv run --offline`）の両方で実行した。euid は試験の中で記録した（`EUID 1000`・`EUID 0`）。
- 印：`-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。`-p no:cacheprovider`、`-B`。
- 時間の上限：外側の `timeout`（300〜900 秒）。試験の中の待ちはすべて 10 秒の上限。
- ファイルを指定して実行した。リポジトリ全体やディレクトリ全体の実行、資源を使い切る実験はしていない。
- 実行の一覧（最終）【実験】：

| 枝 | 集合 | UID 1000 | UID 0 |
|---|---|---|---|
| A | 影響の範囲（11 ファイル：D70・D72・D76・D81・D83 二つ・D85 三つ・D87・D89-A）＋互換の集合＋C1＋C4 | 592 passed | 592 passed |
| B | 影響の範囲（21 ファイル：`e6_trust`・`e6_replay`・`test_d87_a_lease` を使うもの。D83・D85 の回帰、D87、D89-A を含む） | 302 passed | 302 passed |
| B | 互換の集合＋C1＋C4 | 413 passed | 413 passed |
| B | D80 の元の二つ（`test_d75c_02_...`、`test_d73_05_...`） | 2 passed | 2 passed |

- 失敗の区別：赤の実行の失敗は、すべて試験の assertion か、まだない API の属性の誤りで、収集の失敗はない。
- 静的な検査【実験】：変更したファイルの `ruff check`・`ruff format --check`・`mypy` は問題なし。`PYTHONPATH=src lint-imports`：10 kept、0 broken。秘密の走査（`tools/secret_scan.py`、index と各コミット）：問題なし。
- 後始末：試験は `tmp_path` の中で作り、ディレクトリと記述子を閉じる（D89-A は ledger が空であることと記述子の数を確かめる）。突然変異の確認で一時的に変えた `diagnostic.py` は元に戻し、`cmp` で確かめた。作業の木はコミットの後に清潔。

## 7. していないこと

- CI、配置、実の環境での実行、有料の API、holdout への接続はしていない。
- E-5・E-6 は実行していない。
- C2（`read_at`）、C3（`acquire_lock_at`）、C5、C6、memfd の封印、UID と配置の変更、全体の予算、launcher の統合は実装していない。
- `transition.py`、書き込み側、記録とキーの形式、暗号、依存関係、CI、gate は変えていない。

## 8. 残る制限と未確認

- DR-1・DR-2 は開いたまま。C1・C4 は、照合済みのバイトを検証する部品だけで、それらのバイトの取得の安全（C2・C3）と封印（C6）がない限り、DR-1・DR-2 を解決しない。
- 本番の権威、実の launcher、本番の資格は未完了。
- HT-SQL-1 は別に追跡する。
- 独立の受入はない。

## 9. 推奨する C2・C3 の後続【提案】

- **C2 `read_at(dir_fd, name, what, *, limit)`**：`openat` に `O_RDONLY｜O_NOFOLLOW｜O_NONBLOCK｜O_CLOEXEC`。`fstat` で通常のファイル、`st_nlink == 1`、所有者、mode。上限を読み込みの**前と途中**で強制する（C1・C4 が制限しない取得の資源を制限する）。失敗のときは記述子を閉じてから誤りを投げる。
- **C3 `acquire_lock_at(dir_fd, record_name)`**：`openat` で lock を `O_NOFOLLOW` で開き、`flock(LOCK_EX｜LOCK_NB)`。開いた lock の `(st_dev, st_ino)` を呼び出し元へ返し、権威が保持の目録の inode と照合する。
- 順序：C2・C3 の試験を先に書き、C2 → C3 の順で追加だけの変更にする。C1・C4 は、C2 で取得したバイトをそのまま受け取れる。
- どちらもオーナーの許可（OD-87 の未承認の判断）を待つ。

## 10. 状態

- E-5：受入済み（`893f4e6`、run `46296763971`、artifact `15323849764` の範囲だけ）。
- SG-1：未受入。Phase 2：9/15。E-6：未受入。
- DR-1・DR-2：開いたまま。HT-SQL-1：別に追跡。
- 本番の権威、実の launcher、本番の資格：未完了。
- 独立の受入：なし。
