# G16：P136 の直しと、台帳の取っ手に起動の種類を渡す形（pre-3a）

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`b6c0e95` から。元は P136 の報告（`claude/p136-evidence` `ffc4cfb`、`reviews/p136/P136_REPORT.md`）と G15 の判断点 1。

## 1. 要約

- **低 1**：封じた割り当ては、封の時の額（確定＋不明）を下回って数えない。封じた割り当ての `RELEASE` は拒む。月の使用は、記録の数えと floor のどちらも下回らない。
- **低 2**：最初の起動は、台帳に記録が 1 つも無い時だけ通り、台帳に `FIRST_START` を書く（1 回だけ）。復元は証人の先頭 1 つにつき 1 回だけ当てはまる。押さえの id が同じで中身が違う要求は拒みで終わる。
- **G15 の判断点 1**：台帳の取っ手は、起動の種類（`LedgerStart`）を必ず受け取る。既定値は無い。「告げられない取っ手」は無くなった。
- **復元の決定**は関門だけが作れる（関門の封）。手で作った決定、値を変えた写しは `RestoreApplication` が拒む。
- 細かい直し 5 つ、P136 の生き残り 3 個を殺す試験、chain を通して 2 回復元する試験。
- **古い試験の組み立て**は 44 か所（17 file）を機械的に直した。指示の「約 110 本」は G15 の測り方の数で、正しい形で測り直すと期待が変わり得たのは 24 本だった（5.4）。その 24 本のうち G15 より前の 21 本は helper だけで期待はそのまま。期待を変えたのは 9 章の 11 本（それに `test_g02` の import の表 1 行）。

## 2. 変えたもの

src は pre-3a で足した module だけ（7 file）。Phase 2 までの src と型、守る部品は変えていない。

| file | 変えた所 |
|---|---|
| `agent_core/spend/types.py` | 記録 `FIRST_START`（`FirstStartRecord`）。`RESTORE_APPLIED` に `start_id` |
| `agent_core/spend/state.py` | 封の時の額（`seal_floor`）、floor の印、`FIRST_START` の決まり、`HOLD_NEXT_MONTH` の額 0 |
| `agent_core/spend/ledger.py` | `LedgerStart`、`start` の必須、`record_first_start`、復元は 1 回、先頭の確かめを最初に 1 か所で |
| `agent_core/runtime/restore_gate.py` | 決定の封、`DECISION_NOT_FROM_GATE`、やり直しの時に台帳へ 2 度聞かない |
| `agent_core/runtime/send_entrance.py` | 開く時に `FIRST_START` を書く、`HOLD_ID_CONFLICT`、`CALL_NOT_SENT` |
| `agent_core_egress/entry.py` | 印の surrogate、読むと例外を出す Receipt、例外を出す検証器を、拒みで終える |
| `agent_core_egress/ledger_admin.py` | 管理の口が `FIRST_START` を受ける（止まっている間は受けない） |

試験の側：`tests/unit/test_g16_p136_fixes.py`（新、42 本）、`tests/pre3a_support/spend_fakes.py`（helper `applied_restart`）、`tests/pre3a_support/chain.py`（起動の種類を渡す）、古い試験 17 file。

## 3. 低 1：封じた割り当て

P136 の場面（台帳の取っ手を持つ者が直に書く）：戻した台帳は「割り当て 100、確定 10」。本当はその後 70 まで使っていた。復元で封じると (確定 10、不明 90) で月は 100。そこへ `CHARGE(10, 0)`、続けて `RELEASE(90)` を書くと、月は 10 に下がった。floor 130 の時は、floor を「差」（30）で持っていたので 40 に下がった。上限 100 で floor = 使用の時は、新しい割り当て 90 が入った。

直した決まり（台帳の状態）：

