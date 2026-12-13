# G23：P139 の指摘への直し（証人の足し直し・承認の使用回数の保存・期限の切れた承認）

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`654e8b4` から。元は G23 の指示と P139 の報告（`claude/p139-evidence` `d879cf1` の `reviews/p139/P139_REPORT.md`、`scripts/` と変異の定め `scripts/mut/p139_muts.py`）。G20・G17・G18・G21・G22 の文書は、この木の `docs/reviews/` にある版を読んだ。G11-plan の文書そのものは受け取っていない。

## 1. 要約

- 指 1（証人に 1 回書けないと二度と再起動できない）：P1 が印を上げた後に証人へ足せなかった記録を、印と一緒に「足し直し待ち」として残す。次の書き込みか起動の時に、条件が全部そろった時だけ同じ記録を足し直す。足し直せたら再起動の止め（`WITNESS_ROLLED_BACK`、`RESTORE_BLOCKED`）は起きず、オーナーの再開ができる。それ以外の食い違いは今までどおり止める。
- 指 2 の #20：ExactApproval の使用回数と取り消し（`ApprovalUses`）を P1 の folder（`uses.jsonl`・`uses.head`）に保存し、再起動の後も数える。世代の結び付け（G13 #6）と二重に守る。P139 の変異 M2 を入れても、再起動の後に 2 回目は送られない。
- G13-9：`SpendApproval` の期限が切れたら、前に始めた Run でも新しい call を拒む（`BINDING` / `EXPIRED`）。CHARGE・RELEASE・OUTCOME_UNKNOWN など起きたことの記録は通す。
- 文書：G20 6 章の取り込みの作業の一覧に 6 つを足した（5 章）。オーナーの手での立て直しの手順の下書きを書いた（6 章）。
- 変えた src は pre-3a で足した 3 つの module だけ：`adapters/p1_folder.py`、`runtime/send_entrance.py`、`spend/binding.py`。Phase 2 までの src・型、守る部品、`c6_foundation`、`e6_c6.py` は変えていない。

## 2. 指 1：足し直し

### 2.1 置き場所

- 指示の「P1 の folder」を、P1 の印の folder（`WitnessFolder` の `witness_head.json`）と読んだ。理由は 3 つ。
  1. G18：P1 の folder を古い写しに戻しても、印は戻ってはいけない。待ちの記録は印と一組なので、印と同じ所に置く。
  2. 印と待ちの記録を同じ 1 回の置き換え（`_replace`）で書く。印だけ上がって記録が残らない、という間が無い。
  3. P139 の報告の提案（印の folder に残す）と同じ。
- 形：`witness_head.json` に `"pending"` を足す（`WitnessRecord` の JSON）。待ちが無い時は今までと同じ 5 つの欄だけ。

### 2.2 読む時の確かめ

`WitnessFolder` を開く時と読む時、`pending` は次を全部満たさないと `WITNESS_MARK_BROKEN` で拒む（folder を開かない）。

- `WitnessRecord` として厳しく（strict、余分な欄なし）読める。
- 読み直した記録の正準形が、保存された記録の正準形と bytes まで同じ（欄の抜け、`null` の欄の省きも違いとする）。
- 記録の seq が印の seq と同じ。
- 記録の `witness_hash` が印の `record_hash` と同じ（hash は版・seq・prev・中身・鍵 id・署名の全部を覆う）。

### 2.3 書く時

- `WitnessWriter.write`：印を上げる時に `hold(印, 記録)`（印と待ちの記録を一緒に書く）。証人への append が成ったら `settle(印)`（待ちを消す）。
- `hold`・`pending`・`settle` を持たない印の置き場所（古い偽物など）は今までどおり `raise_mark` だけ（待ちは残らない）。
- 待ちの記録が印の file の上限（`MAX_MARK_BYTES` 64 KiB、PROVISIONAL）を超える時は、書かずに `MARK_TOO_BIG` で拒む（読み戻せない file を書かない）。印も上がらず、支出は止まる（`MARK_NOT_WRITTEN`）。

