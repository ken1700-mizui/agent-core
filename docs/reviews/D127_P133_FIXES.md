# D127：P133 の直し（kill を run の始まりから finish の後まで読む、試験の無かった枝、文書の幅の訂正）

> 文書の状態：**DRAFT**（開発の側の記録。独立の審査は受けていない）。D126 の文書（`docs/reviews/D126_P132_FIXES.md`）の続き。
> 作成：2026-12-10（Claude Code ①、main-dev）
> 対象：A `impl/phase-2-evaluation`、B `dev/weekend-e6-development`
> 凍結の木：A `5bdefb8`、B `bb53b86`（始める前に remote の A・B がこの SHA のままであることを確かめた）
> 入力：D127 の指示文（`evid/instruction/D127_instruction.txt`）、P133 の報告（`claude/p133-evidence` `3e18fd5` の `reviews/p133/P133_REPORT.md` と `scripts/`）
> 費用 $0。CI・有料 API・本物のモデル・外部 VM・E-5/E-6 の実行・特権の試験・PR はしていない。秘密は書いていない。守る部品・`tests/prototypes/c6_foundation`・`e6_c6.py`・`e6_trust.py` は変えていない（5 章）。

確かめた事実と推測を分けて書く。推測や未確認のものは、そう書く（6 章）。

## 0. まとめ

| 指示 | したこと | 結果 |
|---|---|---|
| 1. P133 #1（低）：run の両端の幅 | kill を数え始める時刻を `run_e6` の最初にした。`finish` が戻った後にもう 1 回読む。どの実行にも入らない kill は run を FAIL にする | 1 章。B だけ（`e6_coordinator.py`） |
| 1 の但し書き：偽の世界の `finish` の中の正当な kill | **起きない**（試験 S-3、coordinator を使う 42 file・660 件が緑のまま）。止める場面は無かった | 1.3 |
| 2. 試験 (a)〜(d) | (a) S-1、(b) S-2、(c) K-5、(d) S-4。ほかに、直しで足した枝の試験 S-3、S-5〜S-11 | 2 章 |
| 3. 文書 | D126 の 1 章の題、STATUS 1.2、OWNER_DECISIONS の D125b-1 の qualname の注、E-6 の VM の項目 | 3 章 |

- 変異：A 1 個、B 18 個。P133 の生き残り B13・Q1・Q1b・B1 を含む。結果は 4 章。
- 全体の回帰と静的な検査は 5 章。判断を仰ぐ点は 7 章。

## 1. P133 #1：run の始まりから finish の終わりまでの kill を読む【確認済み】

### 1.1 何が開いていたか（P133 の報告のとおり）

- D126 の木では、数え始めの時刻（`kills_unread`）を `_run_e6` の中の、run 自身の準備（承認の確認、collector、`observe_run`、diagnostic の用意）の後でとっていた。その前の `run_e6` の中の kill は誰も読まなかった。D125b の前の木（`a9a3dd7`）では、偽の観測が世界の全部の kill を答えたので、この場面は FAIL だった（P133 の `item1_kills_a9a3dd7_uid*.txt`。この単位では `a9a3dd7` を走らせ直していない）。
- 最後の読み取りは finalization の `p1_final_reading` の段（`finish` の前）だった。`finish` の中の kill は、どの木でも誰も読まなかった。

### 1.2 直し（B の `e6_coordinator.py` だけ）

| 所 | 中身 |
|---|---|
| `run_e6`・`_Progress.kills_unread_ns` | 「まだ誰も読んでいない最初の時刻」を `_Progress` に持たせ、`run_e6` の最初の文でとる。`_run_e6` の中の list（`kills_unread`）はやめた |
| `_LastKills.read` | run の終わりの読み取り。読んでいない最初の時刻から今までを観測に聞く。見つけた kill は窓の外の kill として最後に収集した実行に記録し（export と replay がそこで判定する）、理由の文を `outside` に持つ。読めなければ `unreadable` に理由を持ち、その幅は読んでいないままにする（次の読み取りがもう一度聞く） |
| `_finish_and_read` | finalization の `finish` の段の中で、`finish` が戻った後に `_LastKills.read` を呼ぶ。段は足していない（finalization の承認済みの操作の数は変わらない） |
| `_run_e6`（finalization の後） | 終わりの読み取りが見つけた kill を受入が判定しない時（finalization の判定が受入の代わりに立つ時、または収集した実行が 1 つも無い時）は、run の判定を FAIL にする（理由は「a kill outside every case's window (target)」） |
| `_kills_of_a_late_finish` | finalization が `finish` を呼べず、`run_e6` が後から呼んだ時（`LATE_FINISH`）、その後にも読む。証拠は封じた後なので、見つかれば報告を FAIL にして理由を足す |

