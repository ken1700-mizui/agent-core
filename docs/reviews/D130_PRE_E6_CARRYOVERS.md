# D130：E-6 の前の持ち越し 3 つ（B5-recheck2・正式の単位での supervisor 無しの診断の拒否・ほかの adapter の期限）

> 文書の状態：**DRAFT**（開発の側の記録。独立の審査は受けていない）。D128 の文書（`docs/reviews/D128_B5_FIXES.md`、11 章が D129）の続き。D131（2026-12-15、B5-recheck3 の直し）は 9 章に追記し、3.1・3.2・8 章にも D131 の注を入れた。
> 作成：2026-12-14（Claude Code ①、main-dev）
> 対象：A `impl/phase-2-evaluation`、B `dev/weekend-e6-development`
> 凍結の木：A `71805fe`、B `47d16fc`（始める前に remote の A・B がこの SHA のままであることを確かめた）
> 入力：D130 の指示文（`evid/instruction/D130_instruction.txt`）。Codex の B5-recheck2 の報告そのものは、この会話では受け取っていない。指示文に書かれた指摘の要約だけを使った（全文との照合はしていない）。W-C11〜13 の中身の文書もこの木には無い（STATUS 1.3 のとおり）。
> 費用 $0。CI・有料 API・本物のモデル・外部 VM・E-5/E-6 の実行・特権の試験・PR はしていない。秘密は書いていない。守るクラス `_Gate`・`tests/prototypes/c6_foundation`・`e6_c6.py`・`e6_trust` の判定の規則・`e6_evidence`（`RunAdapter` の protocol など）は変えていない（6 章）。

確かめた事実と推測を分けて書く。推測や未確認のものは、そう書く（7 章）。

## 0. まとめ

| 指示 | したこと | 置き場所 |
|---|---|---|
| 1. B5-recheck2（中）：重なる 2 つの読み取りで登録が上書きされ BUSY を見失う | kill の観測器ごとに lock を持つ登録（`_Slot`）に変えた。読み取りを**始める前に**「残っていないか確かめて登録する」を lock の中で一度に行う。1 つの観測器で同時に走る読み取りは 1 つだけ（2 つ目はすぐ断る）。登録を外すのは、その読み取りの thread が終わった時だけ | B `tests/support/e6_coordinator.py` |
| 2. `--diagnostics-without-supervisor` | 正式の単位（collector の出どころが `real`）では、run adapter に P2 の起動の引数を尋ね（`p2_launch()`、期限付き）、P2 の `main` と同じ parser で読んで、supervisor 無しの診断の形・supervisor の無い形なら**始めで BLOCKED**。起動の引数が分からない時も BLOCKED。正式でない run は今までどおり（尋ねもしない）。P2 の `main` も変えていない | A・B `src/agent_core_broker/launch_args.py`（新しい）・`__main__.py`（同じ）、B `e6_coordinator.py`・`e6_fakes.py` |
| 3. ほかの adapter の期限 | kill の観測器と同じ期限の包み（別の thread、10 秒、遅い答えは捨てる）を、戻らないと run が終わらなくなる呼び出しに広げた。一覧は 3.2。期限切れは collection の失敗（case は集まらない、run は合格にならない）で、理由に adapter と呼び出しの名を残す | B `e6_coordinator.py` |

- 赤 → 直し → 変異（A 6 個、B 28 個、両 UID で全部 KILLED。5.1）→ 全体の回帰（A・B、両 UID、clone の中、wrapper 経由）→ 静的な検査 → 秘密の検査。4〜5 章。
- 判断を仰ぐ点は 8 章。

## 1. 指示 1：B5-recheck2（重なる読み取り）【確認済み】

### 1.1 何が開いていたか（凍結の木 B `47d16fc`）

- D129 の登録（`_READINGS_OUT: dict[int, Thread]`）は、読み取りが**期限を過ぎた後に**だけ書かれていた（`_note_reading_out`）。始める前の確かめ（`_reading_out`）と登録の間に lock の一続きが無かった。
- そのため同じ観測器への 2 つの読み取り（2 つの wrapper、または重なる 2 つの run）が、どちらも「残っていない」と見て両方とも観測器を呼べた。両方が期限を過ぎると、後の thread が登録を上書きし、後の呼び出しが戻った時に登録が消えて、先の呼び出しが残っていても観測器は空きに見えた（正式の計画が BLOCKED にならない）。
- 凍結の木で、新しい試験 L-1〜L-5 はすべて失敗した（4 章）。

