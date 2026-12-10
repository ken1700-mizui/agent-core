# D128：B5 の直し（kill の読み取りの期限、期限付き supervisor の既定、観測器の無い run、formal_acceptance の docstring）

> 文書の状態：**DRAFT**（開発の側の記録。独立の審査は受けていない）。D127 の文書（`docs/reviews/D127_P133_FIXES.md`）の続き。
> 作成：2026-12-10（Claude Code ①、main-dev）
> 対象：A `impl/phase-2-evaluation`、B `dev/weekend-e6-development`
> 凍結の木：A `8b95956`、B `6c8361f`（始める前に remote の A・B がこの SHA のままであることを確かめた）
> 入力：D128 の指示文（`evid/instruction/D128_instruction.txt`）。Codex の B5 の報告そのものは、この会話では受け取っていない。指示文に書かれた指摘の要約だけを使った（全文との照合はしていない）。
> 費用 $0。CI・有料 API・本物のモデル・外部 VM・E-5/E-6 の実行・特権の試験・PR はしていない。秘密は書いていない。守る部品・`tests/prototypes/c6_foundation`・`e6_c6.py` は変えていない（7.3）。

> D129 の追記（2026-12-10）：Codex の B5-recheck の直しを 11 章に足した。1.2 の表のうち、戻っていない呼び出しの覚え方と属性の取得の場所は 11 章の形に変わった。10 章の続きは 11.6。

確かめた事実と推測を分けて書く。推測や未確認のものは、そう書く（9 章）。

## 0. まとめ

| 指示 | したこと | 結果 |
|---|---|---|
| 1.（中）`finish` の後の kill の読み取りが戻らない | kill の観測器を外側で包み、1 回の読み取りを期限（10 秒、実の秒）で打ち切る。期限を過ぎた読み取りは「読めなかった」扱いで、理由に期限切れを残す。case の間の読み取りも同じ包みを通る | 1 章。B だけ（`e6_coordinator.py`）。`_Gate` は変えていない |
| 2.（高の一部）期限付きの supervisor | **既定を必須に変えた**（`Broker.open` と `Broker` の `require_bounded_supervisor` の既定を True に）。壊れた既存の試験は 0 件。明示して外すのは試験の `broker_world.make_broker` だけ | 2 章。A・B の `src` は同じ |
| 3.（指摘）観測器の無い run | 正式の計画（collector の出どころが `real`）は、kill の観測器が無ければ始めで拒む（BLOCKED）。正式でない run は、読み取りを省いたことを報告の理由に 1 回残す。S-11 の期待を直した | 3 章。B だけ |
| 4.（低）`formal_acceptance` の docstring | 実装（LauncherAnchor の道）の順に書き直した。docstring だけ | 4 章。A・B |
| 5. 文書 | STATUS 1.2・1.3 に、B5 の「高（前提）」の扱いと `run_e6` より前の kill を書いた | 8 章 |

- 赤 → 直し → 変異（A 8 個、B 25 個、両 UID で全部 KILLED）→ 全体の回帰（clone の中、両 UID、失敗 0）→ 静的な検査。5〜7 章。
- 判断を仰ぐ点は 10 章（6 つ）。

## 1. 指示 1：kill の読み取りの期限【確認済み】

### 1.1 何が開いていたか

- D127 の木では、kill の観測器（`adapters.kill_observer.kills`）をそのまま呼んでいた。`finish` の後の読み取り（`_finish_and_read`）は finalization の `finish` の段の中にある。守る段の門（`_Gate.step`）は、呼ぶ前に数と時間を確かめ、戻った後に遅れを見つけるが、戻らない呼び出しを終わらせることはできない。観測器が戻らなければ `run_e6` は終わらなかった。
- 同じ弱さは、kill を読むほかの所にもあった：case の窓の読み取りとその前の幅の読み取り（`e6_collect.collect_case_execution`）、`finish` の前の終わりの読み取り（`_read_final`）、後からの `finish` の後の読み取り（`_kills_of_a_late_finish`）。

### 1.2 直し（B の `e6_coordinator.py` だけ）

