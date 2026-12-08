# G06f：Q14 の直し（外した押さえの使い回し、印の file の確かめ、試験）

> 文書の状態：**DRAFT**（2026-12-08 UTC。2〜4 章は実装の前に書き、1・5〜9 章は実装と試験の後に書く）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。
> 元：設計担当の指示「G06f：②の Q14（G06e の点検、木 `7d2b7c2`）の直し」。②の点検は `agent-core-evidence` `claude/q14-evidence` `fb628a4` の `reviews/q14/Q14_REPORT.md`。
> 始めの木：`dev/pre-3a` `2c8d9fc`（G09 の文書の commit。G09 はここで止めて、G06f を先にする）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

（実装と試験の後に書く）

## 2. 設計担当の決定と、Q14 の指摘

| 決定 | Q14 | 中身 |
|---|---|---|
| 1 | 3-1（中）、3-2 | 一度外した押さえは使い回さない。`hold_next_month` が外した押さえを見つけたら `HOLD_SETTLED` で拒む。呼び手は新しい `call_id` で押さえを取り直す（その時は今の月の止めと上限で判定される）。`MONTH_RESUME` は外した押さえの `unsent` を戻さない。Q14 の場面（1 回目と 2 回目の止め、二つの handle）と、外した後に同じ呼び出しを聞き直す試験を足す |
| 2 | 2-3 | 壊れた形の印（JSON でない、MAC の形が違う）も、MAC が合わない印と同じく拒む。初めから読み直さない（`MARK_MISSING` の守りを外さない） |
| 3 | 2-5 | 印の file は `O_NONBLOCK`・`O_NOFOLLOW` で開き、`fstat` で普通の file か確かめてから読む |
| 4 | 2-6 | 印の置き場の親の folder の権限（group・other が書けない、または sticky）と、印の file の hard link の数（1）を確かめ、合わなければ拒む |
| 5 | 4-2 | 印の file の確かめ（持ち主、種類、大きさ、一時 file の `O_EXCL`・`O_NOFOLLOW`）を消す変異 6 個（Q14 の X01〜X06）を殺す試験を足す |
| 6 | 4-3 | 名前が前の作り（client が記録を持つ）のままの試験 2 つの名前を直す |
| 7 | 2-4、1-2 | 古い印を戻した時の巻き戻しと、P1 が書いた直後の記録を P3 が失う順は、今は見つけられない限界として文書に書く |

## 3. 直し（設計）

### 3.1 決定 1：外した押さえは使い回さない

- `SpendLedger.hold_next_month`：
  - 書き（同じ呼び出しの書き直しなら、見つけた記録を返す冪等の道）の後、その時の状態で押さえを見る。
  - 押さえが `settled`（外した、または `settle_hold` で閉じた）なら、`SpendRefusedError("HOLD_SETTLED")`。月の止めより先に見る（止まっている間でも、再開の後でも、同じ答え）。
  - 外していない押さえは、今までどおり（止まっていれば `HOLD_MONTH_STOPPED`、そうでなければ記録を返す）。
  - 【提案・判断を仰ぐ】`kept` を残して閉じた押さえ（送って、終わった呼び出し）も同じく拒む。閉じた押さえの呼び出しをもう一度送ると、数えない額が出るので。決定の文は「外した押さえ」なので、ここは 8 章に出す。
  - 例外の型は `SpendRefusedError`（`settle_hold` の `HOLD_SETTLED` と同じ）。何も書かない（見つけた記録を返す道）。送りの門は、どの例外でも送らない（G06d その 4）。
- 呼び手が新しい `call_id` で押さえを取り直す時は、今までどおり新しい `HOLD_NEXT_MONTH` を書き、今の月の止めと上限で判定する（変えない）。
- `SpendLedgerState` の `MONTH_RESUME` の fold：その月の押さえのうち、`settled` でないものだけ `unsent=False` にする。外した押さえの `unsent` はそのまま（`True`）。
- 変えないもの：`settle_unsent_hold` の確かめ、`settle_hold`、押さえの和と月の合計。

### 3.2 決定 2：壊れた形の印を拒む

