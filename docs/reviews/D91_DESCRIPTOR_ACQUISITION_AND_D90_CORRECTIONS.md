# D91：証拠の照合の訂正と記述子による取得（D91-A〜E）

> 文書の状態：**DRAFT**（独立の審査の前）　作成：2026-12-03　指示：D91
>
> - **D91-A**（D90-01、MEDIUM）：C1 の行の上限を、解析器が解析する行の数で数える。
> - **D91-B**（D90-02、LOW）：合成の処分の完了は、**確かめた不在**だけで決める。
> - **D91-C**：C4 の入力と資源の境界を固める（型、母集団の上限、範囲の実体化をしない）。
> - **D91-D（C2）**：`read_at`（`record.py` に追加だけ）。
> - **D91-E（C3）**：`acquire_lock_at`（`record.py` に追加だけ）。
> - 許可：OD-87-6（D90 の二つの訂正、C4 の入力の境界、C2・C3 の追加、直接の合成と互換の試験）、OD-87-12（E-5 の受入をその範囲のまま保つ。広げない。E-5 は実行しない）、OD-87-9（C3 だけ：ロックの競合は待たずに fail closed で拒否する。本番の並行の方針の全体ではない）。**ほかの OD-87 の判断は未承認のまま。** 本番の UID、脅威のモデルの境界、配置、数値の閾値は未承認で、方針と上限は呼び出し元が明示して渡す。
> - **変えていないもの**：`transition.py`、書き込み側、記録・キーの形式、暗号、依存関係、CI、gate。C5・C6、memfd、UID、配置、全体の予算、外部の worker の監督、launcher の統合は実装していない。C2・C3 は運用の利用者に接続していない。
> - **宣言しないもの**：本番の安全の完成、DR-1・DR-2 の解決、独立の受入、E-6 の受入、SG-1 の合格。
>
> **D93 での訂正（2026-12-04、`docs/reviews/D93_EVIDENCE_CORRECTIONS_AND_SQLITE_SNAPSHOT.md` 9 節）**：この文書の三つの記述は誤りだった。元の文を残し、その場所に【D93 訂正】の注を付けた。（1）4.2 の `verify_diagnostic_bytes` の署名の例（`max_record_bytes` と引数の順）、（2）4.3 の「照合の記憶と時間はこれらに比例する」という広すぎる記述、（3）1・11・12 節の C5・C6 の対応（D87 の定義では C5 が SQLite の snapshot の消費、C6 が統合した照合済みの証拠の所有・権威・不変の snapshot・寿命）。試験の結果（2.6・3.6・4.6・5.4・6.4・9 節）は変えていない。

## 0. 起点（凍結した基準）とコミット

| 項目 | SHA |
|---|---|
| A の基準（`impl/phase-2-evaluation`） | `f5123031944d33f2196edb9bec8b654b81901e81` |
| B の基準（`dev/weekend-e6-development`） | `ef5701a2d5c9eccd2b7e7a3d34e833095e1069a9` |
| main | `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c`（変えていない） |
| 設計の参照 | `39d929f7906b9afecfac653718cd5003ff2886f4`（変えていない） |

| 包 | A のコミット | B のコミット（`cherry-pick -x`、patch-id は A と一致【実験】） |
|---|---|---|
| D91-A | `3e1fe1e46c473d7c79d935c78787a2a18a8074de` | `229e6d1424c65067cf4e890a8c9157c88ebba180` |
| D91-B | `9a24f3fcb08ace7a8b0c4fb124808d630a47682b` | `3e750395835f0b09b3f2d0665eeb6fab46f5b725` |
| D91-C | `70de08aba6cf954a1572ab760fad4bf8ba7bbe9b` | `272f053f7add0edd4184dbe7b8e368e2bb8ef265` |
| D91-D | `aefed426df98c998d57821739d440d5aea490ef5` | `2ff685ad100866bc6b43b9ae63009316a3947886` |
| D91-E | `5b4a683f0a3222d0f0b5a395380789e9221ee9e0` | `557c20353a28b4ba8d7dab5abe9f4a9a10aed449` |

この文書と `docs/STATUS.md` は各枝の最後の文書のコミットに入る（その SHA は報告に書く）。この文書は A と B で同じバイト列である。

**凍結した D89 の写し**：`tests/support/frozen_d89/`（D91-A のコミット）に、凍結した D89 の `record.py` と `diagnostic.py` を `.py.txt` として置いた。読み込みの時に git の blob id（`record.py` `a32ef8b8e1c1b3d17eddcb243b2363bc2760ab4c`、`diagnostic.py` `4ab0905c3d1aa10b77471718aff3222f60c43c47`。A の基準の blob と同じ）を検査してから、別の名前のモジュールとして実行する。古いものと新しいものの比較はすべてこれを使う。

## 1. 用語の区別（この文書の主張の範囲）