1. `ALLOCATION_SEAL` の時、その割り当ての「確定＋不明」を `seal_floor` として持つ。
2. 封じた割り当てへの `CHARGE` は受ける（起きた事の記録なので拒まない）。ただし数えは `seal_floor` を下回らない：`不明 = max(書かれた不明, seal_floor − 確定)`。実際の額が `seal_floor` より多ければ、数えは実際の額に上がる。
3. 封じた割り当ての `RELEASE` は、額が 0 でも拒む（`ALLOCATION_SEALED`）。
4. 月ごとに、書かれた floor の最大を印として持つ。`month_usage` は「記録の数え（差を足した物）」と「floor の印」の大きい方。floor は後から下がらない（低い floor を書いても印は下がらない）。
5. `seal_floor` は checkpoint に入る。封じた割り当てなら `amount_max ≤ seal_floor ≤ 確定＋不明`、封じていなければ 0。合わない checkpoint は `CHECKPOINT_INVALID`。floor の印は checkpoint の中の記録から作り直す（新しい欄は無い）。

同じ場面の今：`CHARGE(10, 0)` の後も (10, 90)、`RELEASE(90)` は `ALLOCATION_SEALED`、月は 100（floor 130 なら 130、上限 100 なら新しい割り当ては 1 も入らない）。

**G13 の文書 9 章の文**「数えは実際の額に直る」は、下がる向きにも成り立つ形だった。「封の時の額を下回らない。実際の額がそれより多い時だけ上がる」に直した（G13 の文書の 2 か所）。

意味として変わる所：封じた割り当ての本当の額が後から分かり、それが封の時の額より少なくても、月の数えは下がらない（余りは戻らない）。G13 の「封は外れない。残りは戻らない」を、数えにも通した形。

## 4. 低 2：起動の印は 1 回

### 4.1 最初の起動

P136 の場面：証人がまだ空の間は `first_start` が何度でも印を出す。同じ台帳に 2 つ目の入口が開き、2 つ目の最初の call は、1 つ目の押さえ `call-w0-1`（同じ中身）を自分の物として受け取った。

直し：

- 記録 `FIRST_START`（`start_id` を持つ。key は `first_start`）。台帳は、**記録が 1 つも無い時だけ**受ける（`LEDGER_NOT_EMPTY`）。額は動かない。
- 入口は `FirstStart` の印で開く時に、これを台帳に書く（`SpendLedger.record_first_start`）。同じ起動の 2 回目、別の起動の記録がある時は `FIRST_START_RECORDED`。再起動の取っ手は `NOT_FIRST_START`。
- 同じ場面の今：2 つ目の印では開かない（`FIRST_START_RECORDED`。台帳に他の記録もあれば `LEDGER_NOT_EMPTY`）。
- 書いている途中で store が落ちた時：例外はそのまま上がり、入口は開かず、印は使用済みになる。同じ起動（同じ `LedgerStart`）は、新しい印でやり直せる。記録が書けていた時は、自分の記録を見つけて開く（書けたか分からない時のため）。
- chain の台帳は、どれも先頭に `FIRST_START` が 1 つ増える（9 章）。

### 4.2 復元は 1 回

P136 の場面：同じ決定から `RestoreApplication` を 2 つ作ると、2 つ目も当てはまり、同じ先頭の下（同じ call の id）で入口が開いた。

直し：`apply_restore` は最初に、その先頭の `RESTORE_APPLIED` が台帳にあるかを見る。あれば `RESTORE_ALREADY_APPLIED` で、何も書かない。2 つ目の `RestoreApplication` は当てはまらないので、入口も開かず、持ち主の再開もできない。

- `RESTORE_APPLIED` に、当てはめた起動の `start_id` を入れた。最後の記録が書けたか分からないまま落ちた起動は、やり直すと自分の記録を見つけて終わる。別の起動は拒まれる。
- 同じ seq で hash が違う時は、前のとおり `SpendConflictError`。
- `RestoreApplication.apply` は、台帳の後の手順（PEP への知らせ）で落ちてやり直す時、同じ台帳には 2 度聞かない（聞くと拒まれて終われない）。
- 先頭が同じ復元が正しく 2 回起きることは無い：つなぎは、当てはめる前に新しい世代の下限を証人に書くので、当てはめた復元の後は証人の先頭が必ず進んでいる。

### 4.3 押さえの id

