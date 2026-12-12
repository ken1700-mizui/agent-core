# G13：P135 の直し（pre-3a）

状態：**DRAFT**（⑤ dev が書いた。独立の点検はまだ）

## 1. 要約

点検 P135（`claude/p135-evidence` `613c5e7`）の指摘を、`dev/pre-3a` の `384f756` から直した。変えた src は pre-3a で足した module だけ。Phase 2 までの src・型、A の `ExactApproval`・`check_approval`、守るクラスは変えていない。A の trusted ledger には頼っていない。

- **#1（中）復元の後の「残り」**：復元の当てはめを部品にした。復元した台帳で解放されていない割り当ては、台帳に**封の記録**（`ALLOCATION_SEAL`）を書き、全額を使用済み（不明）として数え、その後の押さえを受けない。`CALL_HOLD` は封筒の状態も見る。ExactApproval は owner の世代に結び付き、復元の後は使用済みかどうかに関わらず通らない。Run の call は生きた binding を要る。
- **#2（低）関門の型**：関門は、要求と Credential を自分の object に写し直し、値が厳密な型でなければ拒む。hash と送る bytes は同じ 1 つの写しから作る。
- **#3**：`CHARGE`（または解放・封）の済んだ押さえの id の再使用は `HOLD_SETTLED`。
- **細かい直し**：額 0 の押さえ、2 つの組に分けた秘密、head の無い `REQUEST_RECORD`（どの形でも）。
- **試験**：P135 の 3 つの場面、生き残りの変異（X01・X03・X10・X11）、古い形の印。
- **文書**：G10 の「印は足す前に上げる」に、つなぎの部品を合わせた（文書は変えない）。G12 の文書に復元の後の決まりを足した。

## 2. 変えたもの

| file | 内容 |
|---|---|
| `src/agent_core/spend/types.py` | 記録 `AllocationSeal`（`ALLOCATION_SEAL`）と、その鍵 `allocation_seal:<alloc_id>:<witness_seq>` |
| `src/agent_core/spend/state.py` | 封の決まりと数え方、`CALL_HOLD` の 3 つの拒み、押さえの id の「済み」、印の body の `call_holds` と `sealed` |
| `src/agent_core/spend/ledger.py` | `seal_allocation`、`apply_restore`（`RestoreApplied`）、`hold_call` の `HOLD_SETTLED` |
| `src/agent_core/spend/binding.py` | `BindingBook.check_call` |
| `src/agent_core/runtime/restore_gate.py` | `RestoreApplication`、`AppliedRestore`、`RestoreRefusedError`、`epoch_bound_action` |
| `src/agent_core_egress/gate.py` | 要求と Credential の写し直しと型の検査 |
| `src/agent_core_egress/ledger_admin.py` | `ALLOCATION_SEAL` を記録の種類と「停止中に通す記録」に足した |
| `src/agent_core/safety/sag_checks.py` | head の必須をどの形にも、`request_head` のつないだ行 |
| `tests/pre3a_support/chain.py` | つなぎの部品：新しい部品を呼ぶ形に書き換え、印を足す前に上げる |
| `tests/unit/test_g13_p135_fixes.py` | 新しい試験 62 本 |
| 既存の試験 5 file | 期待が変わった所（6 章） |

## 3. 直したこと

### 3.1 復元の後の「残り」（#1）

P135 の場面：封筒 100・月の上限 100、割り当て 100。10 を使って backup、さらに 60 を使った所で P1 を失う（本当の使用は 70）。復元した台帳は「10 だけ使った」と思っている。前は、古い Run の 90 の call が送られ、使用済みの承認がもう 1 度通り、台帳だけでも 90 の押さえが書けた（合計 160）。

**a. 復元の当てはめを部品にした。**