| 区別 | 意味 | D91 で扱うもの |
|---|---|---|
| 純粋なバイトの検証 | 渡されたバイトを解析・照合する。ファイルを開かず、ロックせず、権威を持たない | C1（`verify_bytes`）、C4（`verify_diagnostic_bytes`）。D91-A・D91-C |
| 安全な記述子による取得 | 信頼したディレクトリの記述子から、一つの名前を、リンクを辿らず、上限の中で読む | C2（`read_at`）。D91-D |
| 協調的なロック | 同じ inode の `flock` を取る者どうしを排他にする | C3（`acquire_lock_at`）。D91-E |
| 不変の照合済みの snapshot | 照合したバイトが、使う時まで変わらないことの保証（封印） | **実装していない**（C6・memfd は範囲の外） |
| 本番の権威の全体 | 誰が何を照合済みとして使ってよいかの決定 | **実装していない**（C5・C6・launcher の統合は範囲の外） |

【D93 訂正】上の表の「本番の権威」の行は C5 を権威に数えていた。D87 の定義では、権威（照合済みの証拠の所有・承認・一回の消費・lease）は **C6** で、C5 は SQLite の journal の snapshot をパスなしで検証して読む部品である（権威を持たない）。

**最初の三つは、後の二つを成立させない。** C2 で読んだバイトは、読んだ時点の内容であり、その後の不変性を保証しない。C3 のロックは協調的で、ロックを取らない書き手を止めない。

## 2. D91-A（D90-01、MEDIUM）：C1 の行の数え方を解析器に合わせる

### 2.1 範囲

`SupervisorRecord.verify_bytes` の `max_lines` の検査だけ。形式、パスの API、MAC・鎖・記録の識別・head の検証は変えない。修復も切り詰めもしない。

### 2.2 再現した欠陥【実験】

- 解析器 `_load`（D21 から変えていない）は、最後の LF の次までのバイト（`good_end = data.rfind(b"\n") + 1`）を `bytes.splitlines` で分ける。`bytes.splitlines` は LF・CR・CRLF で行を終える。
- D89 の前検査は `data.count(b"\n")` だった。本物の署名付きの genesis と二つの event を単独の CR で区切ると、LF は一つ、完全な行は三つになる。凍結した D89 は `max_lines=1` でこれを通し、解析器は三行（event 二つ）を解析した。試験 `test_d91_a_the_d90_reproduction` で再現した（凍結した D89 の結果の event が 2 個）。
- この形式は既存のパスの API（`inspect`）でも受け入れられる（古い受入の形式なので変えない）。

### 2.3 実装

```python
def _complete_lines(data: bytes) -> int:
    good_end = data.rfind(b"\n") + 1
    return (data.count(b"\n", 0, good_end) + data.count(b"\r", 0, good_end)
            - data.count(b"\r\n", 0, good_end))
```

- **解析器と一致する理由**：`data[:good_end]` は LF で終わる（または空）。その中で `bytes.splitlines` が終える行の数は、LF の数＋CR の数−CRLF の対の数である（CRLF は一つの境界）。最後が LF なので、終わりに不完全な行は残らない。`good_end` より後のバイト（CR を含む）は部分の尾で、解析器は解析しない。部分の尾は `max_record_bytes` だけで制限される。
- 写しや分割をせずに数え、JSON の解析と行の配列の確保の**前**に検査する。
- `bytes.splitlines` は `\x0b`・`\x1c`・`\x85` などを境界にしない（`str.splitlines` と違う）。網羅の試験で確かめた。

### 2.4 変更したファイル

- `src/agent_core_supervisor/record.py`（`_complete_lines` の追加と `verify_bytes` の一行、docstring）
- `tests/support/frozen_d89/__init__.py`・`record.py.txt`・`diagnostic.py.txt`（凍結した写し）
- `tests/unit/test_d91_a_line_limits.py`（18 試験）

### 2.5 試験

D90 の再現、LF・CRLF・単独の CR・混在（二通り）で上限ちょうどは通り一つ超えは上限の誤り、部分の尾、空の入力と空の行（7 通り）、0〜6 バイトの全入力（6 文字の字母、55987 通り）で `_complete_lines` と `len(data[:good_end].splitlines())` の一致、上限の検査が JSON の解析より前（`json` を禁止の代理に置き換え）、MAC と head の検証が凍結した D89 とパスの API と同じ。

### 2.6 前と後の結果【実験】

| | UID 1000 | UID 0 |
|---|---|---|
| 訂正の前 | 14 failed / 4 passed | 14 failed / 4 passed |
| 訂正の後 | 18 passed（C1 の試験と合わせて 57 passed） | 同じ |