同じ id で中身（割り当て、月、額）が違う `CALL_HOLD` は、台帳が `SpendConflictError` で拒む（前から。試験で止めた）。入口は、これを例外ではなく拒み（`HOLD`、`HOLD_ID_CONFLICT`）で終え、相手の記録を自分の押さえとして戻さない。同じ中身の時は G13 のとおり同じ記録（12 章）。

## 5. 起動の種類（G15 の判断点 1）

### 5.1 形

`SpendLedger(..., start=LedgerStart.first())` または `start=LedgerStart.restart()`。`start` は必須で既定値は無い（渡さなければ `TypeError`）。`LedgerStart` は 2 つの作り方でしか作れない。1 回の P1 の起動で開く取っ手は、同じ `LedgerStart` を受け取り、分かった事（最初に見た台帳、当てはめた復元）を分け合う。

### 5.2 再起動

`RESTORE_APPLIED` まで、`ALLOCATE`・`CALL_HOLD`・`HOLD_NEXT_MONTH` を拒む（`RESTORE_NOT_APPLIED`。G15 と同じ）。**ふつうの再起動（何も失っていない）も同じ**で、毎回、復元の関門と `apply_restore` を通る。その時、走っていた Run の割り当ては封じられ、前の封筒は閉じる（G13 の決まりのまま）。Run は新しい割り当てで続ける。

### 5.3 最初の起動

最初の起動は、記録の無い台帳のための物。その起動の取っ手が**最初に台帳を読めた時**に記録があったら、それは最初の起動ではなかったので、その起動の取っ手は 3 つの記録をずっと拒む（`NOT_FIRST_START`）。この決まりのための読みは足していない（書く時にどうせ読む、その読みを使う）。空の台帳を見た起動は、後から他の書き手が記録を足しても、そのまま使える。

### 5.4 「約 110 本」について（数の訂正）

G15 の文書の 108 本は、「取っ手を作る時に台帳を 1 回読む」形で測った数で、落ちた試験のほとんどは、その 1 回多い読みで読みの数の期待がずれた物だった。読みを足さない形（5.3）で測り直すと、落ちるのは **24 本**（G15 より前の 21 本と G15 の 3 本。記録 `measure/first_look_uid0.txt`）。どれも「記録のある store に、後から取っ手を開いて使う」試験。

### 5.5 古い試験の直し方

- 取っ手を作る 44 か所（17 file）に `start=` を足した。新しい store には `LedgerStart.first()`。
- 記録のある store に取っ手を開く所（8 file、14 か所）は、試験の helper `applied_restart()`（`tests/pre3a_support/spend_fakes.py`）。これは「復元が当てはめ済みの再起動」で、**`LedgerStart.restart()` の内側の旗を試験の側で下ろす**。src に近道は無い（src で旗を下ろすのは `apply_restore` だけ）。本物の `apply_restore` を通すと、封と記録と読みが増えて、古い試験の期待（読み・書きの数など）が変わるので、使わなかった（判断点 1）。
- これで、G15 より前の試験（g02〜g12）は、期待を 1 つも変えずに通る（`test_g02` の import の表 1 行を除く。9 章）。

## 6. 復元の決定は関門だけが作る

P136：手で作った「開く」の決定が、当てはめ・入口・再開を通った。

直し：`decide_restore` が、決定の全部の欄の上に封（この process だけの鍵の HMAC）を付ける。封の欄は作る時に渡せない（`dataclasses.replace` で写すと封は落ちる）。`RestoreApplication` は、作る時と `apply` の時に封を確かめ、合わなければ `DECISION_NOT_FROM_GATE`。止まった決定も同じ。

限り：同じ process の中で、module の内側の名前（鍵、`_sealed`）に手を伸ばす code は防げない（Python の中の決まり）。古い試験 2 か所は、決まった形の決定で `RestoreApplication` の手順を試すために、試験が関門の代わりに `_sealed` を使う（9 章）。

## 7. 細かい直し