- `read_checkpoint` は、形の壊れた印（JSON でない、UTF-8 でない、重なった key、`NaN` などの定数、dict でない、欄が違う、版が違う、`body` が dict でない、MAC の形が違う）を `SpendIntegrityError("CHECKPOINT_BROKEN", 0)` で拒む。`None` は返さない（戻り値は `SpendLedgerState`）。
- 理由の名は `CHECKPOINT_SIGNATURE` と分ける（オーナーが、形が壊れたのか、書き換えられたのかを見分けられるように）。扱いは同じ：初めから読まない。オーナーが印を消すと、P1 は初めから読む（今までの「印が無い」の道）。
- `SpendLedger.checkpoint_problem`（`"BROKEN"` の時だけ値があった）は、もう値を持たないので消す。
- 変えないもの：印が無い（file が無い、`load` が `None`）時は初めから読む。

### 3.3 決定 3：FIFO などで止まらない

- `SpendCheckpointFile.load` は `os.open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)` で開く。FIFO は書き手を待たずに開く。その後の `fstat` の `S_ISREG` で `NOT_A_FILE`。
- 普通の file では `O_NONBLOCK` は読みを変えない【推測：Linux の普通の file の読みは `O_NONBLOCK` を見ない。試験で読み戻しを確かめる】。

### 3.4 決定 4：親の folder と hard link

- `_check_dir`（`load` と `save` の両方の初め）に足す：
  - 印の folder の親を `os.stat` で見る（symlink はたどる：名前を入れ替えられるのは、実際に folder を持つ親なので）。folder でなければ `DIR_UNAVAILABLE`。
  - 親の mode に group か other の書き（`0o022`）があり、sticky（`S_ISVTX`）が無ければ `PARENT_NOT_PRIVATE`。
- `load` の `fstat` の後：`st_nlink != 1` なら `LINKED`。
- 親の持ち主は決定に無いので見ない（8 章に出す）。親より上も見ない（配備の文書に書く。7 章）。

### 3.5 決定 5：Q14 の X01〜X06 を殺す試験

- X01（file の持ち主）・X02（folder の持ち主）：UID 1000 では別の持ち主の file を作れないので、試験では adapter の `os` を、`fstat`・`lstat` の `st_uid` だけを変えて返す代わりの物にする（ほかは本物の `os` に渡す）。理由が `NOT_PRIVATE`・`DIR_NOT_PRIVATE` であることを見る。
- X03（`S_ISREG`）：FIFO と folder を置き、理由が `NOT_A_FILE` であることを見る（今の試験は理由を見ていない）。
- X04（`S_ISDIR`）：folder の場所に 0600 の普通の file を置き、理由が `DIR_UNAVAILABLE` であることを見る。
- X05（読む前の大きさ）：上限を超える file では、`os.read` が一度も呼ばれずに `TOO_LARGE` になることを見る（大きな file を読み始めない）。
- X06（一時 file の `O_EXCL`・`O_NOFOLLOW`）：`save` が一時 file を消した直後（`os.unlink` の後）に、一時 file の名前へ外の file への symlink を置く（競争の場面）。`save` は `WRITE_FAILED` で、外の file は変わらないことを見る。

### 3.6 決定 6：試験の名前

- `tests/unit/test_g06d_q09_fixes.py`：
  - `test_p1_reads_only_after_the_records_it_holds` → `test_the_client_keeps_nothing_and_p1_reads_on_from_its_mark`
  - `test_a_read_that_fails_part_way_keeps_the_pages_before` → `test_a_read_that_fails_part_way_hands_over_the_pages_before`
- 中身は変えない。

### 3.7 決定 7：限界として書くもの（7 章に書く）

- 2-4：古い印を戻すと（P1 の backup からの戻しなど）、印より後ろの台帳の巻き戻しは見つけられない。
- 1-2：P1 が自分で書いた直後の記録を P3 が失っても、P1 は気づかない（印は P1 の書きの 1 件後ろ）。
- どちらも、取り込みの時に P3 の側の単調な数との照らしを考える。

### 3.8 前の試験への影響（予想）