- 読み取りは 2 回（`finish` の前と後）。`finish` の前の読み取りは D126 のまま残した（指示の「finish の後にも」）。
- kill の観測が無い run（`_Unavailable`）には聞かない。receipt の case はどれも kill の観測を要るので、その run は receipt の case を走らせていない。
- 止まった run（処置が unsafe・emergency・回復未確認）では読まない。今までの決まり「止まった run では何も読まない」のまま。その run は処置で FAIL になる（S-9・S-10）。
- 判定（`e6_cases`）、`e6_collect`、`e6_fc08`、`e6_trust` は変えていない。

### 1.3 偽の世界の finish の中に正当な kill は起きるか：**起きない**【確認済み】

- 偽の世界の `finish`（`FC08Run.finish`：収集の封じ、writer・broker・supervisor・P1 の journal の解放）の前と後で、観測が記録した kill の数は同じ（S-3、形 (c)・(d)）。
- 直しの後、coordinator を使う B の 42 file は緑のまま（直しの直後の確かめは 660 件、`evid/green/coordinator_set_B_before_commit_uid0.txt`。最後の commit では全体の回帰、5 章）。`finish` の中に正当な kill があれば、きれいに終わるはずの run が FAIL になって落ちる。
- 受け入れる規則は作っていない。実の世界については 6 章と STATUS 1.2。

### 1.4 既存の試験で期待を変えたもの（1 件）

- `test_d126_kill_windows.py` W-6（観測が run の終わりに答えられない）：理由の数を 1 から 2 に変えた。理由：D127 で `finish` の後にも読むので、いなくなった観測はその読み取りも失敗させ、両方の理由が並ぶ。判定（UNCONFIRMED）は同じ。

## 2. 試験

B `tests/unit/test_d127_kill_run_span.py`（S）、A・B `tests/unit/test_d126_kill_outside_windows.py`（K-5）。「凍結」は B `bb53b86` に今の試験を置いた結果（両 UID で同じ）。

| 試験 | 指示 | 中身 | 凍結 | 今 |
|---|---|---|---|---|
| S-1 ×4 | (a) | 余計な kill を、run 自身の準備の中（`observe_run` の所）と、最初の case の直前に入れる。形 (c)・(d)。最初に収集した case が窓の外として読み、run は FAIL（受入・replay が FAIL、正式の判定はきれいな終わりではない） | 準備の中の 2 件が赤。直前の 2 件は held（変異 B13 を殺す） | 緑 |
| S-2 ×4 | (b) | 余計な kill を `finish` の中（世界の解放の前と後）に入れる。形 (c)・(d)。run は FAIL。replay も FAIL | 赤 | 緑 |
| S-3 ×2 | — | きれいな run で、観測に聞いた幅が隙間も重なりも無く並ぶ。最初の幅は run の準備より前に始まり、最後の幅は `finish` が戻った後に終わる。`finish` の前後で kill の数は同じ。きれいな終わり | 赤 | 緑 |
| S-4 | (d) | C-01 を収集できなかった run（実行が残らない）で、C-01 の drive の中の余計な kill を、次に収集した FC-01 が窓の外として読む。受入は FAIL（変異 B1 を殺す） | held | 緑 |
| S-5 | — | `finish` の後の読み取りに観測が答えられない時、run は UNCONFIRMED（理由 1 つ） | 赤 | 緑 |
| S-6・対照 | — | 収集した実行が 1 つも無い run の余計な kill は、run を直接 FAIL にする。対照（kill 無し）は kill の理由を持たない | 赤・held | 緑 |
| S-7 | — | finalization が `finish` を呼べなかった run（UNCONFIRMED）の、後からの `finish` の中の余計な kill は run を FAIL にする。対照は UNCONFIRMED のまま | 赤 | 緑 |
| S-8 | — | 最後の case の後の余計な kill と、観測の 1 回だけの失敗。`finish` の前の読み取りは失敗し、後の読み取りが同じ幅をもう一度聞いて kill を見つける。finalization の判定が立つので、run は直接 FAIL（kill の理由が先、失敗した読み取りの理由が後）。kill は最後の実行に 1 回だけ記録される | （直しの後に足した） | 緑 |
| S-9 | — | 最初の case の片付けが確かめられず止まった run では、観測に何も聞かない | 同 | 緑 |
| S-10 | — | 止まった run の後からの `finish` の後にも聞かない | 同 | 緑 |
| S-11 | — | receipt の case が無く kill の観測も無い run には聞かない（「読めなかった」の理由が出ない）。対照：失敗する観測なら UNCONFIRMED | （1 回目の変異の後に足した） | 緑 |
| K-5 ×2（A・B） | (c) | C-01・J-01 の窓で、ほかの承認済みの receipt の target の帰属の無い kill は UNCONFIRMED「no attribution of the kill of …」（変異 Q1・Q1b を殺す） | held（判定は正しかった。試験が無かった） | 緑 |