訂正の前の失敗の内訳：7 は `_complete_lines` がない（API がない）、**4 は `DID NOT RAISE SupervisorRecordLimitError`（振る舞いの欠陥）**、**1 は上限の前に `json.loads` を呼んだ（振る舞いの欠陥）**、1 は試験の側の誤り（部分の尾の試験で head のファイルを最後の head のままにしていた。`heads[1]` を書くように試験を直した。欠陥の証拠に数えない）。

### 2.7 互換と制限

- パスの API（`inspect`・`inspect_locked`）は変えていない。分けた形式ごとに新しいもの・凍結した D89・パスの API の結果が同じ【実験】。
- `verify_bytes` の違いは、行の数が `max_lines` を超える入力が上限の誤りになることだけ（D89 では通っていたもの）。
- 上限の値は呼び出し元が渡す（本番の値は未承認）。

## 3. D91-B（D90-02、LOW）：確かめた不在による処分の完了

### 3.1 範囲

合成の支援 `tests/support/e6_trust.py` の `_discard` だけ。製品のコードは変えていない。D87 の lease、D89 の一人の所有者の判断（ledger の mutex の中）、mutex の外での後片付けは変えない。

### 3.2 再現した欠陥【実験】

- D90：`_discard` は `os.path.lexists` で「証拠のディレクトリはない」と決めていた。`lexists` は調べられない時（例：証拠の根が検索の許可を失った時の EACCES）にも `False` を返す。所有者は除去を飛ばし、処分を完了と記録し、ディレクトリが残ったまま `release` が `True` を返した。
- UID 1000 で、証拠の根を `chmod 0o600` にして再現した（`test_d91_b_a_parent_without_search_permission_is_not_confirmed_absence`。訂正の前の失敗の文：「the disposal reported True while the directory remained」）。許可は `finally` で必ず戻す。
- **UID 0 では再現しない**：UID 0 はディレクトリの許可を迂回するので `os.lstat` は拒否されない。試験はその事実を出力して通常の完了を確かめる。特権の試験で再現したとは主張しない。注入の版（`os.lstat` が EACCES を投げる）は両方の UID で動く。

### 3.3 実装

- `_confirmed_absent(path)`：`os.lstat` が `FileNotFoundError` の時だけ `True`。成功は `False`。ほかの `OSError`（許可、I/O）はそのまま投げる（「判断できない」は不在ではない）。
- `_discard`：除去の前の判断と除去の後の確認の両方を `_confirmed_absent` で行い、`OSError` は問題の一覧へ入れて「残っている」として扱う。問題があれば `DisposalError`（「the evidence directory remains or its absence is not confirmed (a later release retries)」）で、ledger の状態は `failed` のまま残り、後の `release`／`close` が回復を一人で所有する。
- 処分に入った証拠は二度と再利用できない（正式の判定は `FAIL NOT_RETAINED`）。許可を戻すと、ちょうど一回の回復が `True` を返し、その後は `False`。

### 3.4 記述子の回復の限界

- 閉じるのに失敗した記述子は**二度と閉じない**：番号はすでに解放されて別の者に再利用されている可能性があるので、盲目的に再試行しない。回復の再試行は除去だけを再び試みる。
- 試験 `test_d91_b_a_descriptor_whose_close_failed_is_never_closed_again` で、閉じる試みが一回だけであることを確かめた（合成の失敗で開いたまま残った記述子は試験が自分で閉じる）。

### 3.5 変更したファイル

- `tests/support/e6_trust.py`（`_discard` と `_confirmed_absent`、docstring）
- `tests/unit/test_d91_b_disposal_completion.py`（6 試験。`test_d89_a_disposal` の補助を使う）

### 3.6 前と後の結果【実験】

| | UID 1000 | UID 0 |
|---|---|---|
| 訂正の前 | 4 failed / 2 passed | 3 failed / 3 passed（実の許可の試験は拒否されない分岐） |
| 訂正の後 | 6 passed。D87・D89-A と合わせて 28 passed。A の影響の範囲＋D91-B で 185 passed | 同じ |

訂正の前の失敗はすべて振る舞いの欠陥（`True` が返った、`DisposalError` でなかった）。

### 3.7 後始末と失敗の振る舞い

- 一人の所有者の判断は ledger の mutex の中、除去は mutex の外（試験で、除去の最中に mutex が空いていることを確かめた）。重なった回復は `DisposalInProgressError`。
- 許可の変更は `finally` で必ず戻す。

## 4. D91-C：C4 の入力と資源の境界

### 4.1 範囲

`src/agent_core_supervisor/diagnostic.py` の `verify_diagnostic_bytes` と、照合の内部の連続性の検査。鍵の意味、approved-empty・記録・scope・run・episode・coverage の意味は変えない。

### 4.2 API の契約

```python
verify_diagnostic_bytes(data, head_raw, key, *, record_id, scope, run_id,
    approved_empty, required, max_record_bytes, max_head_bytes, max_lines,
    max_required) -> DiagnosticVerdict
```