- `SpendLedger.apply_restore(witness_seq, witness_hash, usage_floor, void_envelopes)`：
  1. 解放の記録が無い割り当てを、すべて封じる（`ALLOCATION_SEAL`）。
  2. 台帳の数えが floor より少ない月に `USAGE_FLOOR` を書く。
  3. 無効な封筒のうち開いている物を閉じる。
  途中で落ちても、もう 1 度呼べば足りない物だけを書く。停止（月の止め・P1 の STOPPED）では拒まれない。
- `ALLOCATION_SEAL` の働き：`pending_unknown` を `amount_max − actual_confirmed` まで上げる（下げない）。全額が `month_total` に入り、それで月の上限を越えれば月の止めを書く。封じた割り当ては、その後 `CALL_HOLD` も `HOLD_NEXT_MONTH` も受けない（`ABOVE_ALLOCATION`・`HOLDS_ABOVE_ALLOCATION`）。**封は外れない。** 後から本当の額が分かって `CHARGE` で数えを直しても、残りは戻らない。`CHARGE`（起きた事の記録）は前のとおり受ける。（G16 で変えた所：封じた割り当ての数えは封の時の額を下回らず、`RELEASE` は拒む。この文は前は「最後の `RELEASE` は前のとおり」だった。`docs/reviews/G16_P136_FIXES.md` の 3 章。）
- `RestoreApplication`（`runtime/restore_gate.py`）：決定 1 つを受け取り、`apply` で、承認を無効にし（R7。止まった時も）、開いていれば台帳に `apply_restore` を、生き残った PEP に新しい失効の世代を渡す。`check` は、止まった復元と STOPPED の間は例外を出す。`owner_resume` は、止まった復元と、当てはめの済んでいない復元を拒む（R5）。前はどれも、つなぎの部品の field と手順だった。

**b. `CALL_HOLD` は封筒も見る。** 割り当ての封筒が閉じていれば `ENVELOPE_NOT_OPEN`。

**c. 復元より前に出した物は、復元の後は使えない。**

- **ExactApproval**：署名する `action_hash` を `epoch_bound_action(action, owner_epoch)` にした。復元は `owner_epoch` を上げる（R11）ので、復元の前の承認は、復元の後のどの要求とも action が合わず、A の `check_approval` が `WRONG_ACTION` で拒む。使用の回数を失った P1 でも拒める（使用済みかどうかを問わない＝分からない物は使用済みとして扱う）。A の code は変えていない。
- **Receipt・Permit**：復元は失効の世代を上げる。新しい PEP は新しい世代で始まる（前から）。**P1 より長生きした PEP** には、`apply` が新しい世代を渡すようにした（`SendGate.revoke`）。その PEP の持つ古い Receipt は `REVOKED` になり、書きかけの送信は閉じられる。
- **古い Run**：`BindingBook.check_call(run_id, current_epoch)` を足した。binding が無い（`NOT_BOUND`）、無効（`BINDING_VOID`）、済み（`BINDING_CONSUMED`）、世代が違う（`EPOCH_STALE`・`EPOCH_BELOW_FLOOR`）なら call を出さない。復元は承認を無効にするので、その Run の binding は生きていない。続けるには、新しい承認・新しい計画・新しい割り当てが要る（古い割り当ては封じられている）。

**d. 3 つの場面の試験**（`test_p135_…`）：90 の call は `BINDING` で止まり、何も送られない。台帳に直接頼んでも `ABOVE_ALLOCATION`。使用済みの承認は送られず、`check_approval` を単独で呼んでも `WRONG_ACTION`。台帳だけの形（上限 100 と 300）でも、`apply_restore` の後の押さえは拒まれ、古い id は `HOLD_SETTLED`。月の合計は 100 で、本当の使用 70 を下回らない（前は「合計 100」と見せながら 160 まで使えた）。上限に余りがある場面では、新しい承認・封筒・割り当ての Run だけが送れる。

### 3.2 関門の型（#2）