| 所 | 中身 |
|---|---|
| `_TimeLimitedKills` | kill の観測器の包み。`kills` の呼び出しを別の thread（daemon）で走らせ、呼んだ側は `KILL_READ_LIMIT_S`（10 秒、実の秒）まで待つ。過ぎたら `KillReadTimeoutError`（文は `KILL_READ_TIMEOUT`＝「the reading of the kills passed its time limit」）を上げ、後から来た答えは捨てる。観測器の答えと観測器自身の失敗（同じ例外）はそのまま通す |
| 同（戻っていない呼び出しがある間） | 観測器にもう聞かない。すぐに同じ誤りで拒む（理由に「an earlier reading has not returned」）。run が待つのは期限 1 回分で、読み取りの数だけ待つことはない。前の呼び出しが戻った後は、また聞く |
| `run_e6` の最初 | `adapters` の kill の観測器をこの包みに替える（`_kills_time_limited`）。`run_e6` の中の kill の読み取りは全部この `adapters` を通るので、1.1 の 4 つの所が同じ形で直る。観測器が無い（`_Unavailable`）時は包まない（今までどおり「無い adapter」として報告される） |
| `_run_e6`（finalization の後） | 終わりの読み取りが失敗した理由を、finalization の判定が受入の代わりに立つ時にも、その判定の理由に足す（D127 では、受入が判定する時だけ UNCONFIRMED の理由になり、finalization の判定が立つ時は落ちていた） |

- 期限を過ぎた読み取りの結果：
  - case の読み取り：今までの「収集の中断」と同じ道（`collection interrupted: KillReadTimeoutError: …`）。その case は収集されず、run は FAIL。
  - 終わりの読み取り（`finish` の前・後）：`_LastKills.unreadable` に入り、run は UNCONFIRMED（finalization が良く終わらなかった時はその判定。理由は残る）。
  - 後からの `finish` の後：報告の理由に残る。その run はもともと受入されない。
- 守る名前 `_Gate` は変えていない。包みは観測器の側（門の内側で呼ばれる物）で、段の数も変わらない。
- 期限は実の時間で測る（`thread.join`）。run の時計（`clock`）は試験では偽の時計なので使っていない。
- 期限を過ぎた呼び出しの thread は、観測器が戻るまで残る（daemon なので process の終わりは妨げない）。
- 判定（`e6_cases`）、`e6_collect`、`e6_fc08`、`e6_trust`（docstring を除く）は変えていない。

### 1.3 範囲の外（同じ弱さが残る所）

- kill の観測器の**ほかの adapter** の呼び出し（admission の probe、trace の読み取り、P1 の journal の読み取り、fault の注入など）が戻らない場合は、この単位では直していない。門は遅れを見つけるだけで、終わらせない。指示の範囲は kill の読み取りだったので、広げていない（10 章の 6）。

## 2. 指示 2：期限付きの supervisor【確認済み】

### 2.1 選んだ形：既定を必須に変えた

- `src/agent_core_broker/server.py`：`Broker.__init__` と `Broker.open` の `require_bounded_supervisor` の既定を False から True に変えた。中身の判定（`time_limit` を呼べない supervisor の port では、START を受け付ける前に全部 `DEADLINE_UNAVAILABLE` で拒む。D122-1 の 4）は変えていない。
- 理由：既定を変えても既存の試験は壊れなかった。同じ process の supervisor（期限の無い port）を `Broker.open` に渡しているのは、試験の組み立て `tests/support/broker_world.py` の `make_broker` だけだった。そこに引数 `require_bounded_supervisor`（既定 False）を足し、名前で `Broker.open` に渡す形にした。ほかの呼び出し（P2 の `main`＝True を明示、supervisor が None の試験と開発の診断の道）は既定の影響を受けない。
- 確かめ：直しの直後に、broker を使う A の試験 101 file を走らせて 2587 passed（UID 0、記録は取っていない。最後の commit では全体の回帰、7.1）。
- A と B の `src` は同じ（`diff -rq` で差 0）。

### 2.2 D123-1 の 1 との関係

- D123-1 の 1 は「`require_bounded_supervisor` は `main` だけで True のままでよい。E-6 の実の道が `main` から P2 を開くことを W-C11 で確かめる」だった。D128 の指示 2 は、既定を必須に変えるか、正式の道で確かめる形にするかを選ぶもので、前者を選んだ。
- `docs/decisions/OWNER_DECISIONS.md` は変えていない（10 章の 4 に注の文案）。STATUS 1.3 の W-C11 の行に D128 の注を足した。W-C11 の確かめ（実の道が `main` から開くこと）は残る。

### 2.3 残っている道

- supervisor が None の broker（`--diagnostics-without-supervisor`、開発の診断の道 D17）は、P2 の `main` に残っている。START は `dev-diagnostics-without-supervisor` として記録され、信頼できないコードは走らせない道だが、正式の単位で使わないことは今のコードでは確かめていない。STATUS 1.3 の (b) に書いた（10 章の 5）。