- **署名の変更**：必須のキーワード `max_required: int` を加えた（呼び出し元が注入する上限。本番の値は未承認）。`required` の型は `list[RequiredObservation] | tuple[RequiredObservation, ...] | None`。
- 拒否は既存の `DiagnosticVerdict` の契約（`rejected: ...` の問題）で返す。順序：
  1. data・head・key の型、上限が正の int、`record_id`・`scope`・`run_id` が `str`。
  2. `approved_empty` は本物の `bool`（`type(x) is bool`。`0`・`1`・`None`・`"true"` などは拒否）。
  3. `required` は `None`、`list`、`tuple` のどれか（反復子・生成器・集合・辞書などは拒否。反復子は消費しない）。
  4. 母集団の数が `max_required` を超えれば、要素を実体化する**前**に拒否。
  5. 要素は正確に `RequiredObservation`（部分クラスは拒否）、`kind`・`target` は `str`、`episode`・`site` は `str` か `None`、`count` は `int`、`fields` は `str` の `tuple`。
- 渡された `list` は、母集団の数の検査の後、要素の検査の前に `tuple` に写す（その後に呼び出し元が変えても影響しない）。
- 有限の母集団：`list`・`tuple` は有限で、数は `len` で上限の前に分かる。

【D93 訂正】上の署名の例は実際の署名と違っていた（`max_record_bytes` は C1 の `SupervisorRecord.verify_bytes` の引数で、C4 には無い。位置引数とキーワード引数の区別と順も違う）。D91 の時点の実際の署名は次のとおり（D93 でも署名は変えていない）：

```python
verify_diagnostic_bytes(data, head_raw, key, record_id, scope, *,
    max_diagnostic_bytes, max_head_bytes, max_lines, max_required,
    required=None, approved_empty=False, run_id="") -> DiagnosticVerdict
```

また、上の「数の検査の後、要素の検査の前に `tuple` に写す」は二つの操作で、その間に呼び出し元の `list` が大きくなると、上限を超える母集団が判定に使われた（D92-01、MEDIUM）。D93-A で、引数の検査の中の一回の切り出し（最大 `max_required + 1` 個）に改め、検査と判定は同じ不変の `tuple` だけを使う（D93 文書 2 節）。

### 4.3 範囲の実体化をしない

- D89 の `_judge` は、認証済みの行の番号の範囲（begin と seal の `submitted`）から `range` の list を作って比べていた。認証済みの値が `10**15` なら、その大きさの list を作ろうとする。
- D91：`_contiguous(numbers, n_from, n_to)` で、範囲の長さと実際の行の数を先に比べ、一致する時だけ並べた番号を順に確かめる。確保は実際の行の数に比例する。
- 解析の増幅・記憶・時間の上限：入力のバイト（`max_record_bytes`・`max_head_bytes`）、行（`max_lines`）、母集団（`max_required`）が上限で、照合の記憶と時間はこれらに比例する。**これは照合全体の予算ではない**（全体の予算は未承認）。

【D93 訂正】上の文は広すぎ、引数の名も誤り（C4 は `max_diagnostic_bytes`）。正しくは次を区別する：

| 種類 | C4 で制限するもの | 制限しないもの・注意 |
|---|---|---|
| 入力のバイトの上限 | `max_diagnostic_bytes`・`max_head_bytes`（超えれば解析の前に拒否） | 呼び出し元が持つバイトの確保そのもの |
| 母集団の上限 | `max_required`（D93-A で取得も `max_required + 1` 個まで） | 要素の中の文字列の長さ（型だけを検査） |
| 行の上限 | `max_lines` | — |
| 解析の増幅 | 各行は JSON として解析する。記憶はバイトの数に比例するが、係数は 1 ではない（Python のオブジェクトの大きさ）。係数は測っていない | 係数の上限・測定 |
| 掛け算の照合の費用 | — | 要求の各要素について観測の全体を走査するので、時間は概ね「要求の数 × 観測の行の数」に比例する（`_judge` の `for need in wanted` の中の走査）。入力の上限に比例はしない |
| SQLite の処理の費用 | C4 は SQLite を使わない | C5 の `quick_check` などは DB の大きさに比例する（D93 文書 6.6 節） |
| プロセスの記憶と期限 | — | **強制しない**。プロセス全体の記憶の上限と期限の監督は、外部の監督（未承認の OD-87、C6 の後の統合）の範囲 |

### 4.4 互換（凍結した D89 との比較）【実験】