`SendGate.begin` は、claim の前に、封印された要求と Credential を**関門自身の object に写す**。値は 1 つずつ取り出し、厳密な型（`str`・`bytes`・`int`、`str` の組の tuple）でなければ `BAD_REQUEST`（Receipt は使われない）。派生型（`__radd__` を持つ `bytes`、`__format__` を持つ `str` など）は、hash の計算と bytes の組み立てに別の答えを返せるので拒む。写しは検証つきで作る（範囲の外の port なども `BAD_REQUEST`）。hash はその写しから計算し、送る bytes も同じ写しから組み立てる。呼び手の object は、写した後は読まない（hash の後に呼び手の object を書き換えても、送る bytes は変わらない：試験あり）。

### 3.3 済んだ押さえの id（#3）

台帳の状態が、`CALL_HOLD` の id ごとに「済み」を持つ。その割り当てに、後から `CHARGE`・`RELEASE`・`ALLOCATION_SEAL` が書かれたら済み。`hold_call` は、同じ id の記録が見つかった時、済みなら `HOLD_SETTLED` で拒む（記録を返さない）。まだ何も書かれていなければ、前のとおり同じ記録を返す（書き込みの結果が分からなかった時のやり直しのため）。見つかる道は 3 つ（読んだ状態にある・store が `DUPLICATE` と答える・最後に読み戻す）で、どれでも確かめる。

### 3.4 細かい直し

- **額 0 の押さえ**：`HOLD_AMOUNT_ZERO`（型は 0 を許すので、決まりで拒む）。
- **2 つの組に分けた秘密**：`request_head` は、query の組が 2 つ以上あれば「名前をつないだ行」と「値をつないだ行」を、header が 2 つ以上あれば「値をつないだ行」を足す（間に何も入れない）。SAG はほかの行と同じに読むので、2 つの値に切った秘密や canary が見つかる。組が 1 つまでなら head は前と同じ。
- **head の無い `REQUEST_RECORD`**：`RECORD` の形でも `REQUEST_HEAD_REQUIRED`（前は `BODY` の形だけ）。`live_smoke` でも同じ。

### 3.5 印を上げる順（指摘 #6）

G10 の文書（7 章の 3、9 章の 1）は「印は証人に足す前に上げる」。つなぎの部品（`Chain._witness`）は足した後に上げていた。**code を文書に合わせた**（安全な方）。足す前に上げ、その間に P1 を失うと、印が証人より先に進んでいるので復元は `WITNESS_ROLLED_BACK` で止まる（試験あり）。G10 の文書は変えていない。

## 4. 試験（指示の 5）

- **弱める向きの生き残り 4 個**：X01（封印の中の要求の型）、X03（Credential の派生型）、X10（`USAGE_FLOOR` の記録が無い月の floors）、X11（floors の同じ月 2 つ）。それぞれを殺す試験を足した。この 4 つの検査は前からあったので、試験は直す前の木でも通る（赤にならない 4 本。8.2）。
- **古い形の印**：`floors`・`call_holds`・`sealed` のどれかが無い印は `CHECKPOINT_FORM`。P1 の署名が正しくても、台帳は `CHECKPOINT_INVALID` で読まない（始まらない）。
- X22（決定の証人の hash が最初の記録）も、封の記録の hash を証人の先頭と比べる試験で殺した。

## 5. 判断を仰ぐ点（読みと選び）