### 1.2 直しの形

- `_Slot`（観測器ごと：`lock` と、出ている読み取りの `thread`）。表 `_READINGS_OUT` は `id(観測器) → _Slot`。表そのものは `_READINGS_LOCK` で守る（D129 の試験が名前 `_READINGS_OUT` を読むので名は残した）。
- `_claim(observer, thread)`：表の lock と slot の lock の中で、`thread` が空なら自分を登録して True、空でなければ False。**確かめと登録が一度**。
- `_call_limited`：thread を作る → `_claim`（失敗ならすぐ `READING_OUT` の失敗。観測器は呼ばない）→ start（start の失敗なら登録を外す）→ `join(期限)` → 期限切れなら失敗。読み取りの thread は `finally` で `_release(observer, 自分)`。
- `_release(observer, thread)`：slot の `thread` が**その thread の時だけ**外す（ほかの thread の終わりでは外れない）。
- `_reading_out(observer)`：slot に thread があるか（期限の中か外かを問わない）。`run_e6` の始めの判定（D129：正式の計画は `KILL_OBSERVER_BUSY` で BLOCKED、ほかの run は観測器を尋ねない）はこれを使うので、**期限の中で走っている読み取りでも**後の run には「残っている」と見える。
- 遅い答え（期限を過ぎて戻った答え）は、呼んだ側がもう失敗を受け取っているので捨てられる（D128 のまま）。

## 2. 指示 2：正式の単位で `--diagnostics-without-supervisor` を拒む【確認済み（偽物の上）】

### 2.1 形

- src（A・B で同じ。`diff -rq src` で差 0）：P2 の引数の parser を新しい module `agent_core_broker.launch_args`（`parser()`）に出し、`__main__.main` はそれを使う（`main` の動きは同じ）。同じ module の関数 `supervision_problem(argv)` は、P2 の起動の引数（program の後、`main` が受ける形）を**同じ parser で**読み、正式の run に使えない理由を返す（使えるなら None）。
  - `serve` でない → `NOT_SERVE`
  - parser が受けない（未知の引数、必須の欠け、`--help` など）→ `UNPARSED`（何も表示しない、exit しない）
  - `--diagnostics-without-supervisor`（parser が許す略記 `--diag` なども同じ）→ `WITHOUT_SUPERVISOR`。supervisor の引数が一緒にあっても拒む
  - `--supervisor-socket`・`--supervisor-key-file`・`--supervisor-uid` のどれかが無い → `NO_SUPERVISOR`
- coordinator（B）：正式の計画（`trust.provenance == "real"`）で run adapter が欠けていなければ、`_p2_supervision(run_adapter)` を始めで行う。`p2_launch()` を期限（`ADAPTER_CALL_LIMIT_S`、10 秒）の中で尋ね、
  - 無い・失敗・期限切れ・文字列の list でない → `E6_P2_LAUNCH_UNKNOWN: <型>: <理由>`
  - `supervision_problem` が理由を返す → `E6_P2_WITHOUT_SUPERVISOR: <理由>`
  - どちらも、kill の観測器の BUSY と同じ形の BLOCKED の報告（走れる case はすべて `blocked`、理由は同じ）。collector は作らず、`finish` も呼ばない（何も始まっていない）。
- 正式でない run は `p2_launch` を尋ねず、今までどおり（診断の形の P2 でも止めない）。P2 そのもの（`main`）も診断の形で今までどおり起動できる（S-5、既存の `os_world` の試験）。
- 偽物：`FakeRun.p2_launch()` は supervisor 付きの引数（`e6_fakes.SUPERVISED_P2`）を返す。`p2_args` で変えられる。

- 最初は `__main__` の中に置いたが、全体の回帰で D121 の決まり（`test_d121_e6_no_cli_serve.py`：E-6 の部品は broker の CLI を実行も import もしない。D120 の決定 4、持ち主の決定）に触れた（coordinator が `agent_core_broker.__main__` を import した）。試験は変えず、parser と確かめの関数を `launch_args` に移した（coordinator は `launch_args` だけを import し、CLI は import しない）。5.2 に記録。

### 2.2 決めたこと（8 章で判断を仰ぐ）

- `p2_launch` は run adapter の**任意の**method として `getattr` で探す。`e6_evidence.RunAdapter` の protocol（守る部品）には足していない。
- P2 の起動の引数の出どころは run adapter の申告。実の VM の adapter は P2 の process の `/proc/<pid>/cmdline` を読む形を想定している（未作成。7 章）。