- パスの API `verify_diagnostic`：20 の変異×10 の問い合わせで、新しいものと凍結した D89 の判定が同じ。
- 型の不正な入力を古いパスの API に渡した時の振る舞いも凍結した D89 と同じ（古い振る舞いは変えない）。
- 再署名した認証済みの行での連続性の 8 通りで、新しいものと凍結した D89 が同じ。**古いものの寛容さ**：番号が `2.0`（float）の行と、begin の番号が `True`（bool）の場合は、D89 でも新しいものでも「完全」と判定される。これは D89 からの既存の振る舞いで、D91 では変えずに記録した（直すなら別の許可が要る）。
- **意図した違い（一つだけ）**：認証済みの範囲が実体化できないほど大きい場合（試験は `10**15`）。凍結した D89 は巨大な list を作ろうとする（記憶の枯渇か極端な時間。試験では実行していない）。D91 は「rows are missing or repeated between the begin and the seal」の問題を返す（どちらも不完全の判定）。記憶の頂点は 4 MiB 未満【実験】（`tracemalloc`）。
- 既存の D89-C の試験の調整：`max_required` が必須になったので、`LIMITS` に `"max_required": 64`、上限ちょうどの辞書に `"max_required": len(REQ)` を加え、不正な引数の呼び出しに `max_required=` を渡した。assertion は弱めていない。

### 4.5 変更したファイル

- `src/agent_core_supervisor/diagnostic.py`
- `tests/unit/test_d89_c_diagnostic_bytes.py`（署名の調整だけ）
- `tests/unit/test_d91_c_diagnostic_inputs.py`（63 試験）

### 4.6 前と後の結果【実験】

| | UID 1000 | UID 0 |
|---|---|---|
| 訂正の前 | 76 failed / 24 passed | 同じ |
| 訂正の後 | 100 passed。互換の集合＋C1・C4＋D91-A＋`test_d85_a_diag` で 505 passed | 同じ |

訂正の前の失敗の内訳：74 は未知のキーワード `max_required` の `TypeError`（API がない。D89-C の調整した 35 と D91-C の 39）。2 は、試験を書いた時の予想（float と bool の番号は不完全になる）が凍結した D89 の事実と違ったもの。凍結した D89 と同じであることがこの試験の契約なので、予想を事実に合わせ、古いものの寛容さとして 4.4 に記録した。注意：`max_required` がないことで先に失敗したため、`approved_empty` などの振る舞いの欠陥は、訂正の前に個別には赤として示されていない。突然変異の確認：`_contiguous` の長さの検査を外すと 5 試験が失敗する（戻して `cmp` で確かめた）。

## 5. D91-D（C2）：`read_at`

### 5.1 API の契約

```python
read_at(dir_fd, name, what, *, limit, policy, expected=None, dir_identity=None) -> AcquiredBytes
FileIdentity(dev: int, ino: int)
OwnershipPolicy(uid: int, forbidden_mode: int)   # uid >= 0, 0 <= forbidden_mode <= 0o7777
AcquiredBytes(data, identity, size, mtime_ns, ctime_ns)
```

順序：

1. `dir_fd` は int で、`fstat` できるディレクトリ、`dir_identity` があればその `(st_dev, st_ino)`。`name` は一つのパスの要素（`""`・`.`・`..`・`/`・NUL は `ValueError`、`str` 以外は `TypeError`）。`limit` は正の int。`policy`・`expected` の型。
2. 項目を `os.stat(name, dir_fd=, follow_symlinks=False)` で調べる。ない・リンク・通常のファイルでない（ディレクトリ・FIFO など）は、**開く前に**拒否。
3. `O_RDONLY｜O_NOFOLLOW｜O_NONBLOCK｜O_CLOEXEC｜O_NOCTTY` で `dir_fd` 相対に開く（ELOOP はリンク）。
4. `fstat`：通常のファイル、調べた項目と同じ inode（違えば「開く間に置き換えられた」）、`st_nlink == 1`、所有者が `policy.uid`、`policy.forbidden_mode` の bit がない、`expected` があればその inode。
5. 大きさが `limit` を超えれば読む前に上限の誤り。
6. 読む：毎回 `min(64 KiB, limit + 1 − 読んだ量)` を求め、短い読みを繰り返す。`limit` を超えて読めたら「読む間に `limit` を超えて増えた」。
7. 読んだ後：項目をもう一度調べて同じ inode（違えば・なければ「読む間に置き換えられた」）。`fstat` で inode・nlink・大きさ・読んだ量・`mtime_ns`・`ctime_ns` が読む前と同じ（違えば「読む間に変わった」）。

### 5.2 記述子の所有

- `dir_fd` は借りたもので、**決して閉じない**。
- `read_at` が開いた記述子は、成功でも失敗でも `finally` で閉じる。呼び出し元へ記述子は渡さない（返すのはバイトと識別だけ）。

### 5.3 前提と保証しないこと