1. **新しい記録 `ALLOCATION_SEAL` にしたこと。** 指示は「`USAGE_FLOOR` か、それと同じ強さの記録で」。`USAGE_FLOOR` は月の数えを上げるが、割り当ての残りは閉じない（P135 の場面では floor = 使用なので何も書かれない）。全額の `CHARGE` でも数えは上がるが、呼び手の次の `CHARGE` で元に戻せる。封は外れない記録にした。記録の種類が 1 つ増えた。
2. **解放されていない割り当てを全部封じる。** E 34.6（`assess_restore`）は、Run が Journal に全部残っていれば `RECONCILE`（封じない）。指示の文（「解放されていない割り当ては、全額を不明として」）のとおり、区別せずに全部封じた（厳しい側）。`assess_restore` は鎖で使っていないまま。
3. **封は停止中も書ける。** `ALLOCATION_SEAL` を G07 の「停止中に通す記録」に足した（4 → 5）。数えを上げて割り当てを閉じるだけの記録で、復元は STOPPED の間に書く。
4. **印の body の形が変わった。** `call_holds` と、割り当ての `sealed` が増えた。版の番号は 1 のまま（G12 と同じ扱い）。古い印は拒まれるので、消して全部を読み直すことになる。pre-3a の印は本番にまだ無い。
5. **`HOLD_SETTLED` の決め方。** 「その割り当ての、後の `CHARGE`・`RELEASE`・封」で済みにした。`CHARGE` は割り当ての累計で、どの call の物かを台帳は知らないため。1 つの割り当てで 2 つの call が同時に進む時、片方の `CHARGE` がもう片方の押さえの id も済みにする。その id で `hold_call` をやり直すと拒まれる（新しい id で取り直す。安全側）。
6. **ExactApproval を世代に結ぶ場所。** A の型に世代の field は無いので、`action_hash` の中に入れた。`epoch_bound_action` は部品だが、「action が何を覆うか」（G11 の #1）は今もつなぎの部品の定義。`approval_epoch` を証人の floor に入れるか（G12 の 4 章）は 3A を始める時の決めのまま。
7. **関門は派生型を拒む（写し直して受け取るのではなく）。** 指示は「写し直すか、拒む」。両方にした：型が厳密でなければ拒み、厳密でも写しを作って使う。
8. **つないだ行にも、形の規則と entropy の規則が掛かる。** 1 つずつは通る値が、つなぐと拒まれることがある（拒む側）。
9. **`check_call` は承認の期間（`valid_from`〜`expires_at`）を見ない。** 始める時（`start`・`retry`）は見る。call ごとには ExactApproval の期限がある。指示の外なので足していない。
10. **`start_run` の拒みの名前。** 復元で止まっている時、つなぎの部品は部品の例外を `RESTORE_BLOCKED`・`STOPPED` に読み替えて出す（既存の試験の名前のまま）。決めるのは部品。

## 6. 既存の試験で変えた期待

| 試験 | 前 | 今 | 理由 |
|---|---|---|---|
| `test_g11_chain`：拒まれた ALLOCATE の Run の call | `("HOLD", "UNKNOWN_ALLOCATION")` | `("BINDING", "BINDING_VOID")` | call は先に binding を確かめる。台帳の拒みも後ろに残る（同じ試験で直接確かめる） |
| `test_g11_chain`：復元の後の古い Run の call | `("HOLD", "ALLOCATION_RELEASED")` | `("BINDING", "NOT_BOUND")` | 同上 |
| `test_g11_chain`：復元の後の、古い関門の世代 | 新しい世代より小さい | 新しい世代と同じ | 復元が生き残った PEP に世代を渡す |
| `test_g11_chain`：承認の `action_hash` | `action_digest(…)` | `epoch_bound_action(action_digest(…), owner_epoch)` | 承認を世代に結んだ |
| `test_g07_ledger_admin`：停止中に通す記録 | 4 つ | 5 つ | `ALLOCATION_SEAL`（5 章の 3） |
| `test_g08_sag_checks`・`test_g08c_p129_fixes`・`test_g06g_add2`：`REQUEST_RECORD` の helper | `BODY` の形だけ head を付ける／付けない | どの形でもきれいな head を付ける | head の必須をどの形にも広げた。これらはほかの決まりの試験 |
| `test_g08_sag_checks`：大きさの上限（`REQUEST_RECORD`） | data だけで上限まで | data + head で上限まで | head も大きさに数える（G12 から）。`RECORD` の形にも head が付くようになった |

試験を消す・飛ばす・弱めることはしていない。