## 3. 指示 3：ほかの adapter の期限【確認済み（偽物と real world の上）】

### 3.1 形

- `_TimeLimitedCalls(inner, label, methods)`：一覧の method の呼び出しを、それぞれ別の daemon thread で走らせ、`ADAPTER_CALL_LIMIT_S`（10 秒、実の秒）で打ち切る（`AdapterCallTimeoutError`：`the adapter's call passed its time limit: <adapter>.<method> (10 s)`）。method の取得も呼び出しの thread の中（D129 G の形）。ただし adapter がその名を `__getattr__` で作る時、「あるか」を確かめる最初の取得は呼び出し元の thread で、期限の外だった（B5-recheck3。D131 で期限の中に移した。9 章）。一覧に無い属性はそのまま通す。adapter に無い method は無いまま（`getattr(..., None)` は None）。
- `_call_open`：kill の観測器と違い、**1 つの adapter の呼び出しは重なってよく、入れ子も可**（probe の中で record を読む：`AllocationProber` の `phase_now` が `events()` を呼ぶ）。期限を過ぎて戻っていない呼び出しがある間だけ、同じ adapter の次の呼び出しはすぐ断る（`... has not returned`。D128 の形）。戻れば、また尋ねる。遅い答えは捨てる。
- `run_e6` の始めで `_kills_time_limited` の後に `_calls_time_limited` を掛ける。欠けた adapter は包まない（欠けたまま報告される）。
- 期限切れの扱い：collection の中の失敗は「collection interrupted: AdapterCallTimeoutError: …」として case の理由に残り、case は集まらず、run は FAIL（T-5）。fault の戻し（`restore`）の期限切れは「the fault not shown recovered (AdapterCallTimeoutError)」（片付けを確かめられない扱い）。合格にはならない。

### 3.2 広げた呼び出し・広げなかった呼び出し

| adapter | 呼び出し | 期限 | 理由 |
|---|---|---|---|
| `trace_source` | `start`・`stop`・`is_active` | 広げた | tracefs の窓の開け閉め。戻らないと case が終わらない |
| `unit_inspector` | `invocation_id`・`result_of` | 広げた | systemd の unit を読む外の呼び出し |
| `admission_prober` | `probe`・`head`・`events`・`window` | 広げた | DS の記録・受け付けを読む外の呼び出し（`window` は最初の一覧から漏れていて、試験の中で見つけて足した。5.1） |
| `fault_adapter` | `apply`・`restore`・`is_active` | 広げた | 故障を入れる・戻す外の操作 |
| `kill_observer` | `kills` | 広げた（D128・D129、今回 1 章） | 1 つの観測器で 1 つだけ |
| run adapter | `p2_launch` | 広げた（今回の 2 章） | 正式の計画の始めの確かめ |
| run adapter | `arm_emergency_stop`・`apply_limits`・`execute`・`cleanup` | 広げなかった | 契約（`e6_evidence` の `RunAdapter`、守る部品）で自分の deadline を持つ（`arm_emergency_stop` は止める時刻 `until`）。強制は VM の外の緊急停止。ただし adapter がその契約を破って戻らない時、この process の中に打ち切るものは無い（D131 で直した。下の注） |
| run adapter | `disarm_emergency_stop` | 広げなかった | **期限が無い**（引数は token だけ。D130 の版では「それぞれ自分の deadline を持つ」と書いたが誤り。D131 で直した） |
| `p1_journal_reader` | `outcomes` | 広げなかった | P1 の journal の SQLite の接続が、作った thread でしか使えない（`check_same_thread=True`、src の設計）。別の thread に移すと必ず失敗する（試して確かめた：115 回の `ProgrammingError`）。SQLite の `busy_timeout` が限るのは**ロックの待ちだけ**で、戻らない呼び出しの打ち切りは保証しない（D130 の版の「待ちは `busy_timeout` が限る」を D131 で直した） |
| `dispatch_monitor` | `open`・`close`・`plan_for`・`authorized`（と `mark`・`identify`） | 広げなかった | この process の中の信頼された境界（`DispatchMonitor`）。許可を確かめて使うだけで、外を待たない。`mark`・`identify` は今の道では呼ばれていない |
| run の `finish` | — | 広げなかった | 呼ぶ側の責任の範囲（D121）。finalization の予算の中。ただし予算は**戻らない呼び出しの打ち切りを保証しない**（D131 で直した） |
| `DiagnosticSource`（記録の読み） | — | 広げなかった | 信頼された collector の側の読み。D121 で予算の中の呼び出し。予算は**戻らない呼び出しの打ち切りを保証しない**（D131 で直した） |
| 信頼された collector | — | 広げなかった | この process の中 |

