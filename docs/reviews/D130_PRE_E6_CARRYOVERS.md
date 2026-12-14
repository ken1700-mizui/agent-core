# D130：E-6 の前の持ち越し 3 つ（B5-recheck2・正式の単位での supervisor 無しの診断の拒否・ほかの adapter の期限）

> 文書の状態：**DRAFT**（開発の側の記録。独立の審査は受けていない）。D128 の文書（`docs/reviews/D128_B5_FIXES.md`、11 章が D129）の続き。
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

- `_TimeLimitedCalls(inner, label, methods)`：一覧の method の呼び出しを、それぞれ別の daemon thread で走らせ、`ADAPTER_CALL_LIMIT_S`（10 秒、実の秒）で打ち切る（`AdapterCallTimeoutError`：`the adapter's call passed its time limit: <adapter>.<method> (10 s)`）。method の取得も呼び出しの thread の中（D129 G の形）。一覧に無い属性はそのまま通す。adapter に無い method は無いまま（`getattr(..., None)` は None）。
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
| run adapter | `arm_emergency_stop`・`apply_limits`・`execute`・`cleanup`・`disarm_emergency_stop` | 広げなかった | それぞれ自分の deadline を持ち、VM の外の緊急停止が強制の道（`e6_evidence` の契約、守る部品） |
| `p1_journal_reader` | `outcomes` | 広げなかった | P1 の journal の SQLite の接続が、作った thread でしか使えない（`check_same_thread=True`、src の設計）。別の thread に移すと必ず失敗する（試して確かめた：115 回の `ProgrammingError`）。待ちは SQLite の `busy_timeout` が限る |
| `dispatch_monitor` | `open`・`close`・`plan_for`・`authorized`（と `mark`・`identify`） | 広げなかった | この process の中の信頼された境界（`DispatchMonitor`）。許可を確かめて使うだけで、外を待たない。`mark`・`identify` は今の道では呼ばれていない |
| run の `finish` | — | 広げなかった | 呼ぶ側の責任の範囲（D121）。finalization の予算の中 |
| `DiagnosticSource`（記録の読み） | — | 広げなかった | 信頼された collector の側の読み。D121 で予算の中の呼び出し |
| 信頼された collector | — | 広げなかった | この process の中 |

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
2. run adapter の呼び出しを包まないこと（自分の deadline と VM の外の緊急停止に任せる）。
3. P1 の journal reader を包まないこと（SQLite の接続の thread の制約。待ちは `busy_timeout`）。
4. P2 の起動の確かめを run adapter の `p2_launch`（申告）に置いたこと。P2 の記録（`supervised="dev-diagnostics-without-supervisor"`）を読んで後から FAIL にする道も足すか。
5. ほかの adapter は「期限を過ぎて戻っていない呼び出しがある間だけ断る」（入れ子・重なりは許す）、kill の観測器は「1 つだけ」。この違いでよいか。