## 7. 残りの足りない口

G12 の 6 章の一覧から、この単位で閉じた物：**#17**（復元の決定を当てはめる部品）。部分的に閉じた物：**#13**（ExactApproval は `owner_epoch` に結んだ。floor に `approval_epoch` は無いまま）、**#20**（復元をまたぐ再使用は閉じた。ふだんの使用の回数は今もつなぎの部品の表で、A の trusted ledger が要る）。

P135 の #8 のうち残る物（呼び手の務め）。**G14 で、送信の call に関わる物（`RestoreApplication` を通ること、call の前の `check`・`check_call`、ExactApproval の署名と照合、使用の回数）は送信の入口が行うようになった。** 今も残る物は `G14_SEND_ENTRANCE.md` の 8 章：

- **`RestoreApplication` を使うこと、`check` を呼ぶこと。** 台帳は自分が復元された物かどうかを知らない。`apply_restore` を呼ばなければ、封は書かれない。
- **`apply` の前に**、復元した承認を `BindingBook` に入れ、新しい世代の floor を証人に書くこと。
- **`owner_resume` が本当にオーナーの物か**は呼び手が確かめる（部品は順序だけを守る）。
- **call の前に `check_call` を呼ぶこと**、ExactApproval を `epoch_bound_action` で署名・照合すること。
- `RestoreApplication` の状態（当てはめた・再開した）は記憶の中だけ。P1 が落ちると消える（`BindingBook` と同じ）。
- ExactApproval のふだんの使用の回数（上の #20）。

## 8. 結果

### 8.1 commit（`dev/pre-3a`、`384f756` から）

| commit | 中身 |
|---|---|
| `6030e3e` | 直しと試験 |
| `b76f358` | 試験を足した（印の部品、2 人の書き手、復元の止め、変わった形の要求） |
| `e39a0ba` | 文書だけ（この文書の 1〜7・9 章、G12 の文書への書き足し） |
| （この commit） | この 8 章だけ（文書だけ） |

`6030e3e`〜`e39a0ba` の push は、8.5 の回帰が終わる前に出した（session の終わりの hook が、push していない commit を出すよう求めたため）。回帰の結果は、その後に出た。

### 8.2 赤（直す前の木 `384f756`）

`384f756` の写しに、最後の形の `test_g13_p135_fixes.py`（62 本）だけを置いて走らせた：**58 failed、4 passed（UID 1000・UID 0 とも、落ちる組は同じ）**、SigIgn `…1000`。

通った 4 本は、前からあった検査を確かめる試験（4 章）：

- `test_a_mark_holds_a_floor_only_for_a_month_with_a_floor_record_and_only_once`（X10・X11）
- `test_the_gate_takes_values_of_the_exact_types_only[request-subclass]`（X01）
- `test_the_gate_takes_a_credential_of_the_exact_types_only[credential-subclass]`（X03）
- `test_a_request_record_carries_its_head_in_every_form[BODY]`（`BODY` の形の head は G12 から必須）

### 8.3 緑（`tests/unit` の pre-3a の試験、`-k "g0 or g1"`）

`e39a0ba` の木で、UID 1000・UID 0 とも **1969 passed**、SigIgn `…1000`。うち `test_g13_p135_fixes.py` 62 本。

### 8.4 変異（変えた所だけ、両 UID）

96 個：封の記録・押さえの決まり・済んだ id（台帳と状態）、印の部品、`apply_restore`、復元の当てはめの部品、`epoch_bound_action`、`check_call`、関門の型と写し、SAG、管理用の通信、つなぎの部品。P135 の X01・X03・X10・X11・X22 を含む。走らせる試験は `test_g13_p135_fixes.py`・`test_g11_chain.py`・`test_g12_gaps.py`（管理用の通信は `test_g07_ledger_admin.py` も）。木は `b76f358`。