### 2.4 足し直し（`WitnessWriter.add_waiting()`）

次を全部満たす時だけ、証人へ同じ記録を足す。

1. 待ちの記録が印のもの（seq と hash が印と同じ）。
2. 証人の先頭が印の seq − 1（印の 1 つ前）。
3. 記録の `prev_hash` が証人の先頭の hash（seq 1 なら GENESIS）。

- 証人の印の seq に同じ記録（hash と正準の bytes が同じ）が既にある時（append の答えだけが失われた時）は、足さずに待ちを消す。
- 上のどれかが外れる時は何もしない（None を返す）。印は先に進んだまま残り、後の確かめ（`write` の `WITNESS_NOT_AT_MARK`、復元の判断の `WITNESS_ROLLED_BACK` など）が今までどおり止める。
- 読む・足す・消すのどれかが失敗したら、その台帳の支出を止めて（`WAITING_NOT_ADDED`、seq を取られた時は `WITNESS_SEQ_TAKEN`）raise する。

呼ぶ所は 2 つ。

- 次の書き込み：`write` の始め。
- 起動：つなぎの部品（試験の `Chain.restart_from_folder`）が、folder を開いた直後、印を読んで復元の判断をする前に呼ぶ。失敗したら開いた folder を手放して raise する（次の起動で `FOLDER_IN_USE` にならない）。

### 2.5 「止まりを解き」の読み方

- 解けるのは起動の時の止め：再起動の判断が開き（`WITNESS_ROLLED_BACK` が出ない）、オーナーの再開（`RESTORE_BLOCKED` が出ない）ができる。
- 動いている P1 の止め（G18：書けなかった後に支出を止める）は、次の書き込みで足し直せても解かない。解くのは再起動とオーナー。理由：G18 の決め事を変えない。動いている process の中で止めを解く道を作らない（T02 で固定）。

### 2.6 「一致」の決め方（止めて相談の要否）

- 指示の「証人の先頭が P1 の印の 1 つ前で、その差が足し直し待ちの記録と bytes まで一致する」を、上の 3 つ（印の記録であること、先頭が 1 つ前、prev のつながり）と、保存された記録の正準 bytes の確かめ（2.2）と読んだ。
- 考えた 2 通り：(a) 記録の bytes 全部を比べる、(b) 記録の hash だけを比べる。hash は記録の全部を覆うので (a) と (b) の安全の強さは同じ（違うのは hash の衝突の時だけ）。どちらでも prev のつながりは確かめる。安全の強さが変わる 2 通りは見当たらなかったので、止めずに一番厳しい形（両方）で進めた。

### 2.7 試験

- T01（P139 の 5 つの場面：floor、floor の後の checkpoint、Run の始め、Run の終わり、CHARGE の後の checkpoint。どれも 1 回だけ失敗）：起動で足し直され、印の seq に同じ記録が 1 回だけあり、待ちが消え、再開の後に 1 回だけ送れる。
- T02：次の書き込みで足し直される。動いている P1 は STOPPED のまま。再起動で開く。
- T03（足し直しの途中で落ちる：届かない、答えだけ失われる）：その起動は raise。次の起動で、足されるか、もうあるので足さずに開く（2 回は足さない）。
- T04（待ちの記録を書き換える 5 通り：中身、seq、署名、余分な欄、空白だけの bytes）：印の folder が開かず `WITNESS_MARK_BROKEN`。何も足さない。
- T05・T11（それ以外の食い違い：証人が 2 つ戻った、印の seq に別の記録、1 つ前が別の記録）：止める。足さない。待ちは残る。
- T06・T15・T16・T17（メモリの印）：次の書き込みで足し直す、足したらすぐ待ちが消える、足せなければその台帳を止める、印のものでない記録は足さない。
- T12・T18（印の置き場所）：印の記録でない物は持たない、別の印では消さない、印を越えたら待ちは消える、大きすぎる記録は書かない、欄の抜けた記録は拒む。

### 2.8 期待を変えた古い試験