## 3. 指示 3：観測器の無い run【確認済み】

- 「正式の計画（承認する計画）」は、**collector の出どころ（`CollectorTrust.provenance`）が `real` の run** と読んだ（`e6_trust.formal_acceptance` が PASS にできるのは `real` だけ）。この読み方は 10 章の 2。
- 正式の計画：`_run_e6` の「要る adapter」に kill の観測器を必ず入れる。無ければ、今までの adapter の不足と同じ形で、始める前に BLOCKED（`E6_ADAPTER_MISSING: kill_observer`）。`finish` は呼ばれない（何も始まっていない）。
- 正式でない run（`synthetic`）で観測器が無い時：終わりの読み取りは今までどおり聞かない。省いたことを `KILLS_NOT_OBSERVED`（「the kills were not read: the run has no kill observer」）として、**報告の理由（`RunReport.reasons`）に 1 回**残す。判定（verdict、acceptance）は変えない（10 章の 3）。後からの `finish` でも 2 回は言わない。
- 止まった run（処置が unsafe など）は今までどおり何も読まないので、この理由も出ない（その run は FAIL）。

### 3.1 既存の試験で期待を変えたもの（1 件）

- `test_d127_kill_run_span.py` S-11（kill の観測器の無い run）：D127 では「読めなかった、という理由が 1 つも無い」を期待していた。D128 では「判定（acceptance）の理由には無い。報告の理由に `KILLS_NOT_OBSERVED` がちょうど 1 つある」に変えた。理由：B5 の指摘が、この「何も言わずに省く」ことそのものだった（指示 3 の「S-11 の期待はこれに合わせて直す」）。対照（失敗する観測器 → UNCONFIRMED）は変えていない。
- 既存の試験 `test_d121_b_run_returns.py`（return の数の一覧）は期待を変えていない（`_run_e6` の return の数は同じにした）。

## 4. 指示 4：`formal_acceptance` の docstring【確認済み】

- `tests/support/e6_trust.py` の `formal_acceptance` の docstring を、実装の順の箇条書きに書き直した：anchor の型 → grant・bundle・証拠・spec・collector・入力・上限（FAIL）→ 残した export の digest と replay（UNCONFIRMED）→ OwnerAnchor は `E6_NO_TRUSTED_LAUNCHER` で UNCONFIRMED のまま → LauncherAnchor は bundle ごとに 1 回、C6 の道（`_formal_use`）→ PASS は出どころが `real` で `e6_launcher.qualification` がある時だけ。
- コードは変えていない（`e6_trust.py` の差分は docstring だけ。7.3）。

## 5. 試験

### 5.1 新しい試験

| file（木） | 試験 | 中身 |
|---|---|---|
| `test_d128_bounded_supervisor.py`（A・B） | B-1 ×2 | `Broker.open`・`Broker.__init__` の既定が True |
| 同 | B-2 | 既定のまま期限の無い port を渡すと、START は全部 `DEADLINE_UNAVAILABLE`。何も作られない |
| 同 | B-3、B-4 | 期限付きの port は始められる。明示して False にした時だけ期限の無い port で始められる |
| 同 | B-5 | 作り（AST）：`make_broker` は自分の引数（既定 False）を名前で渡す。`main` は定数 True を 1 回渡す。`src` に True 以外を渡す所は無い |
| `test_d128_kill_read_limit.py`（B） | L-1 ×4 | 包み：答えと観測器自身の失敗はそのまま。期限で打ち切る。戻っていない間は聞かない。戻った後は聞く。thread は daemon。期限は 10 秒。無い観測器は包まない |
| 同 | L-2 ×2 | `finish` の後の読み取り：例外を返す観測器（UNCONFIRMED、観測器の文）／戻らない観測器（run は待たずに終わる、UNCONFIRMED、期限切れの文） |
| 同 | L-3 ×2 | case の読み取り：例外を返す観測器（FAIL）／戻らない観測器（待たずに終わる、FAIL、期限切れの文。観測器に聞くのは 1 回） |
| 同 | L-4 | `finish` の前の読み取りが戻らない：`finish` の後の読み取りはもう聞かない。理由 2 つ、UNCONFIRMED |
| 同 | L-5 | 後からの `finish` の後の読み取りが戻らない：待たずに終わる、UNCONFIRMED のまま、期限切れの文 |
| 同 | L-6 | finalization の判定が立つ時にも、失敗した読み取りの理由が残る |
| 同 | O-1 | 正式の計画で観測器が無い：始めで BLOCKED、`finish` は呼ばれない。対照：観測器があれば拒まれない |
| 同 | O-2 | 正式でない run で観測器が無い：拒まれず、理由が 1 回。対照（答える観測器）と判定は同じ |
| 同 | O-3 | 後からの `finish` でも理由は 1 回（finalization の読み取りが言った時は繰り返さない／言っていない時は言う） |