- 1 回目：95 検出、**1 生き残り**（W11：`apply_restore` が証人の形を最初に確かめない）、当たらなかった変異 0。
- W11 は、変異の書き方の誤りだった。確かめの次の行だけを変えていたので、同じ確かめが残っていた（意味が同じ変異）。確かめそのものを外す形に書き直した。src と試験は変えていない。
- 書き直した W11：**検出（UID 0・UID 1000 とも）**、`test_apply_restore_seals_floors_and_closes_once` が落ちる。
- 合わせて **96／96 検出（両 UID）**、SigIgn はどれも `…1000`。1 回目の記録も証拠に残した。

### 8.5 回帰（git clone の中、両 UID、SIGINT・SIGHUP の wrapper 経由）

木は `e39a0ba`（clone の HEAD を記録）。`tests` 全体を 1 回ずつ。

| UID | 結果 | rc | SigIgn |
|---|---|---|---|
| 1000（clone の持ち主 ubuntu） | **8223 passed**、141 deselected、失敗 0（591 秒） | 0 | `0000000001001000` |
| 0（clone の持ち主 root） | **8223 passed**、141 deselected、失敗 0（554 秒） | 0 | `0000000001001000` |

wrapper の記録：`SigIgn before …1007 after …1000`。G12 の終わりは 8161。差の 62 は `test_g13_p135_fixes.py`。走りの後の `/tmp` は 1777。この commit は文書だけなので、回帰は走らせ直していない。

### 8.6 静的な検査・守るもの

`e39a0ba` の木で：

- `ruff check`：All checks passed。`ruff format --check`：462 files already formatted。
- `mypy`：no issues found in 469 source files。
- `lint-imports`（`PYTHONPATH=src`）：14 kept、0 broken。
- `secret_scan`：`--mode index`（commit の前）・`--mode commit`（後）・`--mode worktree` とも rc 0。
- 守るクラス・名前（11 か所）：`384f756` と同じ（違い 0）。
- `384f756` から変えた file は 17（src 8、試験 7、文書 2）。src の 8 つはどれも pre-3a で足した module（`68d2f72` には無い）。`tests/support`・`tests/prototypes`・`docs/decisions`・`docs/STATUS.md` は変えていない。
- 作業の木 `wt-a`（`71805fe`）・`wt-b`（`47d16fc`）・`wt-p`（`92605ac`）は触っていない。

## 9. 限界

- すべて Fake。費用 $0。CI・PR・実のモデル・有料の API・外部の通信は使っていない。
- 独立の点検ではない。変異は自分で選んだ物で、変えた所だけ。
- **SAG が見つけない分け方**：名前とその値に分けた秘密、順を入れ替えた片、path と query に分けた片、head と本文に分けた片。つないだ行は「query の名前どうし」「query の値どうし」「header の値どうし」の 3 つだけ。
- **関門**：Receipt の中の値の型は見ていない（Receipt は P1 が作る）。ラベルは関門では使わない。
- **封じた割り当ての Run の、復元の前に送った call** の答えが後から来た時、その額は `CHARGE` で記録できる。封は残る。数えは、**封の時の額（確定＋不明）を下回らない**。実際の額が封の時の額より多い時だけ、数えは実際の額に上がる（G16 で直した。前の文「数えは実際の額に直る」は、下がる向きにも成り立つ形だったので、P136 の低 1 のとおり、台帳の取っ手を持つ者が `CHARGE` と `RELEASE` で月の使用を下げられた。封じた割り当ての `RELEASE` は G16 から拒む。`docs/reviews/G16_P136_FIXES.md` の 3 章）。
- `USAGE_FLOOR`・`ALLOCATION_SEAL` の証人の seq と hash は、台帳では確かめない（証人を読まない）。どちらも数えを上げる・閉じるだけの記録なので、偽の値でも使える額は増えない。
- 受け取っていない元の文書：Phase 0 の最初の報告の全文は受け取っていない（AGENTS.md 8）。この単位は P135 の報告と code を元にした。