注（D131 で足した）：この表の「広げなかった」呼び出し（run adapter の 5 つ、P1 の journal reader、`finish`、`DiagnosticSource`）が戻らない時、この process の中にそれを打ち切るものは無い。最後の守りは、**W-C11 で launcher に入れる「run 全体の外からの時間の上限」**（越えたら process を止め、その run は合格にしない）。この上限はまだ作っていない（STATUS 1.3 の W-C11 の行）。D130 の版の書き方（自分の deadline・`busy_timeout`・予算が限る）は、この守りが要らないように読めたので直した。

## 4. 試験

### 4.1 新しい試験

- `tests/unit/test_d130_b5_recheck2.py`（B だけ、31 件）
  - L-1：期限の中で読み取りが出ている間、別の wrapper からの読み取りはすぐ断られ、観測器は 1 回だけ呼ばれる。
  - L-2：同時に始めた 2 つの読み取りで、観測器は 1 回だけ呼ばれる（1 つは期限切れ、1 つはすぐ断り）。
  - L-3：重なる 2 つの読み取りの後の方が先に戻っても、先の方が残っている間は正式の計画が BLOCKED（上書きの再現）。
  - L-4：重なる 2 つの run。run 1（正式でない）の読み取りが期限の中で出ている時、正式の run 2 は BLOCKED、正式でない run 2 は観測器を尋ねない。run 1 の遅い答えは run 2 の報告にも証拠にも入らない。
  - L-5：登録を外すのはその thread だけ（変異 K6 を殺すために足した。5.1）。
  - T-1：一覧の各呼び出しが期限で終わる（15 の組）。一覧と期限の値。
  - T-2：期限を過ぎて戻らない呼び出しがある間、同じ adapter はすぐ断る。戻ったらまた尋ねる。
  - T-3：入れ子の呼び出し、答えと失敗、一覧に無い属性、無い method。
  - T-4：`run_e6` の包み（run adapter・P1 の journal reader・dispatch monitor は包まない）。
  - T-5：real world（form d）の case の中で `admission_prober.head`・`admission_prober.window`・`fault_adapter.restore` が戻らない → run は待たずに終わり、理由が残り、FAIL。
  - T-6：遅い答えは誰にも返らない。
  - P-1〜P-5：正式の計画で、診断の形・supervisor 無し・起動の引数が分からない（無い・失敗・文字列・期限切れ）は BLOCKED、`finish` は呼ばれない。supervisor 付きは進む。正式でない run は変わらない。
- `tests/unit/test_d130_p2_supervision.py`（A・B、17 件）：S-1〜S-5（`supervision_problem` の各形、何も表示しない、`main` の parser は同じ）。

### 4.2 赤（凍結の木 A `71805fe`・B `47d16fc` に新しい試験だけを入れて、両 UID）

| 木 | UID 0 | UID 1000 |
|---|---|---|
| A | 17 failed | 17 failed |
| B（最初の 47 件） | 30 failed、1 passed（P-4：今までどおりの確かめ）、16 errors | 同じ |
| B（L-5 を足した後） | L-5：1 failed | 同じ |
| B（一覧を直した後の T-1・T-4・T-5、17 件） | 5 failed、12 errors（すべて赤） | 同じ |
| A・B（parser を `launch_args` に移した後の S の試験） | 1 error（`launch_args` が無い：module ごと赤） | 同じ |

- 失敗した試験の名は両 UID で同じ。証拠は `evid/red/`。

## 5. 変異・回帰・静的な検査

### 5.1 変異（変えた所だけ、両 UID）

道具：`mutate.py`（D122 からの写し。1 つの変異ごとに木を写し、選んだ試験を走らせ、失敗すれば KILLED）。変異の一覧は `muts_d130.py`。両 UID の basetemp はそれぞれ専用の 0700 のフォルダ。SigIgn は wrapper の後で `0000000001001000`。