- 「戻らない観測器」は、試験の間は戻らない呼び出し（終わりの片付けで放す。長くても 12 秒で戻る）。「run が待たずに終わった」は、報告ができた時にその呼び出しがまだ戻っていないことで確かめる。試験の期限は、戻らない呼び出しを付けた時から 0.5 秒（その前の読み取りは実の期限のまま）。

### 5.2 赤（凍結の木）

| 木 | 試験 | UID 0 | UID 1000 |
|---|---|---|---|
| A `8b95956` | `test_d128_bounded_supervisor.py`（6 件） | 4 failed、2 passed | 同じ |
| B `6c8361f` | `test_d128_kill_read_limit.py`（14 件） | 12 failed、2 passed | 同じ |

- A で通った 2 件は B-3・B-4（今までも成り立つ対照）。B で通った 2 件は L-2・L-3 の「例外を返す観測器」（D127 までの決まりで成り立つ。指示の「分けて確かめる」の片方）。
- B の赤は 1 回取り直した（試験を 12 件から 14 件に増やし、試験の期限のかけ方を直したため）。最初の記録は `evid/red/first/`。
- 記録：`evid/red/`。どの pytest も SigIgn `0000000001001000`。

### 5.3 緑

- 直しの後、coordinator を使う B の 36 file を走らせ、落ちたのは S-11（3.1 で期待を直した）と return の一覧（直しの形を変えて期待はそのまま）の 2 件だけだった（`evid/green/coord_set_wip_uid0.txt`、514 件中 512 passed）。最後の commit では全体の回帰（7.1）。

## 6. 変異（変えた所だけ、両 UID）

最後のコードの commit（A `40a86d7`、B `28ae4ad`）で走らせた。両 UID で同じ結果（A 8/8、B 25/25 KILLED）。どの pytest も SigIgn `0000000001001000`（`evid/mutants/muts_{a,b}_uid{0,1000}.txt`）。B の一覧は A の 8 個（同じ `src`）と coordinator の 17 個。

| 変異 | 木 | 中身 | 結果 | 殺した試験（主なもの） |
|---|---|---|---|---|
| A1、A2 | A・B | `Broker.__init__`／`Broker.open` の既定を任意に戻す | KILLED | B-1、B-2 |
| A3 | A・B | `Broker.open` が要求を渡さない | KILLED | B-4 ほか |
| A4、A5 | A・B | 期限の無い port に気づかない／START を拒まない | KILLED | B-2、D122 の 4 |
| A6 | A・B | P2 の `main` が必須にしない | KILLED | B-5、D122 の 4 |
| A7、A8 | A・B | 試験の組み立てが定数で外す／既定に任せる | KILLED | B-5 |
| T1 | B | `run_e6` が観測器を包まない | KILLED | L-2〜L-5 |
| T2 | B | 期限なしで待つ | KILLED | L-1〜L-5 |
| T3 | B | 期限を過ぎた読み取りが「kill は無い」と答える | KILLED | L-1、L-2、L-4、L-5 |
| T4 | B | 戻っていない観測器にまた聞く | KILLED | L-1、L-3、L-4 |
| T5 | B | 無い観測器も包む | KILLED | L-1、O-1〜O-3、S-11 |
| T6 | B | finalization の判定が立つ時、失敗した読み取りの理由を落とす | KILLED | L-6 |
| T7 | B | 観測器自身の失敗を飲み込む | KILLED | L-1、L-2、L-3、L-6、S-5、S-8、S-11 |
| T8 | B | 読み取りの thread が daemon でない | KILLED | L-1 |
| T9 | B | 期限が 1 時間 | KILLED | L-1 |
| O1 | B | 正式の計画が観測器を要らない | KILLED | O-1 |
| O1b | B | どの run も観測器を要る | KILLED | O-2、O-3、S-11 |
| O1c | B | 正式の出どころが `synthetic` | KILLED | O-1〜O-3、S-11 |
| O2、O2b | B | 省いたことを言わない／読み取りのたびに言う | KILLED | O-2、S-11（O2 は O-3 も） |
| O3 | B | 報告が理由を落とす | KILLED | O-2、S-11 |
| O4、O5 | B | 後からの `finish` が繰り返す／言わない | KILLED | O-3 |