- **信頼したディレクトリ**：`dir_fd` のディレクトリは、信頼しない者が書けないこと（項目の置き換えや作成ができないこと）が前提。この関数はそれを強制しない。
- **書き手の協力**：読む間の変化は、大きさ・時刻・inode の比較で**検出する**が、同じ大きさと時刻で内容を書き換える者（時刻を戻せる者）は検出できない。不変性は C6（封印）の範囲。
- **時間の上限は主張しない**：非ブロックで開くが、通常のファイルの読みは遅い記憶装置で遅れることがある。厳密な期限は主張しない。
- デバイスのノードは作らず、環境の制限も迂回しない。socket の場合は、試験の環境が socket の作成を禁止している（「network access is blocked in Agent Core tests」）ので、試験から外した（ディレクトリと FIFO の場合で、開く前の拒否を確かめた）。
- 運用の利用者には接続していない。

### 5.4 変更したファイルと結果【実験】

- `src/agent_core_supervisor/record.py`（追加だけ）、`tests/unit/test_d91_d_read_at.py`（38 試験。fixture は試験の後に開いた記述子の数が同じで `dir_fd` が開いたままであることを確かめる）。
- 前：37 failed / 1 passed / 2 errors（すべて API がない）。後：38 passed。D91-A・C1 と合わせて 95 passed。互換の集合＋D91-D（UID 1000）で 375 passed。両方の UID で同じ。

## 6. D91-E（C3）：`acquire_lock_at`

### 6.1 API の契約

```python
acquire_lock_at(dir_fd, record_name, *, policy, expected=None, dir_identity=None) -> RecordLock
```

- **ロックのファイル名**：`record_name + ".lock"`（`lock_path` と同じ規則）。`record_name` とロックの名前はどちらも一つのパスの要素。
- **既存と作成**：ロックのファイルは**既に存在しなければならない**（パスの API／`SupervisorRecord.create` が作る）。ないなら「the record lock is missing」で、作らない。
- **期待する識別**：`os.stat(..., follow_symlinks=False)` で調べ、通常のファイルで、`O_RDONLY｜O_NOFOLLOW｜O_NONBLOCK｜O_CLOEXEC｜O_NOCTTY`（`O_CREAT`・`O_TRUNC`・`O_APPEND` なし）で開き、`fstat` で調べた項目と同じ inode、`st_nlink == 1`、所有者が `policy.uid`、`policy.forbidden_mode` の bit がない、`expected` があればその inode。内容は読み書きしない（試験で内容・大きさ・`mtime_ns` が変わらないことを確かめた）。
- **ロック**：`flock(LOCK_EX｜LOCK_NB)`。競合は待たずに `SupervisorRecordBusyError("another holder holds the record lock")`（OD-87-9）。そのほかの `OSError` は `SupervisorRecordError`。ロックの後、項目がまだロックした inode を指すことを確かめる（違えば・なければ「the record lock was replaced while it was acquired」）。
- **記述子の所有**：`dir_fd` は借りたもので閉じない。失敗のときは、この呼び出しが開いた記述子だけを閉じる（それでそのロックも外れる）。その close も失敗した時は、元の誤りに注記して投げる（握りつぶさない）。他の保持者のロックには触れない（`flock` を外すのは自分の記述子を閉じることだけ）。
- **寿命と解放の責任**：成功すると `RecordLock` だけが記述子を所有する。記述子は公開しない（`fd`・`fileno` はない）。複製・pickle はできない（`TypeError`）。所有の移譲（detach）はない。`release()` は一回だけ閉じる（冪等、thread-safe）。close が失敗したら解放済みとして記録し、誤りを報告して再試行しない。`with` で使える。暗黙の解放（GC の時の close）はしない：解放は保持者の責任。
- **識別の維持**：`RecordLock.identity` はロックした inode。`verify_named(dir_fd, *, dir_identity=None)` は、項目がまだその inode を指すことを確かめる（違えば「the record lock is no longer named by its entry」）。
- **誤り**：型の誤りは `TypeError`、名前は `ValueError`、ディレクトリ・項目・識別・所有者・mode・ロックの失敗は `SupervisorRecordError`、競合は `SupervisorRecordBusyError`。

### 6.2 協調的なロックの限界

- `flock` は inode ごとで協調的。**同じ名前の二つの異なる inode は互いに排他しない**。試験 `test_d91_e_a_replaced_lock_file_is_another_lock`：元の inode をパスの API で保持したまま、ロックのファイルを別の inode に置き換えると、`expected` なしの `acquire_lock_at` は新しい inode を取れてしまう（両方が「ロックを持つ」）。`expected`（保持していた識別）を渡すと拒否される。
- よって、保護する期間の全体で、ロックの識別（`expected`、`RecordLock.identity`、`verify_named`）を保持する必要がある。ロックのファイルの置き換えには信頼したディレクトリへの書き込みが要り、それを防ぐのは前提（5.3）で、この関数ではない。
- これは C3 のための非ブロックの拒否で、本番の並行の方針の全体ではなく、権威も与えない。

### 6.3 試験（27）