| 木 | 変異 | UID 0 | UID 1000 |
|---|---|---|---|
| A | S1〜S6（`launch_args.supervision_problem`：診断の形を通す、socket だけ確かめる、serve 以外を通す、parse の失敗で exit、表示する、確かめの順を逆にする） | 6/6 KILLED | 6/6 KILLED |
| B | S1〜S6（同じ。B では P の試験も一緒に走らせた） | 6/6 KILLED | 6/6 KILLED |
| B | K1〜K6（登録の確かめを外す、確かめて登録しない、D129 の順（期限の後に登録）に戻す、終わっても外さない、`_reading_out` を常に False、ほかの thread の登録を外す） | 6/6 KILLED | 6/6 KILLED |
| B | T1〜T11（期限切れの後も断らない、覚えない、戻っても覚えたまま、期限切れを呼んだ側に返さない、`events`・`restore`・`window` を一覧から外す、`run_e6` で包まない、全部を素通し、期限 60 秒、dispatch monitor を包む） | 11/11 KILLED | 11/11 KILLED |
| B | P1〜P5（正式で確かめない、全部の run で確かめる、文字列も list とみなす、理由を捨てる、`p2_launch` を 60 秒待つ） | 5/5 KILLED | 5/5 KILLED |

- 最初の走りで K6（ほかの thread の登録を外す）が両 UID で残った。今の呼び出し方では登録を外すのは登録した thread だけなので同じ動きになる変異だが、約束（「登録を外すのはその読み取りの thread が終わった時だけ」）を直接確かめる L-5 を足し、K6 は KILLED になった。
- 一覧を直した後（`window` を足し、dispatch monitor を外した）、T1〜T11 を両 UID で走らせ直した。parser を `launch_args` に移した後、S1〜S6 を A・B の両 UID で走らせ直した（A の S5 は型を直して 2 回目）。
- 証拠は `evid/mutants/`。

### 5.2 全体の回帰（git clone の中、wrapper 経由、両 UID）

それぞれの UID が持ち主の git clone の中で、`tests` の全体を 1 回ずつ走らせた（SIGINT・SIGHUP を既定に戻す wrapper を通し、pytest の SigIgn は 4 回とも `0000000001001000`。basetemp は走りごとに専用の深いフォルダ）。

| 木 | commit | UID 1000 | UID 0 |
|---|---|---|---|
| A | `7b2e2f3` | 7479 passed、141 deselected、失敗 0 | 7479 passed、141 deselected、失敗 0 |
| B | `0b26015` | 8373 passed、141 deselected、失敗 0 | 8373 passed、141 deselected、失敗 0 |

- 1 回目の走り（B `94e36e7`）で、B の UID 1000 に 1 件の失敗があった：`test_d121_e6_no_cli_serve.py::test_no_e6_module_names_the_broker_cli`（coordinator が `agent_core_broker.__main__` を import した。2.1 の最後）。試験は変えず、parser を `launch_args` に移して直した（A・B の `src` が同じまま）。その時の A の 2 回（7479 passed、両 UID）と B の UID 1000 の記録は `evid/regression_first/` に残した。B の UID 0 は直すために途中で止めた。
- その前に一度、`admission_prober.window` の漏れ（3.2）を直すために、走り始めたばかりの回帰を止めた（A の UID 1000 の途中。記録なし）。
- 走りに使った道具：`reg_clone.sh`・`reg_root_plain.sh`・`reg_nonroot_plain.sh`（D125 からの写し。clone の中に `.venv` を置かず、木の venv の python を名指す）。

### 5.3 静的な検査

- ruff check・ruff format --check：A・B とも問題なし。
- mypy：A 445 files、B 520 files、問題なし。
- lint-imports：A・B とも 10 kept、0 broken。
- 守る部品の AST：B は `e6_coordinator.py` の `_Gate` を含む 12 の定義、A は 11 の定義が、凍結の木と同じ（`ast_protected.py`）。
- `diff -rq src`（A と B）：差 0。

## 6. 変えていない物

- 守るクラス `_Gate`（`e6_coordinator.py`、`c6_foundation/foundation.py`）：AST が凍結の木と同じ（`ast_protected.py`、12 の定義がすべて SAME）。
- `tests/prototypes/c6_foundation`・`e6_c6.py`・`e6_trust.py`・`e6_evidence.py`：diff 0。
- `e6_trust` の判定の規則：変えていない（正式の計画の拒みは coordinator の始めの BLOCKED で、判定の規則ではない）。

## 7. 未確認のこと・推測

- 実の VM の run adapter の `p2_launch`（P2 の process の起動の引数を読む部分）は作っていない。W-C11 で作り、P2 が `main` から supervisor 付きで開かれていることを実の VM で確かめる（STATUS 1.3）。
- 実の adapter（tracefs・systemd・DS の client・故障の adapter）が、別の thread から呼ばれて安全かは確かめていない（偽物と real world の試験の上だけ）。D128 で kill の観測器について書いたのと同じ点。
- 期限 10 秒が実の VM の呼び出しに十分かは測っていない。
- 1 つの process の中だけで覚える（D129 と同じ）。process を分けた run の間の重なりは見えない。