## 7. 回帰と静的な検査

### 7.1 全体の回帰（git clone の中、両 UID、単位の最後に 1 回）

| 木 | commit | UID 1000 | UID 0 |
|---|---|---|---|
| A | `40a86d7` | 7462 passed、失敗 0 | 7462 passed、失敗 0 |
| B | `28ae4ad` | 8310 passed、失敗 0 | 8310 passed、失敗 0 |

- A の D127 の時（`2ccf00e`）は 7456。増えた 6 は B-1 ×2、B-2〜B-5。
- B の D127 の時（`e76d987`）は 8290。増えた 20 は B-1〜B-5 の 6 件と L・O の 14 件。
- どの pytest も SigIgn `0000000001001000` を記録した。走りごとに自分専用の深い basetemp を使い、終わった後に消した。`/tmp` の mode は 1777 のまま。
- 変異の走りが終わってから、続けて走らせた（`evid/regression/`）。

### 7.2 静的な検査

- ruff check、ruff format --check、mypy（strict）、lint-imports（10 kept・0 broken）は A・B とも通った（`evid/static/static_{a,b}.txt`）。
- secret_scan は commit ごとに index と commit の両方で走らせた（指摘 0）。

### 7.3 守る部品

- `src/agent_core/types`・`src/agent_core/runtime`・`src/agent_core_supervisor`、`tests/prototypes`（c6_foundation を含む）、`e6_harness.py`・`e6_observations.py`・`e6_evidence.py`、`e6_c6.py` の差分は、凍結の木から A・B とも 0 行（`evid/static/protected.txt`）。
- この単位で指示により変えた所：`src/agent_core_broker/server.py`（既定の 2 行と注釈）、`e6_trust.py`（docstring だけ）。
- 守る名前（`_Gate`・`_running` など）の中身は変えていない。

### 7.4 commit

| A | B | 中身 | patch-id |
|---|---|---|---|
| `9bcfe1b` | `4e74e70` | 指示 2：`require_bounded_supervisor` の既定を True、`make_broker` の引数、試験 B-1〜B-5 | 同じ |
| `40a86d7` | `c9d4657` | 指示 4：`formal_acceptance` の docstring | 同じ |
| — | `28ae4ad` | 指示 1・3（B）：kill の読み取りの期限、正式の計画の観測器、省いた理由。試験 L-1〜L-6、O-1〜O-3、S-11 の期待 | B だけ |
| この文書の commit | 同（cherry-pick -x） | 文書だけ：この文書、STATUS | STATUS の文脈で違う見込み |

- push は A・B とも普通の push。push の前に remote の head が凍結の SHA のままであることを確かめる。

## 8. 文書（指示 5）

- STATUS 1.3（W-C11〜13 の条件）に足した：
  - B5 の「高（前提）」の 3 つ（実 VM の PF-06・PF-07 の入力、P2 の実の起動の道、VM の外の replay の鍵の保管）は、今の木では直さず、W-C11〜13 と VM の用意で扱う。
  - `run_e6` より前の kill は coordinator の幅の外で、launcher の決まりとして W-C11〜13 で決める。今の木には決まりも試験も無い。
  - W-C11 の行に、既定を変えたことの注。
- STATUS 1.2（E-6 の VM で確かめる項目）に「kill の読み取りの期限」の行を足した。
- STATUS 1.4：B にだけある file は 75（`test_d128_kill_read_limit.py` を足した）。
- `docs/decisions/OWNER_DECISIONS.md` は変えていない。

## 9. 未確認のこと・推測

- B5 の報告の全文は見ていない【未確認】。指示文の 5 項目に対して直した。報告にほかの指摘があっても、この単位では扱っていない。
- 実の kill の観測（tracefs か audit）を別の thread から呼んで安全か【未確認：E-6 の VM。STATUS 1.2】。
- 実の時計で、期限まで待った読み取りが finalization の時間を過ぎた時の処置【未確認：実の時計での走り】。作りの上では、門が遅れを見つけて finalization は良く終わらなかった扱いになり、合格にならない。理由は残る（L-6 は、その形を偽の失敗で確かめた）。
- 期限を過ぎた呼び出しの thread は、観測器が戻らない限り process の終わりまで残る【確認済み：作り】。
- kill のほかの adapter の戻らない呼び出しは直していない【確認済み：範囲の外。1.3】。
- 正式の単位が `--diagnostics-without-supervisor` を使わないこと【未確認：W-C11】。
- `run_e6` より前の kill は誰も読まない【確認済み：作り。D127 の 6 章と同じ】。