パスのロックが C3 を止める・C3 がパスの API（`acquire_lock`・`SupervisorRecord.open`・`inspect`）を止める、独立の二つの試み、解放と再取得、`release` の一回・冪等・4 スレッドで close が一回、close の失敗は報告して再試行しない、記述子の非公開と複製の禁止、保持した inode の識別、置き換えたロック（上記）、後の置き換えを `verify_named` が検出、ロックの後の置き換え（`fcntl` の代理で注入）は拒否して何も保持しない、`flock` の EIO で記述子を閉じる、ファイルを作らず変えない、所有者・mode・リンクの数、リンク・壊れたリンク・ディレクトリ・FIFO、7 通りの不正な名前、不正な引数とディレクトリ、読み込みだけの非ブロックの開き方。fixture は試験の後の記述子の数と、`dir_fd` が開いたままであることを確かめる。

### 6.4 変更したファイルと結果【実験】

- `src/agent_core_supervisor/record.py`（追加だけ：`RecordLock`、`acquire_lock_at`、`import threading`）、`tests/unit/test_d91_e_lock_at.py`。
- 前：26 failed / 1 passed（すべて API がない）。後：27 passed（両方の UID）。突然変異の確認：ロックの後の項目の再確認を外すと、ロックの後の置き換えの試験が失敗する（戻して `cmp` で確かめた）。
- D87 の lease と D89 の処分の試験は変えずに通る（A の影響の範囲に含む）。C6 と権威の統合はしていない。

## 7. 互換のまとめ（凍結した D89 との比較）

| 既存の入口 | 結果 | 根拠 |
|---|---|---|
| `SupervisorRecord.inspect`・`inspect_locked`・`open`・`create` | 同じ | 既存のコードは変えていない（`verify_bytes` の一行だけ）。分けた形式で凍結した D89 と比較【実験】 |
| `acquire_lock`・`lock_path`（パスのロック） | 同じ | 変えていない。C3 と同じロックを競合することを試験 |
| `verify_diagnostic` | 同じ（実体化できない巨大な認証済みの範囲だけ、4.4 の意図した違い） | 20×10 の比較、型の不正な入力、連続性の 8 通り【実験】 |
| `DiagnosticWriter` の再開 | 同じ | `_load` は変えていない。互換の集合 |
| `SupervisorRecord.verify_bytes`（C1） | 行の上限だけ違う（2.7） | D91-A |
| `verify_diagnostic_bytes`（C4） | 署名に `max_required` を追加、入力の型と母集団の拒否（4.2） | D91-C |

互換の集合（9 ファイル）：`test_d34_unit_stop_settings`、`test_d59_diagnostic_and_transition`、`test_d59_supervisor_timing`、`test_d61_corrections_a`、`test_d63_corrections_a`、`test_d63_corrections_b`、`test_d65_corrections_a`、`test_d65_corrections_b`、`test_sr01_deadline_supervisor`。

## 8. E-5 への影響【静的】

- 受入済みの範囲（OD-87-12）：コミット `893f4e64195df7d731fd60db331ed09986e9f721`、run `46296763971`、artifact `15323849764`。この受入は**その範囲のまま**で、D91 のコミットへ広げない。E-5 は実行していない。
- `893f4e6` の時点で `diagnostic.py` は存在しない。`record.py` は `893f4e6` と D89 の基準ですでに違う【実験】。
- D91 の製品の変更は `record.py`（C1 の行の数え方の一行と追加だけの C2・C3）と `diagnostic.py`（C4 の入力の境界と連続性の検査の内部）。supervisor の停止の経路、書き込み側、`transition.py` は変えていない。D91-B は合成の支援だけ。
- 影響：受け入れた E-5 の結果の意味は変わらない。D91 の後のコードについて E-5 の受入を主張しない。D91 の変更が E-5 の範囲のコードの振る舞いに及ぶとすれば、`verify_diagnostic` の実体化できない巨大な範囲の場合（4.4）だけで、これは E-5 の記録の大きさでは起こらない【静的・推論】。確かめるには E-5 の再実行（別の許可）が要る。

## 9. 試験の環境・命令・結果

- 環境【実験】：Linux 6.18.44、Python 3.12.3（各 worktree の固定の `.venv`）、pytest 9.2.0、ruff 0.17.6、mypy 1.20.2、import-linter 2.17、SQLite 3.45.1。
- UID：UID 1000（`setpriv --reuid=1000 --regid=1000 --clear-groups`、`env -i`）と UID 0（`uv run --offline`）。euid は試験の中で記録した（各包の `the_effective_uid_is_recorded`、実行の出力の `EUID 1000`・`EUID 0`）。
- 印：`-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`、`-p no:cacheprovider`、`-B`。外側の `timeout`（120〜1800 秒）。試験の中の待ちは 10 秒の上限。
- ファイルを指定して実行した。リポジトリ全体・ディレクトリ全体の実行、資源を使い切る実験、E-5・E-6 はしていない。
- 最終の実行【実験】：