## 8. 判断を仰ぐ点

1. ほかの adapter の期限の値（今は kill の読み取りと同じ 10 秒、`ADAPTER_CALL_LIMIT_S`）。承認済みの上限（`RunBounds`）に入れるか。
2. run adapter の呼び出しを包まないこと（自分の deadline と VM の外の緊急停止に任せる）。D131 の注：`disarm_emergency_stop` には deadline が無く、どれも戻らない時の最後の守りは W-C11 の run 全体の外からの時間の上限（3.2 の注）。
3. P1 の journal reader を包まないこと（SQLite の接続の thread の制約。待ちは `busy_timeout`）。
4. P2 の起動の確かめを run adapter の `p2_launch`（申告）に置いたこと。P2 の記録（`supervised="dev-diagnostics-without-supervisor"`）を読んで後から FAIL にする道も足すか。
5. ほかの adapter は「期限を過ぎて戻っていない呼び出しがある間だけ断る」（入れ子・重なりは許す）、kill の観測器は「1 つだけ」。この違いでよいか。

## 9. D131：Codex の B5-recheck3 の直し【確認済み（偽物と real world の上）】

> 作成：2026-12-15（Claude Code ①、main-dev）。始めの木：A `d679e68`、B `736eb8f`（remote の A・B がこの SHA のままであることを確かめた）。
> 入力：D131 の指示文（`evid/instruction/D131_instruction.txt`）。Codex の B5-recheck3 の報告そのものは、この会話では受け取っていない。指示文に書かれた指摘の要約だけを使った（全文との照合はしていない）。
> 変えたのは B の `tests/support/e6_coordinator.py`（試験の支え）と新しい試験だけ。A には coordinator が無い（D130 の 0 章のとおり B だけ）ので、A は文書だけ。src は変えていない。守るクラス `_Gate`・`tests/prototypes/c6_foundation`・`e6_c6.py`・`e6_trust` の判定の規則・`e6_evidence` は変えていない（AST で 11 の定義が同じ、9.6）。

### 9.1 指示 1（中）：`thread.start()` が割り込まれた時の登録

- 開いていたこと（B `736eb8f`）：kill の読み取り（`_call_limited`）は、thread を始める前に登録し（D130）、`thread.start()` が `BaseException` を出すと登録をすぐ外していた。`start()` は新しい thread が始まるのを待つ（`_started.wait()`）ので、その待ちの間の `KeyboardInterrupt` では、thread はもう観測器を尋ねているのに登録が外れ、次の読み取りが重なれた（K-2 の赤）。
- 直しの形（`_Start`）：thread は最初に「始めた」印を付け（`begin`）、呼び出し元に見捨てられていればそこで終わる（target を尋ねない）。呼び出し元は `start()` が例外を出した時、**thread が始まっていないと確かめられた時だけ**（`ident` が無い・`is_alive()` が偽・印が無い、を lock の中で一度に見る）見捨てて登録を外す（`abandon`）。始まっていた、または分からない時（`ident` だけがある等）は登録を残し、thread が終わる時に自分で外す。終わらない thread は観測器を BUSY のままにする（安全な側）。見捨てた後に thread が遅れて走っても観測器は尋ねない（K-1）。
- 同じ穴が、ほかの adapter の呼び出し（`_call_open`）にもあった（`start()` が割り込まれると、走っている呼び出しがどこにも残らない）。同じ規則で、始まっていた・分からない呼び出しを「期限を過ぎて戻っていない呼び出し」として残す（次の呼び出しはすぐ断る）。指示の行（1118・1183 付近）より少し広い。判断を仰ぐ点 9.7 の 1。

### 9.2 指示 2（中）：期限付き adapter の動的な属性取得