1. `HOLD_NEXT_MONTH` の額 0 を拒む（`HOLD_AMOUNT_ZERO`。`CALL_HOLD` と同じ）。
2. 入口の後始末は `BaseException` でも行う。code は前からそうだったが、試験が無く、変異（X-01）が生き残っていた。`KeyboardInterrupt` が送る前に来れば押さえは戻る。`pep.send` の中から来れば戻さない（出たか分からない）。
3. 印に対のない surrogate：検証器は `False` を返す（前は `UnicodeEncodeError`）。ASCII でない印は印ではない。
4. 読むと例外を出す Receipt（Mapping）：`BAD_RECEIPT`。例外を出す検証器、`True` 以外を返す検証器：`RECEIPT_NOT_AUTHENTIC`。
5. 送信を始めただけの call への `answer`：`EntranceRefusedError("CALL_NOT_SENT")`（前は Gateway の `EgressRefusedError` がそのまま出た）。押さえは残り、書き終えた後なら答えられる。

## 8. 意図どおりの 2 つ（P136 の事実）

- **承認の上限を超える答えは記録でき、月が止まる。** 承認の最大額 10 の call に、実際の請求 500 が来た時、台帳は 500 をそのまま記録する。これは意図どおり。請求は起きた事で、記録を拒むと数えが実際より少なくなる。記録した結果、月の上限を越えれば月が止まる（試験 `test_an_answer_above_the_approved_cost_is_recorded_and_the_month_stops`）。
- **関門で拒まれた時も承認は使用済み。** ExactApproval は 1 回の試みのための物。使用は permit の所で数え、その後の送信が関門で拒まれても戻さない。これも意図どおり（同じ承認で何度も試せないようにするため。押さえは戻る）。もう一度送るには、持ち主がもう一度承認する（試験 `test_an_approval_is_used_also_when_the_gate_refused_the_send`）。

## 9. 既存の試験で変えた期待

組み立て（`start=` を足す、helper）だけの変更は 5.5。ここは**期待が変わった物**。

| 試験 | 前 | 今 | 理由 |
|---|---|---|---|
| `test_g02`：spend の import の表 | `secrets` が無い | `secrets` を足した | 起動の id は乱数。標準の library（試験の名前のとおり「stdlib」の内） |
| `test_g11_chain`：台帳の記録の並び 5 か所（s1 ×2、s2 ×6、s4、s7 ×2 の 11 本） | `["ENVELOPE_OPEN", ...]` | `["FIRST_START", "ENVELOPE_OPEN", ...]` | 4.1：最初の起動を台帳に記録する |
| `test_g13`：`test_a_sealed_allocation_counts_in_full_and_takes_no_hold_ever_again` | 封の後の `CHARGE(70)` で (70, 0)、月 70 | (70, 30)、月 100 | 3 章 |
| `test_g13`：`test_a_sealed_allocation_is_released_only_for_what_is_known_unused` → 名前を `test_a_sealed_allocation_is_not_released` に | 余り 30 を `RELEASE` でき、月 70 | `ALLOCATION_SEALED`、月 100 | 3 章 |
| `test_g13`：`test_apply_restore_seals_floors_and_closes_once` | 2 回目の当てはめは通る（何も書かない） | `RESTORE_ALREADY_APPLIED`（何も書かない） | 4.2 |
| `test_g14`：`test_an_entrance_opens_only_on_a_start_mark` | 2 つ目の印で同じ台帳に入口が開く前提 | その台帳では `FIRST_START_RECORDED`。印の決まりは、まだ取られていない台帳で見る | 4.1（前の組み立てが穴そのもの） |
| `test_g14`：`test_hold_ids_do_not_come_again_over_a_restore` | 2 つ目の当てはめは通り、入口が `CALL_IDS_TAKEN` | 当てはめが `RESTORE_ALREADY_APPLIED`、入口は `RESTORE_NOT_APPLIED`。`CALL_IDS_TAKEN` は 1 つ目の印で見る | 4.2 |
| `test_g14`：`test_the_application_knows_the_ledger_it_was_applied_to` | 値を変えた写しの決定が通る | 写しは `DECISION_NOT_FROM_GATE`。止まった決定は試験が封をして作る | 6 章 |
| `test_g15`：`test_a_handle_that_was_not_built_after_a_restart_is_as_before` → `test_a_handle_told_a_first_start_spends_on_an_empty_ledger_only` | 告げられない取っ手は前のとおり使える | 「最初」と告げた取っ手は、記録のある台帳で `NOT_FIRST_START`。`start` は必須 | 5 章（判断点 1 そのもの） |
| `test_g15`：`test_the_application_is_recorded_once_per_witness_head` | 2 回目の当てはめは通り、新しい取っ手も開く | `RESTORE_ALREADY_APPLIED`、新しい取っ手は閉じたまま | 4.2 |
| `test_g15`：`test_limit_a_handle_that_was_not_told_of_the_restart_still_gives_a_hold` → `test_a_handle_told_a_first_start_on_a_restored_store_gives_no_hold` | 告げられない取っ手は押さえを出す（G15 の限界） | `NOT_FIRST_START` | 5 章（限界を閉じた） |