| 枝 | 集合 | UID 1000 | UID 0 |
|---|---|---|---|
| A | 影響の範囲（11：D70・D72・D76・D81・D83 二つ・D85 三つ・D87・D89-A）＋互換の集合（9）＋C1（`test_d89_b_record_bytes`）＋C4（`test_d89_c_diagnostic_bytes`）＋D91 の 5 ファイル（27 ファイル） | 744 passed | 744 passed |
| B | 影響の範囲（22：`e6_trust`・`e6_replay`・`test_d87_a_lease` を使うもの、D91-B を含む）＋互換の集合＋C1＋C4＋D91 の 5 ファイル（37 ファイル） | 867 passed | 867 passed |
| B | D80 の元の二つ（`test_d75c_02_...`、`test_d73_05_...`） | 2 passed | 2 passed |

- 静的な検査【実験】：変更したファイルの `ruff check`・`ruff format`・`mypy` は問題なし（両方の枝）。`PYTHONPATH=src lint-imports`：10 kept、0 broken（両方の枝）。秘密の走査（`tools/secret_scan.py`、index と各コミット）：問題なし。
- 後始末：試験は `tmp_path` の中で作り、記述子を閉じる（fixture が記述子の数を確かめる）。許可の変更は `finally` で戻す。突然変異で一時的に変えたファイルは戻して `cmp` で確かめた。

## 10. していないこと

- CI、配置、実の環境での実行、有料の API、holdout への接続はしていない。E-5・E-6 は実行していない。
- C5、C6、memfd、UID、配置、全体の予算、外部の worker の監督、launcher の統合は実装していない。C2・C3 を運用の利用者に接続していない。
- `transition.py`、書き込み側、記録・キーの形式、暗号、依存関係、CI、gate は変えていない。

## 11. 残る制限と未確認

- DR-1・DR-2 は開いたまま。C1〜C4 は照合済みのバイトの不変性（C6）と権威（C5）を与えないので、DR-1・DR-2 を解決しない。
  - 【D93 訂正】権威は C5 ではなく **C6** の範囲（不変性と同じく C6）。C5 は SQLite の snapshot の消費で、権威を持たない。結論（DR-1・DR-2 は開いたまま）は変わらない。
- C4 の float と bool の番号の寛容さ（4.4）は D89 からの既存の振る舞いで、変えていない。
- UID 0 では親のディレクトリの許可による EACCES は再現しない（3.2）。
- socket の項目は環境の制限で試験していない（5.3）。
- 本番の権威、実の launcher、本番の資格は未完了。HT-SQL-1 は別に追跡する。独立の受入はない。

## 12. 推奨する C5・C6 の後続【提案】

- **C6（不変の snapshot）**：C2 で読んだバイトを memfd に写して封印（`F_SEAL_WRITE｜F_SEAL_GROW｜F_SEAL_SHRINK｜F_SEAL_SEAL`）し、照合と使用で同じ封印済みの記述子を使う。C1・C4 はその内容を検証する。
- **C5（権威）**：C3 のロックの識別（`RecordLock.identity`）と C2 の `AcquiredBytes.identity` を、保持の目録の inode と照合し、照合済みの結果を一回だけ消費する。
- 順序：試験を先に、C6 → C5 の順に追加だけの変更にする。どちらもオーナーの許可（未承認の OD-87）を待つ。

【D93 訂正】上の C5・C6 の対応は D87 の定義と違っていた。D87（3.6 節の表）の定義は：

- **C5**：`sqlite_journal.py` の `SqliteJournal.open_verified_bytes`。記憶の中の SQLite の journal の snapshot を、パスなしで `open_read_only` と同じ検証で読む。権威・封印・lease を持たない。D93-E で隔離して実装した（D93 文書 6 節）。
- **C6**：統合した照合済みの証拠の部品。C2 の取得・C3 のロックの識別・上限つきの不変の snapshot（封印した memfd の候補）・封印の確認・C1／C4 の照合・C5 の消費・記録と目録の結び付け・信頼できる承認と権威の識別・一回の消費・使用中の lease・処分と後始末・使用の後の検出・全体の予算・外部の期限の監督。上の「C6（不変の snapshot）」と「C5（権威）」の内容は、どちらも C6 の一部である。
- 順序も D87 の 674 行のとおり C5 → C6。C6 は実装していない（D93 文書 8 節に設計と試験の仕様）。

## 13. 状態

- E-5：受入済み（`893f4e6`、run `46296763971`、artifact `15323849764` の範囲だけ）。
- SG-1：未受入。Phase 2：9/15。E-6：未受入。
- DR-1・DR-2：開いたまま。HT-SQL-1：別に追跡。
- 本番の権威、実の launcher、本番の資格：未完了。
- 独立の受入：なし。