## 10. 判断を仰ぐ点

1. **期限の値と置き場所**（1.2）：1 回の読み取りの期限は 10 秒（実の秒）で、`e6_coordinator` の定数にした。指示に値は無かったので、仮の値。承認済みの上限（`RunBounds`、守る部品 `e6_evidence`）に入れるなら、守る部品の変更が要る。
2. **「正式の計画」の読み方**（3 章）：collector の出どころが `real` の run、と読んだ。別の印（たとえば launcher の資格、計画そのものの欄）で分けるべきなら直す。
3. **正式でない run の省略**（3 章）：理由に残すだけで、判定は変えていない（指示の文のとおり）。UNCONFIRMED にする形もある。その場合、kill の観測器を持たない既存の試験の期待が変わる（数は調べていない）。
4. **既定を必須に変えたこと**（2 章）：D123-1 の 1（`main` だけで True のままでよい）の後の変更。OWNER_DECISIONS に注を足すなら、文案：「D123-1 の 1 の注（D128 の指示。元の行は変えていない）：D128 で `Broker.open` の既定を True（必須）に変えた。明示して外すのは試験の `make_broker` だけ。W-C11 の確かめは残る。」
5. **開発の診断の道**（2.3）：`--diagnostics-without-supervisor` を正式の単位で使わないことを、コードで拒む形にするか（たとえば E-6 の launcher が P2 の起動の引数を確かめる）、W-C11 の確かめで足りるか。
6. **kill のほかの adapter の戻らない呼び出し**（1.3）：同じ形（期限付きの包み）をほかの adapter にも広げるか。広げるなら、どの adapter にどの期限か。

## 11. D129 の追記：B5-recheck の直し（2026-12-10）

> この章は D129 の記録（DRAFT）。凍結の木：A `bc4c008`、B `3f33651`（始める前に remote がこの SHA のままであることを確かめた）。
> 入力：D129 の指示文（`claude/d129-evidence` の `evid/instruction/`）。Codex の B5-recheck の報告そのものは受け取っていない。指示文の 3 項目に対して直した。
> 変えたのは B だけの file（`tests/support/e6_coordinator.py`、`tests/support/e6_adapters.py`）。A のコードは変えていない。`src` も変えていない。

### 11.1 まとめ

| 指示 | したこと |
|---|---|
| 1.（中）`kill_observer=None` | None を「無い adapter」として扱う（`e6_adapters.is_missing`、`AdapterSet.missing`）。`run_e6` は包む前に欠落を決める（None はその run の中で「無い観測器」の置き物に替わる）。正式の計画は始めで BLOCKED、正式でない run は今までどおり省いたことを理由に残す |
| 2.（中）run をまたぐ再利用 | 期限切れで残っている読み取りを、包みではなく**観測器そのもの**で覚える（module の登録 `_READINGS_OUT`）。残っている間に同じ観測器を渡した `run_e6` は始めで拒む：正式の計画は BLOCKED（`E6_KILL_OBSERVER_BUSY`）、それ以外はその run の間じゅう観測器に聞かず、読み取りは全部「読めなかった」になる（理由が残る）。遅い戻り値はどこにも渡らない |
| 3.（低）属性の取得 | 観測器の `kills` の属性の取得も、読み取りの thread の中（期限の中）で行う |

- D128 の 1.2 の表のうち、「戻っていない呼び出しがある間」の覚え方（包みが覚える）と、属性の取得の場所は、この章の形に変わった。
- 既存の試験で期待を変えたものは無い。

### 11.2 直しの形

- **None**：D128 の木では、None を観測器として包んでいた（`_TimeLimitedKills(None)`）。包みは「無い adapter」ではないので、正式の計画でも始めで拒まれず、読み取りが失敗して UNCONFIRMED で終わっていた。receipt の case のある計画は、始まってから最初の収集で落ちていた。今は：
  - `e6_adapters.is_missing(adapter)`：None か、無い adapter の置き物なら True。`AdapterSet.missing()` はこれで数える（kill の観測器に限らず、どの adapter の None も欠落）。
  - `_kills_time_limited`（`run_e6` の最初）：欠落を先に決める。None は `UnavailableKillObserver()` に替える（包まない）。後の道は D128 の「無い観測器」と同じ。