- `test_g06e_q12_fixes.py`：
  - `test_a_broken_checkpoint_reads_from_the_start`（7 つの形）は、決定 2 で期待が変わる：`CHECKPOINT_BROKEN` で拒み、初めから読まない。名前も変える（`test_a_broken_checkpoint_is_refused`）。
  - `checkpoint_problem` を見る 3 か所は、属性を消すので外す（`no checkpoint` の試験は、初めから読むことと保存の数で見る）。
  - `test_a_folder_or_other_file_type_is_refused` は、理由（`NOT_A_FILE`）も見るように強める。
- それ以外の G の試験は変わらない【推測】。

## 4. 試験と変異

### 4.1 新しい試験（`tests/unit/test_g06f_q14_fixes.py`）

- 決定 1：
  - U1：1 月の上限 300。押さえ 400 で 1 月が止まる。`settle_unsent_hold` で外す。再開。同じ呼び出しを聞き直すと `HOLD_SETTLED`。その後も `settle_hold` は `HOLD_SETTLED`。1 月の合計は 0 のまま。
  - U2（再開の前の聞き直し）：外した直後、止まったままで聞き直しても `HOLD_SETTLED`（止めより先に見る）。
  - U4：2 回目の止め。1 回目の止めの押さえを外して再開し、別の呼び出しで 2 回目の止め、それも外して再開。どちらの呼び出しの聞き直しも `HOLD_SETTLED`。
  - U5：二つの handle。B が聞いて止められ、A が外し、再開の後に B が聞き直すと `HOLD_SETTLED`。
  - 取り直し：新しい `call_id` の押さえは、今の月の止めと上限で判定される（上限を超えるものは `HOLD_MONTH_STOPPED`、収まるものは記録を返す）。
  - `MONTH_RESUME` の後、外した押さえは `unsent=True` のまま。外していない押さえは `unsent=False`。
  - `kept` を残して閉じた押さえの聞き直しも `HOLD_SETTLED`。
  - 外していない押さえの聞き直しは今までどおり（止まっていれば `HOLD_MONTH_STOPPED`、再開の後は記録）。
- 決定 2：形の壊れた印（JSON でない、MAC の形が違う、欄・版が違う、など）は `CHECKPOINT_BROKEN`。初めから読まない（読みの数が 0）。Q14 の M3 の場面（台帳を印より短く切り、印を壊れた形にする）も拒む。印を消すと初めから読む。
- 決定 3：印の名前に FIFO を置くと、`load` はすぐ（2 秒以内）に `NOT_A_FILE` で返る。返らなければ、試験が書き手を開いて読みを解いてから落ちる。
- 決定 4：
  - 親が 0777（sticky 無し）・0770・0757 なら `PARENT_NOT_PRIVATE`（`load` と `save`）。
  - 親が 1777（sticky）・0755・0700 なら通る。
  - 印の file が hard link（nlink 2）なら `LINKED`。
- 決定 5：3.5 のとおり。
- 決定 6：名前を変えた 2 つの試験が、新しい名前で集められ、通る。

### 4.2 変異（実装の前に決めた）

| 名 | 変える所 | 殺すはずの試験 |
|---|---|---|
| Y01 | `hold_next_month` が `settled` を見ない | U1・U4・U5 |
| Y02 | `settled` を、月の止めの後に見る（止まっている間は `HOLD_MONTH_STOPPED`） | U2 |
| Y03 | `MONTH_RESUME` が外した押さえの `unsent` も戻す | resume の後の `unsent` の試験 |
| Y04 | JSON でない印を `None`（初めから読む）に戻す | 壊れた印の試験 |
| Y05 | MAC の形の違う印を `None` に戻す | 壊れた印の試験（MAC の形） |
| Y06 | 欄・版の違う印を `None` に戻す | 壊れた印の試験（欄・版） |
| Y07 | 開く時の `O_NONBLOCK` を外す | FIFO の試験 |
| Y08 | 親の folder を見ない | 親 0777 の試験 |
| Y09 | 親の sticky を見ない（sticky でも拒む） | 親 1777 が通る試験 |
| Y10 | 親の group の書きを見ない（`0o002` だけ見る） | 親 0770 の試験 |
| Y11 | nlink を見ない | hard link の試験 |
| X01 | 印の file の持ち主を見ない | 持ち主の違う file の試験 |
| X02 | 印の folder の持ち主を見ない | 持ち主の違う folder の試験 |
| X03 | `S_ISREG` を見ない | FIFO・folder の試験（理由 `NOT_A_FILE`） |
| X04 | `S_ISDIR` を見ない | folder の場所の普通の file の試験 |
| X05 | 読む前の `st_size` を見ない | `os.read` を呼ばない試験 |
| X06 | 一時 file を `O_CREAT｜O_TRUNC` で開く（`O_EXCL`・`O_NOFOLLOW` を外す） | 一時 file の symlink の試験 |