期待は同じで組み立てだけ変えた chain 側：`test_g13` の `_decision()`（試験が封をする）、`test_g15` の `test_the_record_is_taken_only_when_no_allocation_is_left_open`（`start_id` と helper）。

指示の「3 で古い試験の期待が広く変わる時は止める」について：3（起動の種類）で期待が変わったのは `test_g15` の 2 本（G15 が「限界」として止めていた物）だけ。`test_g11` の 11 本は 2（記録を書く）の結果で、同じ 1 行の変更。広くは変わっていないと読んで進めた（判断点 2）。

## 10. 2 回の復元

- **何も確定を失っていない復元の後**：戻った P1 が走り、また失われ、自分の backup から戻る。2 つ目の決定は新しい先頭で開き、`RESTORE_APPLIED` が 2 つ（別の `start_id`）、call の id は新しい先頭の下。数えは下がらない（`test_two_restores_through_the_chain_one_after_the_other`）。ふつうの再起動も同じ道（`test_an_ordinary_restart_goes_through_the_gate_and_the_record`）。
- **確定の `CHARGE` を失った復元の後**（P136 の注 1。**直していない**。動きを試験で止めた）：戻った P1 の台帳は、証人が最後に見た台帳と別の物になる。その backup からの次の復元は `LEDGER_FORKED` で止まり、戻った P1 がもう一度 `CHARGE` した後は `WITNESS_INVALID` で止まる。止まった時は何も当てはまらず、取っ手は閉じたまま（安全の側）。ここから出る道は部品に無い（判断点 3）。

## 11. 判断を仰ぐ点（読みと選び）

1. **古い試験の helper が内側の旗を下ろす**（5.5）。本物の復元を通す形にすると、古い試験 21 本の期待（記録・読みの数）が変わる。
2. **`test_g11` の 11 本の期待（先頭に `FIRST_START`）を変えて進めた**（9 章の終わり）。
3. **確定を失った復元の後の、次の復元**（10 章）。今は必ず止まる。「失った復元の後は、証人の側に新しい出発点を書く」ような決まりが要るかどうか。
4. **封じた割り当ての `RELEASE` は 0 でも拒む**（指示は「拒む、または 0 だけ」。厳しい側にした。封じた割り当ては `release_done` にならず、ずっと封のまま数える）。
5. **封じた割り当ての `CHARGE` は拒まず、数えだけ持ち上げる**（3 章の 2）。記録の中の数（書かれた不明）と、状態の数えが違う事がある。
6. **`FIRST_START` は止まっている間は受けない**（管理の口）。復元の記録ではないため。
7. **最初の起動の記録を書くのは入口**。入口を通さず、空の台帳で「最初」と告げた取っ手は、`FIRST_START` 無しで使える（古い試験の形。台帳が空である事は取っ手が自分で見る）。
8. **`RESTORE_APPLIED` に `start_id` を足した**（記録の形が変わる。4.2）。checkpoint の `VERSION` は上げていない（`sealed` を足した G13 と同じ扱い。古い形の mark は `CHECKPOINT_INVALID`）。
9. **入口の最初の確かめは、自分の `FIRST_START` だけがある台帳を通す**（4.1 のやり直しのため）。

## 12. 残る務め・限界