- 開いていたこと：`_TimeLimitedCalls.__getattr__` は、一覧の名が adapter のクラスに無い時（`__getattr__` で作る adapter）、「あるか」を確かめる最初の `getattr` を**呼び出し元の thread で、期限の外で**していた。その取得が戻らないと run が終わらない（R-1 の赤：FC-08 の `head`・`window` で 12 秒、FC-01 の `restore` で 24 秒待った）。
- 直しの形：その最初の取得も `_call_open` で別の thread（`e6-lookup-<adapter>.<名>`）に移し、期限の中で行う（D129 の kill の属性取得と同じ形）。
  - 無い名：`AttributeError` のまま（`getattr(..., None)` は None。A-3）。
  - 戻らない取得：期限で `AdapterCallTimeoutError: the adapter's call passed its time limit: <adapter>.<名> (lookup, 10 s)`。戻るまで同じ adapter はすぐ断る（A-1）。
  - 例外を出す取得：その例外のまま（A-2）。
  - 失敗は取得の場（属性を読んだ所）で出る。D130 までと同じ位置で、違いは期限の中になったこと。
- 試して採らなかった形：取得の失敗を呼び出しの時まで遅らせる形を試した。すると FC-01 で、`restore` の取得が例外を出しても、fault の adapter の `is_active` が「無い」と答えるので、回復が確かめられた扱いになり **run が PASS になった**。指示（合格にならないこと）に反するので採らなかった。
- 気づいた点（直していない）：fault の `restore` の取得が失敗すると、その例外は `e6_collect.recover` の外へ出る。同じ `recover` の残り（trace の窓の undo）は走らない。run は FAIL になる（R-1・R-2）。D131 より前から同じ（取得が呼び出し元で失敗した時も同じ道）。判断を仰ぐ点 9.7 の 2。

### 9.3 指示 3（指摘）：D130 の文書 3.2 の誤り

- 3.2 の表を直した。
  - run adapter の `disarm_emergency_stop` は期限が無い（行を分けた）。
  - SQLite の `busy_timeout` はロックの待ちだけを限る。
  - `finish`・`DiagnosticSource` の予算は、戻らない呼び出しの打ち切りを保証しない。
- 表の後に注を足した。これらが戻らない時の最後の守りは、W-C11 で launcher に入れる「run 全体の外からの時間の上限」（越えたら process を止め、合格にしない）。まだ作っていない。
- 3.1 と 8 章の 2 にも注を足した。
- B の `e6_coordinator.py` の「期限で包まない呼び出し」の注釈も同じ中身に直した。
- STATUS 1.3 の W-C11 の行に、この上限を足した（A・B）。

### 9.4 指示 4：Codex の環境で走らなかった 3 件

D130 の T-5（`test_t_5_a_call_that_does_not_return_in_a_case_ends_the_run`）の 3 件を、①の環境（Linux 6.18、Python 3.12.3）で、両 UID、wrapper（SIGINT・SIGHUP を既定に戻す。SigIgn `0000000001001000`）経由で走らせた。期限は試験の 0.5 秒、「戻らない」呼び出しは 12 秒止まる。

| case | 止まる呼び出し | D131 の木（B 作業中の変更、`8d6e4e3` と同じ中身） UID 1000 / UID 0 | D130 の木（凍結 `736eb8f`） UID 1000 / UID 0 | 結果 |
|---|---|---|---|---|
| FC-08 | `admission_prober.head` | 0.71 s / 0.71 s | 0.69 s / 0.71 s | PASSED（run は FAIL、理由に `admission_prober.head` の期限切れ） |
| FC-08 | `admission_prober.window` | 0.65 s / 0.72 s | 0.68 s / 0.67 s | PASSED（同 `window`） |
| FC-01 | `fault_adapter.restore` | 0.65 s / 0.65 s | 0.65 s / 0.65 s | PASSED（run は FAIL、`the fault not shown recovered (AdapterCallTimeoutError)`） |

どれも run は 1 秒未満で終わり、FAIL（合格でない）。D130 の木でも D131 の木でも同じ。

### 9.5 試験・赤・変異

- 新しい試験：`tests/unit/test_d131_b5_recheck3.py`（B だけ、16 件）。
  - K-1〜K-3：kill の読み取りの `start()` の割り込み。K-1 は始まる前（登録は外れ、遅れて走っても尋ねない）、K-2 は始まった後（BUSY のまま、終われば外れる）、K-3 は分からない（`ident` だけ。BUSY のまま）。
  - K-4〜K-6：ほかの adapter の呼び出しで同じ 3 つ。
  - A-1〜A-4：属性の取得。戻らない、例外、無い名、作られる名。
  - R-1：run の中で取得が戻らない（FC-08 `head`・`window`、FC-01 `restore`）。有限の時間で終わり、理由に名が残り、FAIL。
  - R-2：取得が例外を出す（同じ 3 つ）。有限の時間で終わり、理由に例外が残り、FAIL。