- `test_g22_permit_stop.py` の 2 つ（P138 R2・R5 の場面）：証人が 1 回だけ書けなかった後、hold を返す checkpoint の始めで待ちの floor（または checkpoint）が足し直されるので、call は raise せずに `STOPPED` で終わる（G22 では `WitnessWriteError` / `WITNESS_NOT_AT_MARK` で raise）。送らない・入口が止まる・hold が返る・月の数が下がらない、の確かめはそのまま。
- 証人が戻らない場面を 2 つ足した（`test_a_waiting_call_is_not_sent_when_the_witness_stays_down`）：足し直せず raise、印は 1 つ先のまま、送らない。

## 3. 指 2 の #20：ApprovalUses を P1 の folder に

- 新しい連鎖 `uses.jsonl` と先頭の印 `uses.head`（台帳・binding と同じ作り）。行は正準 JSON `{"v","seq","prev","op","approval_id"}`、`op` は `use` か `revoke`。hash は領域 `agent-core/v1/p1-folder/uses\0` 付き。開く時に全部の行を確かめて数え直す（seq・prev・欄・op が外れたら `CHAIN_BROKEN`）。
- `DurableApprovalUses`（`P1Folder.approval_uses`）：答えは `ApprovalUses` と同じ。書いて fsync してから数える。書けなければ数えず、folder を止める（`WRITE_FAILED` / `WRITE_OUTCOME_UNKNOWN`、G18 と同じ）。
- 入口の引数の型を `UseCounter`（Protocol）にした。`ApprovalUses` そのものは変えていない。adapters は runtime を import できない（層の約束）ので、folder の側は同じ答えの別の class にした。
- つなぎ：試験の `Chain` は folder がある時 `folder.approval_uses` を使う。再起動では、オーナーの承認の id の連番を引き継ぐ（オーナーの数は P1 の process より長生き）。
- folder の file が 1 つ増えた（`uses.head`、使うと `uses.jsonl`）。file の一覧を数える古い試験（G17 2 つ、G18 1 つ）に足し、G18 の「印 1 つで再起動」に `uses.head` の場合を 2 つ足した。
- 二重の守り：P139 の M2（restore_gate の承認の action を世代に結び付けない）を入れても、T08（再起動の後、同じ id・同じ要求の承認をオーナーが今の世代で署名し直しても `APPROVAL` / `USED`、2 回目は送らない）が両 UID で通る（8 章）。
- T07（使用と取り消しが開き直しても残る）、T13・T19（行の入れ替え、prev の書き換え（先頭の印も合わせた形）を拒む）、T14（使用が書けない：送らない、folder が止まる、再起動の後も数えていない）。

## 4. G13-9：期限の切れた SpendApproval

- `BindingBook.check_call(run_id, *, current_epoch, now)`：今の世代の確かめの後に、承認の期間（`valid_from` ≦ now < `expires_at`）を確かめる（`EXPIRED`、`NOT_YET_VALID`）。`now` は省けない引数にした（呼び手が時刻を渡し忘れて素通りする形を作らない）。
- 入口は `now=self._wall.now()` を渡す。`DurableBindingBook.check_call` も渡す。
- 起きたことの記録（CHARGE・RELEASE・OUTCOME_UNKNOWN・hold の清算）は `check_call` を通らないので通る。Run の始め（`start`）は前から期間を確かめている。
- 呼び手の試験 7 か所（G13 6、G17 1）と G14・G18 の差し替え関数に `now` を足した。
- T09：期間の中では送れる。期限の後、前に始めた Run の call は `BINDING` / `EXPIRED`、送らない。その後も CHARGE 4・OUTCOME_UNKNOWN 10・RELEASE は記録され、新しい Run は始められない。T10：本の確かめが時刻を見る。

## 5. 取り込みの作業の一覧に足したもの（G20 6 章に追記）

G20 の文書 6 章に次を足した（G23 で追記と書いた）。