- **残っている読み取りの覚え**：`_READINGS_OUT` は「観測器の id → その読み取りの thread」。thread が生きている間は thread が観測器を持っているので、id が別の物を指すことはない。戻った呼び出しは、次に見る時に登録から消える。登録そのものは観測器を持たない（弱い参照も要らない形にした。10 章の続きの 8）。
  - 包み（`_TimeLimitedKills.kills`）は、聞く前にこの登録を見る。同じ観測器の別の包みも聞かない。
  - `run_e6` の最初（`_kills_time_limited`）で登録を見て、残っていれば、その run の観測器を `_RefusedKills` に替える。`_RefusedKills.kills` はいつも `KillReadTimeoutError`（「…: an earlier reading has not returned (it was out when the run began)」）。その run の間に前の呼び出しが戻っても、その run は観測器に聞かない。
  - 正式の計画（出どころが `real`）でこの状態なら、adapter の不足と同じ return で BLOCKED（理由 `KILL_OBSERVER_BUSY`、case は `blocked` でその理由を持つ）。`finish` は呼ばれない。`_run_e6` の return の数は変えていない。
  - 遅い戻り値は、その呼び出しだけの入れ物に入り、誰も読まない。
- **属性の取得**：`inner.kills(since, until)` の全部（属性の取得と呼び出し）を thread の中で行う。取得が戻らなければ期限で打ち切られ、観測器は「残っている」と覚えられる。取得が例外を返せば、その例外がそのまま読み取りの失敗になる。

### 11.3 試験（`tests/unit/test_d129_kill_observer_recheck.py`、B だけ、15 件）

| 試験 | 中身 |
|---|---|
| N-1 ×2 | None は欠落（`is_missing`、`missing`、`require`）。None は包まれず、無い観測器の置き物になる |
| N-2 | 正式の計画＋None：始めで BLOCKED（`E6_ADAPTER_MISSING: kill_observer`）、`finish` は呼ばれない |
| N-3 | 正式でない run＋None：拒まれず、省いた理由が 1 回。置き物の時と同じ結果 |
| N-4 | receipt の case の計画＋None：BLOCKED（前は始まってから落ちていた） |
| X-1 | 1 つの包みで期限切れ → 同じ観測器の別の包みは聞かない。戻った後は聞き直し、遅い答えは渡らない。登録は空になる |
| X-2 | 弱い参照も新しい属性も許さない観測器（`__slots__`）でも覚える |
| X-3 | 正式でない run に、読み取りが残っている観測器を渡す：run の `finish` の中で前の呼び出しが戻っても、その run は 1 回も聞かない。終わりの読み取り 2 つが理由付きで失敗（UNCONFIRMED）。遅い答えは報告にも証拠にも無い。戻った後の次の run は聞き直し、遅い答えを受け取らない |
| X-4 | 正式の計画に同じ観測器：BLOCKED（`KILL_OBSERVER_BUSY`）、`finish` は呼ばれず、観測器は聞かれない。対照：戻った後は拒まれない |
| X-5 | 通しの道：1 回目の `run_e6` の中で期限切れ → 残っている間の 2 回目の `run_e6`（正式）は BLOCKED |
| X-6 | receipt の case のある正式でない run に同じ観測器：どの case も収集されず FAIL、case が理由を持つ。観測器は聞かれない |
| X-7 | receipt の case のある正式の計画：BLOCKED、case は `blocked` で理由を持つ |
| G-1 | 属性の取得は読み取りの thread の中。戻らない取得は期限で打ち切られ、覚えられる。例外を返す取得はその例外を通す |
| G-2 | 取得が戻らない観測器の run：待たずに終わる、UNCONFIRMED、期限切れの文 |
| G-3 | 取得が例外を返す観測器の run：読めなかった扱い（UNCONFIRMED）、観測器自身の文 |

- 赤：凍結の B `3f33651` で 15 件全部 failed（両 UID）。試験を 13 件 → 14 件 → 15 件と足したので、赤は最終の file で取り直した（最初の 13 件の記録は `evid/red/first/`、13 failed）。新しい名前（`is_missing`、`_reading_out`）が無くて落ちる試験もある（N-1 の 1 件、X-1、X-2）。ほかは振る舞いで落ちる（例：N-2 は BLOCKED でなく UNCONFIRMED、N-4 は FAIL、X-3 は観測器が 3 回聞かれる、X-4・X-5 は UNCONFIRMED、X-7 は BLOCKED でなく PASS、G-1 は期限切れにならない、G-3 は取得が MainThread）。
- 緑：直しの後、coordinator と adapter を使う B の 41 file・586 件が緑（`evid/green/coord_set_before_commit_uid0.txt`）。