- 割り込みの作り方：`threading.Thread.start` を、名が `e6-kill-reading` か `e6-call-` で始まる thread についてだけ置き換える。始める前・始めた後・`ident` だけ付けて、`KeyboardInterrupt` を出す。
- 赤（凍結の木 B `736eb8f` に新しい試験だけを入れて、両 UID、wrapper 経由）：両 UID で 13 failed・3 passed。
  - 落ちたのは K-1〜K-6・A-1〜A-4・R-1×3。
  - 通ったのは R-2×3。前の code でも取得の例外は呼び出し元で出て run は FAIL になるので、R-2 は守りの試験として置いた。
  - 試験を 9.2 の形に合わせて直した後に、もう一度とった（同じ数）。最初の版の記録も証拠に残した。
- 変異（変えた所だけ、両 UID、wrapper 経由。試験は D128〜D131 の 4 file、76 件）：9 個、両 UID で全部 KILLED。

| 変異 | 殺した試験 |
|---|---|
| M1 `begin` が見捨てを見ない | K-1, K-4 |
| M2 見捨ての印を付けない | K-1, K-4 |
| M3 `abandon` が `ident` を見ない | K-3, K-6 |
| M4 kill の読み取りの登録を必ず外す（D130 の形） | K-1, K-2, K-3 |
| M5 kill の読み取りの thread が見捨てを見ない | K-1 |
| M6 ほかの呼び出しを割り込みの後に残さない | K-5, K-6 |
| M7 ほかの呼び出しの thread が見捨てを見ない | K-4 |
| M8 取得を呼び出し元の thread で行う（D130 の形） | A-1, A-2, A-3, A-4, R-1×3 |
| M9 取得の期限切れに `lookup` の名が無い | A-1, R-1×3 |

### 9.6 回帰・静的な検査・秘密の検査

- 全体の回帰（`tests/` 全部、git clone の中、wrapper 経由、SigIgn `0000000001001000`、印 `not privileged and not sandbox and not simulation and not e5 and not e6`）：

| 木 | UID 1000 | UID 0 |
|---|---|---|
| A `d679e68`（code の変更なし） | 7479 passed、141 deselected、失敗 0 | 7479 passed、141 deselected、失敗 0 |
| B `8d6e4e3` | 8389 passed、141 deselected、失敗 0 | 8389 passed、141 deselected、失敗 0 |

- 文書だけの commit の後に、文書を読む試験を両 UID でもう一度走らせた（証拠の `docs_reg_*`）。

- 静的な検査（B `8d6e4e3`）：
  - `ruff check`：通った。`ruff format --check`：521 file が整形済み。
  - `mypy`：521 file で問題なし。
  - `lint-imports`（`PYTHONPATH=src`）：10 の契約が守られ、破れは 0。
  - 守る定義の AST（`736eb8f` との比較）：11 の定義が同じ。守る file（c6_foundation・`e6_c6.py`・`e6_trust.py`・`e6_evidence.py`・src）の差分は無い。
  - A は code を変えていない。
- 秘密の検査（`tools/secret_scan.py`）：commit ごとに `--mode index` と `--mode commit`。全部 rc 0。

### 9.7 未確認のこと・判断を仰ぐ点

未確認：
- 実の adapter（tracefs・systemd・DS の client・故障の adapter）が `__getattr__` で method を作るか、別の thread から取得されて安全かは確かめていない（偽物と real world の上だけ）。
- `start()` の割り込みは試験の中の置き換えで作った。本物の `KeyboardInterrupt` が `_started.wait()` の中に届く時刻は狙っていない。
- 「分からない」の判定は CPython 3.12 の `Thread`（`ident` は thread の始まりで付き、`is_alive()` は始まりの合図の後に真）に頼る。版を上げる時に見直す。
- run 全体の外からの時間の上限（W-C11）は作っていない（STATUS 1.3）。

判断を仰ぐ点：
1. 指示 1 の規則を、kill の読み取りだけでなく、ほかの adapter の呼び出し（`_call_open`）にも当てたこと（9.1）。
2. fault の `restore` の取得が失敗した時、`recover` の残り（trace の窓の undo）が走らないこと（9.2。run は FAIL）。`recover` の中で、取得の失敗も一つの undo の失敗として扱い、残りを続ける形に直すか。その形だと FC-01 では `is_active` の答え次第で PASS になりうるので、取得の失敗を「確かめられない」扱いにする規則も要る。
3. 「分からない」時に BUSY のままにすること。その観測器・adapter は、その process の中では二度と尋ねられない。