- 合わせて、G06e の変異（W01〜W26）と、前の G の `spend` の変異（G06d その 4 の分）を走らせ直す。決定 1・2 で中身が変わる W06（壊れた印で初めから読まずに拒む）は、今の作りがそれなので同値になる。8 章に名を書く。

## 5. 結果

（走りの後に埋める。）

## 6. 実装の時に決めたこと

1. **`hold_next_month` の確かめの場所**：書き（冪等の道を含む）の後に、その時の状態で押さえを見る。冪等の道では、見つけた記録を返す前に guard が走らないため（`_write` は鍵が見つかると、確かめずに返す）。押さえが見つからないこと（`view is None`）は、書きを確かめた直後なので起きないが、起きたら同じく `HOLD_SETTLED` で拒む（閉じた側）。
2. **送りと外しの順**【推測・読んだ】：B が「送ってよい」を受けるのは、B の読んだ状態で月が止まっていない時だけ。外す（`settle_unsent_hold`）には、その時の状態で `unsent` が要り、`unsent` は再開の前にしか立たない。だから、B が送ってよいと読んだ状態より後に、同じ押さえが外されることは無い（外しは再開の前に台帳に入るので、B の読んだ状態に含まれる）。
3. **親の folder の見方**：`os.stat`（symlink をたどる）で見る。名前を入れ替えられるのは、実際に folder を持つ親なので。親が folder かの確かめは、子の folder が在る以上いつも真なので置かなかった（置くと殺せない変異になる）。`os.stat` の失敗（競争の時だけ起きうる）は `DIR_UNAVAILABLE`。そのため、4.2 の表に足しかけた Y12（読めない親を通す）は、競争を作らないと殺せない同値として外した。
4. **親の確かめは `load` と `save` の両方**（`_check_dir` の中）。
5. **試験の作り**：X01・X02・X05・X06 は、adapter の `os` の名を、`fstat`・`lstat`・`read`・`unlink` の一つだけを差し替えた代わりの物にして作った（ほかは本物の `os`）。UID 1000 でも root でも同じに走る。X06 は、`save` が残りの一時 file を消した直後に、その名前へ外の file への symlink を置く（競争の場面）。
6. **FIFO の試験**：`load` を別の thread で呼び、2 秒待つ。返らなければ、試験が書き手を `O_NONBLOCK` で開いて待ちを解き、落ちる（変異 Y07 の時も、試験は止まらない）。
7. **期待を変えた前の試験**（どれも決定によるもの。緩めたものは無い）：
   - `test_g06d_hold_send.py`：`test_after_the_owners_resume_the_same_call_again_may_be_sent` は、Q14 3-1 の場面そのもの（`kept=0` で外し、再開し、同じ呼び出しが送ってよいになる）だった。決定 1 で `HOLD_SETTLED` を期待し、名前を `test_after_the_owners_resume_a_settled_call_is_not_answered_again` にした。外していない押さえの、再開の後の答え（記録を返す）は、G06e の `test_after_the_owners_resume_an_unsent_hold_may_have_been_sent` が今までどおり守る。
   - `test_g06e_q12_fixes.py`：`test_a_broken_checkpoint_reads_from_the_start`（7 つの形）を `test_a_broken_checkpoint_is_refused` にし、`CHECKPOINT_BROKEN`・読み 0 回・印をそのまま残すことを見る。`checkpoint_problem` を見る 3 か所を外した。`test_a_folder_or_other_file_type_is_refused` は理由 `NOT_A_FILE` も見る（強めた）。