- 赤のまとめ：凍結の B `bb53b86` で、S-1〜S-7 の 15 件は 11 failed・4 passed（両 UID、`evid/red/kill_run_span_frozenB_bb53b86_uid*.txt`）。S-8〜S-11 は直しの後に足した試験で、凍結の木では走らせていない（変異で確かめた。4 章）。
- K-5 に赤は無い（今の働きを固定する試験。変異 Q1・Q1b が赤の代わり）。

## 3. 文書

- D126 の文書：1 章の題を直し、D127 の訂正の注を足した。8 章の 2 行と 9 章の 4 に、D127 で変わったことを足した。
- STATUS 1.2：kill の観測の幅の行を、直した後の幅（`run_e6` の最初から `finish` の終わりまで）に合わせた。「`finish` の中の kill」の行を足した。
- OWNER_DECISIONS：D125b-1 の行は変えていない。注の節に qualname の注を 1 行足した（D127 の指示による）。

## 4. 変異（変えた所だけ、両 UID）

最後のコードの commit（A `2ccf00e`、B `e76d987`）で走らせた。両 UID で同じ結果。どの pytest も SigIgn `0000000001001000`（`evid/mutants/muts_{a,b}_uid{0,1000}.txt`）。

| 変異 | 木 | 中身 | 結果 | 殺した試験 |
|---|---|---|---|---|
| Q1（P133） | A | J・C の窓の帰属の無い kill を受け入れる | KILLED | K-5 ×2 |
| Q1b（P133） | B | 同じ（B の判定） | KILLED | K-5 ×2 |
| B13（P133） | B | 最初の case の前の幅を読まない | KILLED | S-1、S-3、S-4 |
| B1（P133） | B | 収集できなかった case も「読んだ」と数える | KILLED | S-4、S-6 |
| N1 | B | 数え始めを run 自身の準備の後に戻す（D126 の作り） | KILLED | S-1、S-3 |
| N2 | B | `finish` の後に読まない | KILLED | S-2、S-3、S-5、S-8、W-6 |
| N3a | B | 終わりの読み取りの kill を最後の実行に記録しない | KILLED | S-2、S-8、W-3 |
| N3b | B | 終わりの読み取りの kill の理由を持たない | KILLED | S-6、S-7、S-8 |
| N4a | B | 受入が判定しない kill で run を落とさない | KILLED | S-6、S-8 |
| N4b | B | 実行が 1 つも無い時だけ落とす（finalization の判定が立つ時は落とさない） | KILLED | S-8 |
| N4c | B | finalization の判定が立つ時だけ落とす（実行が無い時は落とさない） | KILLED | S-6 |
| N5 | B | 終わりの読み取りが「読んだ所」を進めない（同じ幅を 2 回聞く） | KILLED | S-3 |
| N6 | B | 失敗した読み取りを「読んだ」と数える | KILLED | S-8 |
| N7 | B | 止まった run でも `finish` の後に読む | KILLED | S-9 |
| N8 | B | 後からの `finish` の後に読まない | KILLED | S-7 |
| N9 | B | 止まった run の後からの `finish` の後にも読む | KILLED | S-10 |
| N10 | B | 後からの `finish` の kill を理由に出すが、run を FAIL にしない | KILLED | S-7 |
| N11 | B | 失敗した読み取りの理由を残さない | KILLED | S-5、S-8、S-11、W-6、`test_d70_b_mutations` の 1 件 |
| N12 | B | kill の観測が無い run にも聞く | KILLED | S-11 |

- A 1/1、B 18/18。P133 の生き残り 4 個（B13・Q1・Q1b・B1）は全部死んだ。
- 1 回目の走り（B `f7c38f7`）では N12 が両 UID で生き残った（始まった run で kill の観測が無いものが試験に無かった）。S-11 を足して走らせ直した。1 回目の記録は `evid/mutants/first/`。
- N12 だけは coordinator を使う 42 file 全部で走らせた。ほかは S・W と `test_d121_b_run_returns.py`・`test_d70_b_mutations.py`。