### 11.4 変異（変えた所だけ、両 UID）

B `5c54dd0` で 15 個。両 UID で全部 KILLED。どの pytest も SigIgn `0000000001001000`（`evid/mutants/muts_b_uid{0,1000}.txt`）。

| 変異 | 中身 | 殺した試験 |
|---|---|---|
| M1 | `is_missing` が None を欠落と見ない | N-1〜N-4 |
| M2 | `AdapterSet.missing` が None を数えない | N-1 |
| M3、M3b | None を包む（D128 の形）／None のまま残す | N-1〜N-4／N-1、N-3 |
| M4 | 包みが登録を見ない | X-1、X-2、X-5、G-2、D128 の L-1・L-3・L-4 |
| M5、M5b | 期限切れを覚えない／別の id で覚える | X-1〜X-7、G-1、G-2、L-1・L-3・L-4 |
| M6 | `run_e6` が始めで拒まない（包み直す） | X-3、X-4、X-5、X-7 |
| M7 | 正式の計画を busy で拒まない | X-4、X-5、X-7 |
| M7b | busy がどの run も BLOCKED にする | X-3、X-6 |
| M8 | 拒まれた観測器が「kill は無い」と答える | X-3、X-6 |
| M9 | 属性の取得を期限の外で行う（D128 の形） | G-1〜G-3 |
| M10 | 戻った呼び出しが登録に残る | X-1、X-3、X-4、L-1 |
| M11、M12 | BLOCKED の報告／case が理由を持たない | X-4、X-5、X-7／X-7 |

### 11.5 回帰と静的な検査

| 木 | commit | UID 1000 | UID 0 |
|---|---|---|---|
| B | `5c54dd0` | 8325 passed、失敗 0 | 8325 passed、失敗 0 |

- B の D128 の時（`28ae4ad`）は 8310。増えた 15 は N・X・G の 15 件。git clone の中、走りごとに自分専用の深い basetemp、SigIgn `0000000001001000`。
- **A の全体の回帰は走らせていない**：A のコードは D128 の `40a86d7`（7462 passed、両 UID）から変えていない。この単位の A の commit は文書だけ。文書を読む試験は A・B の文書の commit で走らせた（`evid/green/doc_tests_*`）。
- ruff check、ruff format --check、mypy（strict）、lint-imports（10 kept・0 broken）は B で通った（`evid/static/static_b.txt`）。
- 守る部品：`src`、`tests/prototypes`（c6_foundation を含む）、`e6_harness.py`・`e6_observations.py`・`e6_evidence.py`、`e6_c6.py`、`e6_trust.py` の差分は 0 行。`_Gate` の本文は同じ（`evid/static/protected.txt`）。
- commit：B `5c54dd0`（コードと試験、B だけ）。文書は A が先、B に cherry-pick -x。

### 11.6 未確認のこと・判断を仰ぐ点（10 章の続き）

7. **正式でない run に busy の観測器**：その run の間じゅう聞かない形にした（前の呼び出しが途中で戻っても聞かない）。読み取りは全部失敗になり、receipt の case があれば FAIL、無ければ UNCONFIRMED。「途中で戻れば聞き直す」形もあるが、指示の「始めで拒む」に合わせた。
8. **登録の形**：指示の例は弱い参照だったが、「観測器の id → 読み取りの thread」だけを持つ形にした。thread が生きている間は thread が観測器を持つので id は別の物を指さず、登録は観測器を生かし続けない。弱い参照を許さない観測器（`__slots__`）でも同じに働く（X-2）。
9. **登録は 1 つの process の中だけ**【確認済み：作り】。別の process の `run_e6` には伝わらない。残った thread は daemon なので、process が終われば一緒に消える。launcher が run ごとに process を分けるなら、run をまたぐ再利用は同じ process の中でだけ起きる【未確認：実の launcher の作り。W-C11〜13】。
10. **観測器の「同じ」の決め方**：`run_e6` に渡された object そのもの（identity）で見る。同じ実の観測（同じ tracefs）を指す別の object を渡した時は、別の観測器として扱う【確認済み：作り】。実の adapter を作る時に、1 つの実の観測に 1 つの object とするかを決める必要がある【未確認：W-C11〜13】。
11. **None の扱いの範囲**：`AdapterSet.missing` はどの adapter の None も欠落と数える。None を置き物に替えるのは kill の観測器だけ。ほかの adapter の None は、計画が要る時は BLOCKED、要らない時はそのまま残る（呼ばれない）。