1. 足し直し：本物の証人・本物の folder の上で、起動の手順の始めに `add_waiting()` を呼ぶ。
2. 立て直しの手順：6 章の下書きを取り込みの時に確かめて決める。
3. OWN-2 の設定：Receipt の鍵・証人の鍵・folder の持ち主と権限・置く場所を、実の鍵の決定（0.2-2）と合わせて決める。
4. つなぎの部品が行う復元の手順：folder を開く → 待ちの記録を足し直す → 印を読む → 復元の判断 → `RestoreApplication` → オーナーの再開。今は試験の `Chain.restart_from_folder` だけ。
5. backup の中身：P1 の folder の全部の file（`ledger.*`・`bindings.*`・`uses.*`・`checkpoint.json`・`folder.json`）。証人の印の folder は backup から戻さない（G18）。
6. 本番では harness を P1 と別の process で動かす。

あわせて、6 章 1 行目の「使用回数の保存」（#20）は G23 で済んだと書いた。

## 6. オーナーの手での立て直しの手順（下書き）

**PROVISIONAL ではなく DRAFT の下書き**。本物の証人・本物の folder・本物のつなぎの部品はまだ無いので、手順は試していない。どの場合も、まず P1 を止めたまま、P1 の folder・印の folder・証人の写しを取ってから始める。folder の file を手で書き換えない（印を下げる、待ちの記録を消す、行を消すと、巻き戻しの守りが外れる。書き換えは開く時に拒まれる）。

### 6.1 証人が戻らない時

- 様子：P1 は止まり（`WITNESS_NOT_WRITTEN` など）、再起動しても足し直せずに raise するか、印が証人の先頭より先で `WITNESS_ROLLED_BACK`。
- 手順の案：
  1. 証人がしばらくで戻るなら待つ。戻ったら再起動するだけ（足し直しが働く）。
  2. 証人そのものが別の写しから戻せるなら、戻した証人の先頭が P1 の印の 1 つ前か印と同じであることを確かめてから再起動する。もっと前なら、その間の記録が失われたので 6.1-3 へ。
  3. 証人を失った（戻らない）時：新しい証人を始めるかどうかはオーナーの決め事（未決）。新しい証人は新しい台帳 id で始め、古い台帳の月の数を下回らない値から数える、という案。手での印の書き換えはしない。

### 6.2 確定の CHARGE を失った時

- 様子：P1 の folder を古い写しから戻した、または台帳の後ろが失われ、証人の checkpoint にある CHARGE が台帳に無い。
- 今の部品の動き：復元の判断が証人の月の数を floor にし（G12）、台帳に無い call は最大の値で OUTCOME_UNKNOWN にする（G21 R9）。数は多めになり、少なくはならない。
- 手順の案：
  1. 再起動し、復元の判断と `RestoreApplication` に任せる（多めに数えた形で開く）。
  2. 実の請求（提供元の記録）と台帳を、オーナーが月ごとに見比べる。
  3. 多めの分を戻す記録の型は無い（未決）。月が変わるまで多めのまま運ぶ、という案。

### 6.3 作りの途中で落ちた folder

- 様子：P1 の folder を初めて作る途中で落ちた。
- 今の部品の動き：先頭の印だけがあり `folder.json` が無いなら、開く時に残りを作り終える（`_prepare`）。記録の file があって `folder.json` が無いなら `NOT_MADE` で開かない。
- 手順の案：
  1. `NOT_MADE` の時：中の記録が本物か分からないので、その folder は使わない。写しを取って脇に置き、空の folder から作り直す（初めての起動として）。証人に既に記録があれば、初めての起動は証人と合わず止まるので、6.1-3 と同じくオーナーの決め事になる。
  2. G23 より前に作った folder（`uses.head` が無い）は `HEAD_MISSING` で開かない（8 章 限界）。

## 7. 試験

- 新しい試験：`tests/unit/test_g23_p139_fixes.py`（28）。
- 期待を変えた・足した古い試験：2.8、3 章、4 章のとおり（G13、G14、G17、G18、G22）。
- 試験の支え：`tests/pre3a_support/chain.py`（folder の使用回数、id の連番の引き継ぎ、起動の足し直し、メモリの印の待ち）。

## 8. 結果