- 全部 Fake の上の試験。実の通信、実の鍵、実の process の境は試していない。独立の点検はまだ。
- **同じ中身の押さえ**：台帳の取っ手を持つ者が、入口の次の id を同じ中身で先に書くと、入口はそれを自分の押さえとして受け取る（G13 の「同じ要求は同じ記録」）。額は 1 つ分で、数えは合う。入口が 1 つしか開かない事（4 章）で、P136 の場面は起きない。
- **最初の起動の途中で process ごと落ちた時**：`FIRST_START` だけが書かれた台帳が残ると、次の起動（別の `LedgerStart`）は「最初」でも「復元」でも進めない（前から、最初の証人の記録の前に落ちた時は同じ）。何も使っていない台帳なので、運用で空の台帳からやり直す。
- 決定の封は process の中だけの物（6 章）。P136 の「鍵を持つ者は印を作れる」「対の list が Receipt として通る」は変えていない（HMAC は試験用。G15 の 5 章）。
- 台帳は、`start` に嘘（本当は再起動なのに空の台帳で「最初」）を言われても、台帳だけでは分からない（空の台帳は空）。証人が空でない時は `first_start` が印を出さないので、入口は開かない。
- 受け取っていない元の文書：Phase 0 の最初の報告の全文は受け取っていない（AGENTS.md 8）。この単位は P136 の報告と code を元にした。

## 13. 試験

`tests/unit/test_g16_p136_fixes.py`（42 本）：

- 低 1：P136 の 3 つの場面（そのまま、floor 130、上限 100）、floor の印、後の封、checkpoint。
- 低 2：`FIRST_START` の決まり、書けたか分からない時、2 つの起動の競り合い、管理の口、P136 の 2 つ目の印、やり直し、同じ決定の 2 回目、やり直しで台帳へ 1 度だけ、押さえの id。
- 起動の種類：必須と作り方、最初の起動の決まり（読みの数も）、同じ起動の取っ手、途中で落ちた当てはめ、ふつうの再起動。
- 決定の封：手で作った決定、13 の欄それぞれを変えた写し、後から変えた決定、止まった決定。
- 細かい直し 5 つ。生き残り 3 個（X-01、X-03、X-08）。2 回の復元（3 本）。意図どおりの 2 つ。

## 14. 結果

どれも UID 1000 と UID 0 の両方。証拠は `claude/g16-evidence`（`reviews/g16/`）。

- **赤**（変えない b6c0e95 の写しで）：最後の試験 file は集めの時に落ちる（`LedgerStart` が無い）。b6c0e95 の API で書いた小さな試験 11 本（証拠だけ）は、10 本が落ち、1 本が通る（通るのは W11 の対照：b6c0e95 も先頭を先に確かめている）。落ちた値：`10 == 100`、`40 == 130`、割り当て 90 が入る、2 つ目の入口が開く、2 回目の当てはめが黙って通る、起動の種類なしで作れる、手で作った決定が通る、`HOLD_NEXT_MONTH` 0 が書ける、`UnicodeEncodeError`、`EgressRefusedError`。
- **緑**：`tests/unit -k "g0 or g1"` 2134 passed（G15 の 2092 と新しい 42）。
- **変異**（変えた所だけ、70 個。試験は g16・g15・g14・g13・g11）：1 回目は 69 個を殺し、1 個（checkpoint から floor の印を読む所）が生き残った。試験を 1 本強めて（src は変えず）、70 個をもう一度走らせ、70/70 を殺した。
- **全体の回帰**（43f7e4a、走る UID の持つ git clone の中、SIGINT・SIGHUP を既定に戻す wrapper 経由、1 回）：8388 passed、141 deselected、失敗 0、rc 0。SigIgn `0000000001001000`。`/tmp` は 1777 のまま。
- **静的**：ruff、ruff format（467 file）、mypy（474 file）、lint-imports（14 kept、0 broken）、secret_scan（index・commit・worktree）、どれも rc 0。守る定義 11 か所は b6c0e95 と同じ。変えた src は pre-3a で足した 7 module だけ。
- 作業の途中で worker が 1 度入れ替わった（作業の木と `/tmp/g16` は残った）。入れ替わりの後の緑の走りの SigIgn は `0000000001381000`（SIGTSTP・SIGTTIN・SIGTTOU も無視）。SIGINT・SIGHUP はどちらでも無視されていない。