8. **前の変異の一覧**：G06e の W06（壊れた印で、初めから読まずに拒む）は、今の作りそのものになったので当てはまらない（逆向きの変異は Y04）。W12（`O_NOFOLLOW` を外す）は、開く flags を 1 行にまとめたので当てはまらなくなった。新しい行に合わせた写し W12a を足して走らせた。
9. **4.2 の表に足した変異**：決定 2 の「`None` に戻す」を、壊れ方ごとに分けた（Y04b：JSON でない、Y06b：版が違う）。Y04 は、台帳の側で `CHECKPOINT_BROKEN` を受けて初めから読む形（G06e の作りに戻すもの）にした。

## 7. わかったこと・残ること（限界）

1. **古い印を戻した時の巻き戻し（Q14 2-4）**【限界】：P1 の uid か root で、印の file を古いもの（例：P1 の backup）に戻し、同時に P3 の台帳を印より後ろで巻き戻すと、P1 は気づかない。印は「P1 が確かめた所」までしか覚えておらず、P1 の外に単調に増える数が無いため。
2. **P1 が書いた直後の記録を P3 が失う順（Q14 1-2）**【限界】：P1 が書いて確かめた記録を、印を保存する前に P3 が失うと、P1 は気づかない（印は P1 の書きの 1 件後ろ）。
3. 1・2 は、取り込みの時に、P3 の側の単調な数（例：台帳の長さを P3 が別に覚え、P1 の印と照らす）を考える（9 章）。今は運用の文書に「印の file を backup から戻さない（消して初めから読ませる）」と書く案を出す【提案】。
4. **親より上の folder と、親の持ち主**：決定 4 は親の権限だけを見る。親の持ち主が別の uid（root でも P1 でもない）なら、その uid は名前を入れ替えられる。親より上の folder も見ない。配備の文書に「親から根までは root か P1 の持ち物で、ほかの者が書けない（または sticky）」と書く【提案】。8 章に出す。
5. **sticky の親**：sticky（例：1777）の親は通す。P1 の folder が在る間、ほかの uid はそれを動かせない。P1 の folder が無い時は `DIR_UNAVAILABLE` で止まる（P1 の配備が作る）。

## 8. 判断を仰ぐ点

1. **`kept` を残して閉じた押さえも `HOLD_SETTLED` で拒む**：決定の文は「外した押さえ」。閉じた押さえ（送って終わった呼び出し）を送りの門がもう一度聞いた時に、記録を返すと、数えない額で送れる道になるので、同じく拒んだ。
2. **`HOLD_SETTLED` の例外の型**：`SpendRefusedError`（`settle_hold` の `HOLD_SETTLED` と同じ型。何も書かない）。Q14 の案の `SpendHoldNotSendableError` にはしなかった（その型は「押さえは書かれ、止めで送れない」の意味で、再開を待てば送れる時に使うため）。送りの門は、どの例外でも送らない。
3. **壊れた印の理由の名**：`CHECKPOINT_BROKEN`（`CHECKPOINT_SIGNATURE` と分けた）。扱いは同じ（初めから読まない）。オーナーが印の file を消すと、P1 は初めから読む。オーナーの手順（確かめ、消す）を運用の文書に書くか。
4. **親の持ち主を見るか**（7 章の 4）：今は見ない。見るなら「root か P1 の uid」。
5. **`checkpoint_problem` を消した**：壊れた印を読み直さなくなったので、値を持たなくなった。監査の記録とオーナーへの知らせは、`CHECKPOINT_*` の止め（例外）で出す。

## 9. 取り込みの時にすること

1. 7 章の 1・2：P3 の側の単調な数と P1 の印の照らしを考える。
2. P1 の配備の文書：印の folder（0700、P1 の持ち物）と、親から根まで（root か P1、ほかの者が書けない、または sticky）。印の file を backup から戻さない。
3. 送りの門：`HOLD_SETTLED` を受けたら、新しい `call_id` で押さえを取り直す（その時は今の月の止めと上限で判定される）。
4. `CHECKPOINT_BROKEN`・`CHECKPOINT_SIGNATURE` で止まった時の、オーナーへの知らせと手順。