- 赤（`654e8b4` に新しい試験だけを入れた木、両 UID、SigIgn `0000000001001000`）：18 失敗・1 通過（T05：それ以外の食い違いは前から止まる）。失敗の理由は、T01×5 と T02 が `WITNESS_ROLLED_BACK` / `WITNESS_NOT_AT_MARK`、T03×2 が raise しない、T04×5 が待ちの記録が無い、T06 が足し直されない、T07 が `approval_uses` が無い、T08 が 2 回目が送られる、T09 が期限の後も送られる、T10 が `now` を受けない。その時の試験は 19。T11〜T19 は直しの後に変異を殺すために足した。
- 直しの後：G23 の試験 28 通過。関係する試験（G10〜G23、S1、S2）1052 通過（足す前の数）。
- 変異（変えた所だけ、両 UID、SigIgn `0000000001001000`）：28 のうち 27 を殺した。1 回目に 6 つが生き残り（W04・W05・W09・W10・F02・F12）、T15〜T19 を足して 5 つを殺した。W04（証人の先頭の seq を確かめない）は同じ値：証人の `read(from)` は `from` からの記録を返す約束なので、先頭が 1 つ前より前なら空になって先に止まり、ほかの記録が来ても prev・同じ記録の確かめで止まる。確かめは守りの重ねとして残した。
- P139 の M2 を直しの後の木に入れる：T08 を含む G23 の試験 23 が両 UID で通る（M2 では 2 回目は送られない）。
- 静的検査：ruff、ruff format、mypy（503 file）、import-linter（14 の約束を守る）、守る部品の AST の確かめ（`654e8b4` と同じ）。
- 秘密の検査：commit の前（index）・後（commit）とも rc 0。
- 全体の回帰（`1854663` の clone の中、両 UID、wrapper 経由、SigIgn `0000000001001000`）：UID 0・UID 1000 とも 8715 通過、141 選ばず、失敗 0。UID 1000 の 1 回目は、作業の folder `/tmp/g23` を 711 にしていたため UID 1000 が folder を読みで開けず、file broker の確かめ（`AREA_UNSAFE`・`HOME_UNSAFE`）で 137 失敗・251 誤りになった。755 に戻して UID 1000 だけ走らせ直した（1 回目の記録も証拠に残した）。コードの問題ではない。

## 9. 限界

- 本物の証人・本物の folder・本物のつなぎの部品はまだ無い。足し直しは偽物の証人と試験の `Chain` の上でだけ確かめた。
- 動いている P1 の止めは足し直しても解かない（2.5）。止まった P1 が送るには、再起動とオーナーの再開が要る。
- 待ちの記録は 1 つだけ。印は記録 1 つごとに上がり、足せなければ止まるので 2 つ目は生じない。
- 待ちの記録が 64 KiB を超える場合（checkpoint の封筒が数百を超える時）は `MARK_TOO_BIG` で止まる。上限の見直しは取り込みの時に。
- G23 より前に作った P1 の folder（`uses.head` が無い）は `HEAD_MISSING` で開かない（閉じる側に倒した）。pre-3a の folder は本番で使っていない。使っていた folder を開くには、空の使用の連鎖の先頭の印を足す手順が要る（使用回数は前はメモリだけだったので、数は 0 から）。
- `uses.jsonl` は使用ごとに 1 行増える。切り詰め（compaction）は無い。
- ApprovalUses の型（`runtime.send_entrance`）・ExactApproval の型は変えていない。期限の確かめは SpendApproval の期間だけ。ExactApproval の期限は前から入口が確かめている。

## 10. 判断を仰ぐ点

1. 「P1 の folder」を P1 の印の folder と読んだ（2.1）。P1 の folder（台帳の側）に置く形にするか。
2. 動いている P1 の止めは足し直しても解かない（2.5）。足し直せたら動いている P1 も止まりを解く形にするか。
3. 証人を失った時（6.1-3）と、確定の CHARGE を失って多めに数えた分（6.2-3）の扱い。
4. G23 より前の folder を開く手順（9 章）を部品に入れるか、手順だけにするか。