## 5. 回帰と静的な検査

### 5.1 全体の回帰（git clone の中、両 UID、単位の最後に 1 回）

| 木 | commit | UID 1000 | UID 0 |
|---|---|---|---|
| A | `2ccf00e` | 7456 passed、失敗 0 | 7456 passed、失敗 0 |
| B | `e76d987` | 8290 passed、失敗 0 | 8290 passed、失敗 0 |

- A の D126 の時（`d89930a`）は 7454。増えた 2 は K-5 ×2。
- B の D126 の時（`2c066bc`）は 8269。増えた 21 は K-5 ×2 と S ×19（S-1 ×4、S-2 ×4、S-3 ×2、S-4〜S-11 の 9 件）。
- どの pytest も SigIgn `0000000001001000` を記録した。走りごとに自分専用の深い basetemp を使い、終わった後に消した。`/tmp` の mode は 1777 のまま。
- 変異の走りが終わってから、続けて走らせた（`evid/regression/`）。

### 5.2 静的な検査

- ruff check、ruff format --check、mypy（strict）、lint-imports（10 kept・0 broken）は A・B とも通った（`evid/static/static_{a,b}.txt`）。
- secret_scan は commit ごとに index と commit の両方で走らせた（指摘 0）。

### 5.3 守る部品

- `src`、`tests/prototypes`（c6_foundation を含む）、`e6_harness.py`・`e6_observations.py`・`e6_evidence.py`、`e6_c6.py`、`e6_trust.py` の差分は、凍結の木から A・B とも 0 行（`evid/static/protected.txt`）。
- 守る名前（`_Gate`・`_running` など）の中身は変えていない。`_Gate.step` は今までどおり使うだけで、`finish` の段の中で読むので段の数も変わらない。

### 5.4 commit

| A | B | 中身 | patch-id |
|---|---|---|---|
| `2ccf00e` | `36e03ac` | 試験だけ：K-5（J・C の窓の帰属の無い kill は UNCONFIRMED） | 同じ |
| — | `f7c38f7` | P133 #1（B）：kill を `run_e6` の最初から `finish` の後まで読む。試験 S-1〜S-10、W-6 の期待 | B だけ |
| — | `e76d987` | 試験だけ（B）：S-11 | B だけ |
| この文書の commit | 同（cherry-pick -x） | 文書だけ：この文書、D126 の記録の訂正、STATUS、OWNER_DECISIONS の注 | STATUS の文脈で違う見込み |

- push は A・B とも普通の push。push の前に remote の head が凍結の SHA のままであることを確かめる。

## 6. 未確認のこと・推測

- 実の run の `finish` の中で正当な kill が起きるか【未確認：E-6 の VM。STATUS 1.2】。起きれば今の決まりでは FAIL。
- 実の kill の観測が、`finish` の後の読み取りに finalization の時間の中で答えられるか【未確認：E-6 の VM】。答えが遅れて段の期限を過ぎれば、今の作りでは finalization が安全でない終わりになり、run は FAIL になる【推測：`_Gate.step` の作りから。試験は無い】。
- `run_e6` が呼ばれる前（世界の用意）の kill は、coordinator の数える幅の外【確認済み：作り】。偽の観測は用意の時からの kill を持っているが、`run_e6` の最初より前は聞かない。
- 止まった run の kill は読まない。その run は FAIL だが、理由に kill は出ない【確認済み：S-9・S-10】。
- `a9a3dd7` での場面の結果は P133 の記録を使った。この単位では走らせ直していない。

## 7. 判断を仰ぐ点

1. **finalization の判定が立つ時の kill**（1.2）：指示に無い直しを足した。終わりの読み取りが見つけた kill は、finalization の判定（UNCONFIRMED）が受入の代わりに立つ時も、run を FAIL にする（S-8）。case の収集が読んだ窓の外の kill（case の間）は、その時は今までどおり finalization の判定のままで、実行の中に記録だけが残る。そろえるなら指示を。
2. **後からの `finish`**（1.2）：指示に無い読み取りを 1 つ足した（S-7）。証拠は封じた後なので、kill は報告の理由にだけ出て、export には入らない。その run はもともと受入されない。
3. **止まった run では読まない**（1.2）：今までの決まりに合わせた。止まった run でも kill を読んで理由に出すなら指示を。
4. **`run_e6` より前の kill**（6 章）：数える幅の外のまま。世界の用意の時からを数えるなら、観測を作る側（launcher）の決まりが要る。
