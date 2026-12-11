# G14：送信の 1 つの入口（pre-3a）

状態：**DRAFT**（⑤ dev が書いた。独立の点検はまだ）

## 1. 要約

G11〜G13 の文書に「呼び手の務め」として残っていた、送信の call の順序を、部品にした。`dev/pre-3a` の `881c077` から。変えた src は pre-3a で足した module だけ（新しい 2 つと、`gate.py`・`restore_gate.py`）。Phase 2 までの src・型、守るクラス、`tests/support`、`tests/prototypes`、A の既存の文書は変えていない。

- **入口は 2 つの部品でできている。** P1 の側の `SendEntrance`（`agent_core/runtime/send_entrance.py`）と、Gateway の側の `PepEntrance`（`agent_core_egress/entry.py`）。P1 は Gateway の package を import できない（G05 の契約）ので、1 つの class にはできない。呼び手が呼ぶのは `SendEntrance.call` の 1 回だけで、その中で決まった順に全部の段が走る。
- **どこで止まっても、押さえと承認の使用は決まった状態で終わる。** 何も出なかった時は押さえを戻す。出たか分からない時は戻さない。承認の使用は、数えた後は戻さない。
- **復元した台帳では、`RestoreApplication` を通らないと入口が開かない。** 入口は「始まりの印」を求める：最初の起動の印（`FirstStart`）か、この台帳に当てはめた `RestoreApplication`。押さえの id は入口が作り、復元をまたいで重ならない。
- **段を飛ばす道を減らした。** 関門（`SendGate`）は PEP の入口の中に隠れ、最後の検査（inspector）は関門の中で走る。送信には、PEP 自身の EgressCheck が出した印が要る。
- **つなぎの部品（`tests/pre3a_support/chain.py`）の call は、入口を 1 回呼ぶだけになった。** G11 の 7 場面と P135 の 3 場面は、入口だけで通る。
- 残る務めは 8 章。いちばん大きい物：**P3 の戸口は、P1 の段（押さえ・承認・SAG）が済んだことを自分では確かめられない**（PEP の口を直接持つ呼び手は、形の合った Receipt を出せば送れる）。これは A の trusted な Permit／Receipt の署名が要る所で、pre-3a の部品では閉じられない。

## 2. 変えたもの

| file | 何を |
|---|---|
| `src/agent_core/runtime/send_entrance.py`（新） | `SendEntrance`（call の順序、押さえの id、`CHARGE` の決まり）、`ApprovalUses`（承認の使用の数え）、`call_action`・`egress_scope`、口の型（`Sealer`・`PepPort` など） |
| `src/agent_core_egress/entry.py`（新） | `PepEntrance`（PEP の 1 つの戸口：EgressCheck → 印 → EgressCheck をもう一度 → 関門）、`RequestSealer`、印 `Checked` |
| `src/agent_core_egress/gate.py` | 関門に `inspect`（最後の検査）を渡せるようにした。`Dispatch.refused_at`・`inspected`・`nothing_sent` |
| `src/agent_core/runtime/restore_gate.py` | 始まりの印 `FirstStart` と `first_start`。`RestoreApplication` に「どの台帳・どの binding の表に当てはめたか」と `admits`・`claim_entrance`・`witness_head` |
| `tests/pre3a_support/chain.py` | 入口を使う形に書き直した（6 章） |
| `tests/unit/test_g14_send_entrance.py`（新） | 54 本 |
| `tests/unit/test_g11_chain.py`・`test_g13_p135_fixes.py` | 関門を直接さわっていた所を、PEP の戸口を通す形に（7 章） |

import の契約は 14 個とも守られている。`agent_core.runtime` は `agent_core.safety` と `agent_core.spend` だけを使い、`agent_core_egress` は `agent_core` を使わない。

## 3. 入口の順序

`SendEntrance.call(run_id, signed, alloc_id=, destination_id=, method=, path=, body=, labels=, max_cost=, …)` の 1 回で、次の順に走る。返すのは `CallOutcome`（`stage`・`reason`・要求の記録の順 `order`・`call_id`・送信の試み）。

| 段（`stage`） | すること | ここで止まった時 |
|---|---|---|
| `RESTORE` | 始まりの印が、この台帳とこの binding の表の物で、止まっていないこと（`RestoreApplication.admits`） | 何も書かれない |
| `PEP` | PEP が付いていること | 同上 |
| `BINDING` | `BindingBook.check_call`。割り当てがこの Run とこの plan の物であること | 同上 |
| `MONTH` | 月が開いていて、call が月の境までに収まること（`CallGate`） | 同上 |
| `BUILD` | 正規の要求と、鍵つきの hash（sealer の口） | 同上 |
| `SAG` | 要求の記録（head と body）の検査（`admit`） | 同上 |
| `APPROVAL` | オーナーの ExactApproval：この行き先・この要求の hash・この上限の額を、今のオーナーの世代で（`epoch_bound_action`） | 同上 |
| `HOLD` | `CALL_HOLD`（call の上限の額）。**ここから押さえがある** | 台帳が拒めば、押さえは無い |
| `EGRESS` | PEP の EgressCheck。通ると PEP が印（`Checked`）を出す | 押さえを戻す |
| （記録） | 要求の記録を保存する | 例外なら押さえを戻して、そのまま上げる |
| `PERMIT` | 行き先の取り消しが開いていないこと。承認をもう一度確かめ、使用を数える。**ここから承認は使用済み** | 押さえを戻す（`PERMIT` または `APPROVAL`） |
| （送信） | PEP：印の確かめ → EgressCheck をもう一度 → Receipt を受ける → 関門の中で hash の照合 → 最後の検査 → bytes を作る → 送る | 下の表 |

送信の後：

| PEP の答え | 入口のすること | `stage` |
|---|---|---|
| 全部書けた | 押さえはそのまま。答えを待つ（`answer`・`answer_lost`） | `SENT` |
| 書き始めの形で返した（`begin_only`） | 同上 | `STARTED` |
| 何も出ずに終わった（`nothing_sent`：送信の前に止めた、または確かな失敗） | 押さえを戻す | `EGRESS`・`INSPECT`・`GATE`（止めた所） |
| 出たか分からない（`OUTCOME_UNKNOWN`） | その場で「不明」として記録する（上限の額を pending に）。押さえは戻さない | `GATE` |
| 例外が上がった | 押さえはそのまま。例外をそのまま上げる | — |
| 最後の検査を通らずに書き始めた PEP | `EntranceRefusedError("NOT_INSPECTED")`。押さえはそのまま | — |

その後の決まり（`answer`・`answer_lost`・`reconcile`）も入口の物になった。`CHARGE` は割り当ての累計なので、入口が「この call の pending」を覚えていて、累計を作る。`answer_lost` は、何も出ていなければ押さえを戻し、そうでなければ不明として記録する。2 回呼んでも変わらない。

1 つの lock が、入口の台帳への書き込み・Permit の段・自分の表を 1 列にする。PEP の呼び出しは lock の外（送信の間、ほかの call を止めない）。承認の使用は `ApprovalUses.claim` の 1 手で数える（確かめと数えの間に、ほかの call が入れない）。

## 4. 始まりの印と、押さえの id（指示の 2）

- 入口は、次のどちらかの印でだけ開く。どちらでもなければ `START_MARK_REQUIRED`。
  - **`FirstStart`**：`first_start(witness=, seen_head=)` だけが作る。証人に記録が 1 つも無く、P1 が証人の先頭の印を持っていない時だけ（どちらかがあれば `NOT_FIRST_START`）。台帳に記録があれば、入口は `LEDGER_NOT_EMPTY` で開かない。
  - **`RestoreApplication`**：`apply` が、**この台帳とこの binding の表**に対して済んでいること。済んでいなければ `RESTORE_NOT_APPLIED`、ほかの台帳・表なら `RESTORE_OTHER_LEDGER`。
- 復元した台帳を、印なしで（または最初の起動の印で）開く道は無い：証人には復元の前の記録があるので `first_start` は拒み、台帳には記録があるので `FirstStart` の入口は開かない。
- 入口は call のたびに印に聞く（`admits`）。復元で止まっている間（`RESTORE_BLOCKED`、オーナーが再開するまでの `STOPPED`）は、call は `RESTORE` で止まる。Run を始める前にも、つなぎの部品は `SendEntrance.check_start` を呼ぶ。
- 1 つの印で開く入口は 1 つ（2 つ目は `START_MARK_USED`）。
- **押さえの id は入口が作る**：`call-w<始まりの時の証人の先頭>-<連番>`。最初の起動は `w0`、復元の後は、復元の決定の時の証人の先頭（復元のたびに大きくなる）。復元の前の id は、復元の後には出ない。念のため、開く時に最初の id が台帳にもうあれば `CALL_IDS_TAKEN` で開かない。Receipt・Permit・試みの id（`rcpt-`・`permit-`・`att-`＋call の id）と、`CHARGE` の id（`charge-<call の id>-not-sent／unknown／done／reconciled`）も入口が作る。

## 5. 段を飛ばす道を減らした所（指示の 3）

「次の段が、前の段の済みの印を求める」形にできた所：

| 印 | 作る所 | 求める所 | 飛ばすと |
|---|---|---|---|
| 始まりの印（`FirstStart`・`RestoreApplication`） | `first_start`、`RestoreApplication.apply` | `SendEntrance` を開く時と、call のたび | 開かない／`RESTORE` |
| `BuiltRequest` | `RequestSealer.build` | `RequestSealer.seal` | `NOT_BUILT` |
| EgressCheck の済みの印（`Checked`） | `PepEntrance.check` だけ（module の中の値が無いと作れない） | `PepEntrance.send`。その PEP が出した、まだ使っていない印で、Receipt の要求の hash と合うこと | `NOT_CHECKED`・`RECEIPT_MISMATCH` |
| 最後の検査 | 関門の中（`SendGate(inspect=…)`） | — （関門の `begin` の中で必ず走る） | 飛ばせない。拒まれると `INSPECT`、Receipt は使用済み |
| 押さえ | 入口（`HOLD` の段） | 入口の中の後ろの段。外から Permit の段だけを呼ぶ口は無い | — |

- `PepEntrance` の外から見える口は 12 個だけ（`check`・`send`・`revoke`・`stop`・`resume`・`grant_lease` など）。関門・`accept_receipt`・`begin` は外に出ていない。つなぎの部品の `FakeP3` にも `gate` は無い。
- 最後の検査は、関門が自分の写しに対して行う。hash を確かめた物・検査した物・送る物が 1 つの object になった（G11 では、検査は呼び手が関門の前に別に呼んでいた）。
- PEP は送る時に EgressCheck をもう一度行う（印を出した後に、データの方針の期限が切れた・access の世代が上がった、を見る）。

できなかった所は 8 章。

## 6. つなぎの部品に残る「自分で決めている所」（指示の 4）

`Chain.call` は `self.entrance.call(...)` の 1 回になった。試験が、`Chain.call` の中に段の名前や部品の呼び出しが無いことを、source を読んで確かめる。

**減った分（入口の物になった）**

| 前（G13 まで） | 今 |
|---|---|
| call の段の順（binding → SAG → 承認 → 押さえ → EgressCheck → 記録 → Permit → inspector → 関門）を自分で並べる | `SendEntrance.call` |
| 何を承認するか（`action_digest`。#1） | `call_action`（src）。つなぎの部品は同じ物を呼ぶだけ |
| 押さえの id を作る（PEP の id を入れて、復元をまたいで重ならないようにする） | 入口が作る（4 章） |
| 何も出なかった時に押さえを戻す・不明を記録する・`CHARGE` の累計を作る（#15） | 入口 |
| ExactApproval の使用の回数の表 | `ApprovalUses`（src。数えるのは入口） |
| inspector を関門の前に呼ぶ（#4 の残り） | 関門の中 |
| 承認の残りの時間を関門の時計に直す（#6 の残り）、Receipt の field を作る | 入口の Permit の段 |
| 取り消しの確かめ（`check_issue`）を Permit の前に呼ぶ | 入口の Permit の段 |
| 復元の後に `check` を呼ぶ | 入口（call のたび）と `check_start` |
| 行き先の取り消しの scope の名前 | `egress_scope`（src） |

**残った分**

| 印 | 何を自分で決めているか |
|---|---|
| OWN-1 | 送信の Lease を、つなぎの部品（`FakeP3.send`）が送信のたびに出す。Supervisor の役 |
| OWN-2 | 入口に渡す設定（鍵、SAG の決まり、call の長さ、承認の期限の上限、世代）は、つなぎの部品の Fake の値 |
| OWN-3 | 割り当ての名前（`alloc-<run>`）と、Run と割り当ての対応 |
| GAP-2 | ExactApproval の `sha256:` 付きの hash と、Gateway の素の hash の読み替え（入口の中にも 1 行ある） |
| GAP-3 | SAG と Gateway の label の enum が別（値は同じ）。入口は SAG の物を受け、sealer の口で値に直す |
| GAP-8 | 関門の Ack は PEP の名前を持たず、取り消しの表の Evidence でもない（読み替え） |
| GAP-9・11・17 | 復元：台帳の読み直し、`RestoredLedger`、復元した承認を表に入れる、floor を証人に書く、の順 |
| GAP-10 | 証人の `MonthTotal` を台帳の状態から作る |
| GAP-12 | 証人の先頭の印をどこに置くか |
| GAP-13 | 証人の floor に `approval_epoch` が無い |
| GAP-14 | `allocation_for` の Allocate の body を台帳の引数に直す |
| GAP-16 | 取り消しの表が世代を上げた後、floor を証人に書く |
| GAP-18 | A の承認の id の形 |
| — | Run を始める・終える、証人に書く、取り消しを記録する、月の合計、は今もつなぎの部品が順に呼ぶ（送信の call の外） |

## 7. 既存の試験で変えた期待

| 試験 | 前 | 今 | 理由 |
|---|---|---|---|
| `test_g11_chain`：`test_s2_the_gateway_refuses_on_its_own…` | `egress_check` を直接呼び、`EgressRefusedError("APPROVAL_MISMATCH")` | PEP の戸口の `check` の答え `(None, "APPROVAL_MISMATCH")`。承認どおりの要求には印が出る | EgressCheck は PEP の戸口の中。拒みの理由は同じ |
| `test_g11_chain`：`test_s4_a_lost_answer…` の、同じ Receipt の 2 度目 | 関門を直接呼んで `RECEIPT_NOT_ISSUED` | PEP の戸口に同じ Receipt を出して `RECEIPT_EXISTS` | 関門は外から呼べない。同じ Receipt は、受け取りの所で拒まれる。どちらも何も出ない |
| `test_g11_chain`：復元の後、古い Receipt を新しい PEP へ | 関門を直接呼ぶ | PEP の戸口を通す（理由は同じ `REVOKED_GEN`） | 同上 |
| `test_g11_chain`：`test_closed_the_gate_alone…` と `_free_receipt` | つなぎの部品の関門を使う | 試験が自分で作った関門（`pep-alone`）を使い、つなぎの部品の側には何も残らないことも見る | つなぎの部品に関門が無い。「関門だけでは台帳を知らない」ことの試験なのは同じ |
| `test_g11_chain`・`test_g13_p135_fixes`：`p3.gate.…` | 関門の属性 | PEP（`p3.…`・`p3.entrance.…`） | 名前の付け替えだけ |
| EGRESS で拒まれた call の台帳 | 何も書かれない | `CALL_HOLD` と、戻しの `CHARGE` が書かれる（合計は元のまま） | 押さえを EgressCheck の前に取る（9 章の 1）。この形を直接見ていた既存の試験は無い。新しい試験で確かめる |

試験を消す・飛ばす・弱めることはしていない。

## 8. 残る務め（部品にできなかった所）

（G15 の追記：下の 1 は G15 で閉じた（Receipt に P1 の印。鍵は試験用の HMAC）。2 は途中まで（「再起動の後だ」と告げられた台帳の取っ手は拒む。告げられなかった取っ手は残る）。`docs/reviews/G15_RECEIPT_MARK.md` の 3〜6 章。）

1. **P3 の戸口は、P1 の段が済んだことを確かめられない。** `PepEntrance.send` が求めるのは、自分の EgressCheck の印と、形の合った Receipt。押さえ・承認・SAG が済んだことは、P1 の `SendEntrance` を通ることでしか保たれない。PEP の口を直接持つ呼び手は、自分で `check` を呼び、Receipt を作って送れる（試験では `FakeP3.push` がこれをする。世代・期限・PEP の id・要求の hash は確かめられる）。閉じるには、P1 が署名した Permit／Receipt を P3 が検証する形（A の trusted な台帳と鍵）が要る。
2. **台帳は、自分が復元された物かどうかを知らない**（G13 から同じ）。入口を通らずに `SpendLedger.hold_call` を直接呼べば、復元した台帳でも、封じられていない割り当てには押さえが取れる。入口は印を求めるが、台帳そのものは求めない（台帳は Phase 2 の src）。
3. **印は Python の決まりごと。** `Checked`・`FirstStart` は、module の中の値が無いと作れないが、同じ process の中で module の中を触る code は止められない。関門を自分で作る呼び手、transport を直接持つ呼び手も、部品では止まらない（配線と、OS の権限の務め）。
4. **Run を始める・終える、証人、取り消しの記録は、入口の外。** 順序（台帳と証人のどちらを先に書くか、など）は今も呼び手が決める。入口は `check_start` を出すだけ。
5. **送信の Lease**（OWN-1）。誰が `grant_lease`・`stop`・`resume` を呼ぶか。
6. **入口の設定**（OWN-2）。鍵・世代・期限を入口に渡すのは呼び手。違う世代を渡せば、その世代で確かめる。
7. **`BindingBook`・`ApprovalUses`・入口の call の表は記憶の中だけ。** P1 が落ちると消える。復元をまたぐ再使用は、G13 の世代の結びと封で閉じている。落ちた時に送信の途中だった call は、入口の表からは消え、台帳の押さえとして残る（復元で封じられる）。
8. **`owner_resume` が本当にオーナーの物か**は呼び手が確かめる（G13 から同じ）。
9. **1 つの P1 に入口は 1 つ**、は印が守る（1 つの印で 1 つ）。同じ `ApprovalUses` を 2 つの入口に渡した時は、`claim` の 1 手が二重の使用を止める。

## 9. 判断を仰ぐ点（読みと選び）

1. **押さえを EgressCheck の前に取る。** 指示の順（押さえ → EgressCheck）のとおり。その結果、EgressCheck で拒まれた call は、台帳に `CALL_HOLD` と戻しの `CHARGE` を残す（G13 までは何も残らなかった）。合計は変わらない。逆の順（EgressCheck → 押さえ）なら記録は減るが、「検査は通ったのに押さえが取れない」時に PEP の印が 1 つ余る。安全の強さは同じと読んだ（どちらも、送信の前に押さえがある）。
2. **承認の使用は、Permit の段で数える。** 承認は 2 回確かめる（押さえの前と、Permit の段）。使用を数えるのは 2 回目で、EgressCheck や記録で止まった call は承認を使わない。1 回目で数える形なら、拒まれた要求でも承認が減る（厳しいが、オーナーが同じ要求を承認し直すことになる）。どちらでも、送信の前に 1 手で数えるので、二重の使用は無い。使用は、数えた後は戻さない（最後の検査や関門で止まっても）。
3. **入口を 2 つに分けた。** 指示は「送信の 1 つの入口」。P1 が Gateway を import できない契約（G05）があるので、P1 の側の入口が全体の順を決め、Gateway の側の戸口を口（`PepPort`）で呼ぶ形にした。契約を変えれば 1 つにできるが、P1 と P3 の境が消える。
4. **不明の終わりは、入口がその場で記録する。** G13 までは、呼び手が後で `answer_lost` を呼んで記録していた。関門が `OUTCOME_UNKNOWN` を返した時、入口はすぐ上限の額を pending にする（戻し忘れ・記録し忘れが無い）。
5. **最初の起動でない始まりは、どれも復元の門を通る。** 「ふつうの再起動」の印は作っていない。台帳に記録がある P1 は、`decide_restore` → `RestoreApplication` を通る（証人と合っていれば、何も封じられず、オーナーの再開を待つ）。再開が要らない再起動を作るなら、別の決定が要る。
6. **止まっている復元でも入口は開く**（開いて、何も通さない）。つなぎの部品が「止まった」理由を call の結果として返せるように。開かない形にもできる。
7. **`ALLOCATION_OF_ANOTHER_RUN` を足した。** 割り当てがその Run とその plan の物かを、入口が台帳の割り当てと比べる。G13 までは、つなぎの部品の名前の決まり（`alloc-<run>`）だけだった。
8. **関門の `inspect` は、渡した時だけ走る**（渡さなければ今までどおり）。既存の関門の試験（G05〜G13）をそのまま残すため。`PepEntrance` は必ず渡す（`FinalEgressInspector` の厳密な型だけを受ける）。
9. **`call_action`・`egress_scope` を src に移した。** 「何を承認するか」（G11 の #1）の定義が、試験の支えから部品に移った。中身は同じ（行き先・要求の hash・上限の額）。A の承認の型と合わせるかは 3A の決定。
10. **Receipt は、call の長さと承認の残りの短い方で切れる。** どちらも PEP の時計に直して Receipt に入れる（G12 の #6 と同じ決まり。入口の物になった）。

## 10. 試験（指示の 5）

`tests/unit/test_g14_send_entrance.py`（54 本）。

- **順序**：部品を spy して、1 回の call が 3 章の順に呼ぶこと。押さえの id の形。`call_action` の決まり。
- **各段で止める**：PEP なし、binding、ほかの Run の割り当て、月、BUILD、SAG、承認、押さえ（額が足りない）、EgressCheck、Permit（取り消し）、call の途中で取り消された承認、関門の中の最後の検査、不明の終わり、確かな失敗。それぞれで、送信が出ないこと、押さえと承認の使用の状態。
- **途中の例外**：EgressCheck・記録・Permit の段の例外は、押さえを戻してから上がる。送信の中の例外は、押さえを残して上がる。戻しの `CHARGE` が失敗した時。押さえを取る時の例外。戻した後の例外で 2 度戻さない。最後の検査なしで送る PEP。
- **入口の外から**：PEP の外に見える口の一覧、関門に届かないこと、印（ほかの PEP の物・使った物・作った物・ほかの型）、印と Receipt と要求の結び、送る時の EgressCheck のやり直し、最後の検査で止まった Receipt は使用済み、`inspect` のある関門と無い関門、`nothing_sent` の表、sealer。
- **始まりの印**：`first_start` の決まり、開く時の拒み、復元した台帳を印なしで開けないこと（P135 の、台帳だけを復元した形。Run の開始も）、オーナーが再開するまで止まること、復元をまたぐ押さえの id、ほかの台帳に当てはめた印。
- **同時の 2 つの call（thread）**：同じ承認で 2 つ → 送信は 1 つ、もう片方は `APPROVAL`／`USED` で押さえを戻す。同じ割り当てで、合わせると額を超える 2 つ → 1 つだけ押さえが取れる。たくさんの call を同時に → 合計が合う。`ApprovalUses.claim` の取り合い。
- **その後の決まり**：`answer`・`answer_lost`・`reconcile` の状態の決まり、書き始めの形の call。
- **つなぎの部品**：`Chain.call` が段を自分で決めていないこと（source を読む）。
- G11 の 7 場面（`test_g11_chain.py`）と P135 の 3 場面（`test_g13_p135_fixes.py`）は、入口を使うつなぎの部品で通る。

## 11. 結果

### 11.1 commit（`dev/pre-3a`、`881c077` から）

| commit | 中身 |
|---|---|
| `323f7d9` | 入口・戸口・始まりの印、つなぎの部品、試験 |
| `8aed219` | 文書だけ（この文書の 1〜10・12 章、G12・G13 の文書への 1 行ずつ） |
| （この commit） | この 11 章だけ（文書だけ） |

push は、11.5 の回帰が終わってから出した（指示のとおり）。

### 11.2 赤（直す前の木 `881c077`）

`881c077` の写しに、最後の形の試験（`test_g14_send_entrance.py`・`test_g11_chain.py`・`test_g13_p135_fixes.py`）と、つなぎの部品を置いて走らせた：**3 つの file とも読み込みの誤り**（`ImportError: cannot import name 'FirstStart' from 'agent_core.runtime.restore_gate'`）、UID 1000・UID 0 とも同じ、SigIgn `…1000`。新しい部品が無いので、試験は 1 本も始まらない。1 本ずつの歯は、11.4 の変異で確かめた。

### 11.3 緑（`tests/unit` の pre-3a の試験、`-k "g0 or g1"`）

`8aed219` の木で、UID 1000・UID 0 とも **2023 passed**（G13 の 1969 + 54）、SigIgn `…1000`。

### 11.4 変異（変えた所だけ、両 UID）

91 個：入口（開く時の決まり、各段、押さえを戻す・残す、`CHARGE` の累計、その後の決まり、`call_action`、`ApprovalUses.claim`）51、PEP の戸口 17、関門の最後の検査と印 9、始まりの印 14。

- 1 回目：85 検出、**6 生き残り**、当たらなかった変異 0（両 UID とも同じ）。
  - E11・E12（割り当ての Run と plan の、片方だけを比べる）、E22（印の無い PEP の答えを通す）、E42（押さえを 2 度戻す）、N13（inspector の型を見ない）、N15（印の型を見ない）。
- 試験を 4 本足した（src は変えていない）。2 回目：90 検出、1 生き残り（E42）。台帳は同じ `CHARGE` の繰り返しを黙って受けるので、記録の数では見えなかった。試験を「台帳に `CHARGE` を頼むのは 1 回」と確かめる形に直した。
- 最後の形の試験で通しの 3 回目：**91／91 検出（UID 0・UID 1000 とも）**、SigIgn はどれも `…1000`。1 回目・2 回目の記録も証拠に残した。
- lock を外す変異は入れていない（12 章）。

### 11.5 回帰（git clone の中、両 UID、SIGINT・SIGHUP の wrapper 経由）

`8aed219` の clone（走らせる UID の持ち物）で、`tests` の全部を 1 回ずつ：

| UID | 結果 | SigIgn |
|---|---|---|
| 1000 | **8277 passed、141 deselected、failed 0**、rc 0 | `0000000001001000` |
| 0 | **8277 passed、141 deselected、failed 0**、rc 0 | `0000000001001000` |

8277 = G13 の 8223 + 54。E-5 の 41 本は走っていない（条件に合う host ではない。今までどおり）。`/tmp` は 1777 のまま。

### 11.6 静的な検査・守るもの（`8aed219`）

- `ruff check`・`ruff format --check`（465 files）・`mypy`（472 files）・`lint-imports`（14 kept、0 broken）：どれも通る。
- `secret_scan`：commit の前（index）・後（commit）・worktree、どれも rc 0。
- 守るクラス・関数（`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation`）：11 か所、`881c077` と同じ。
- 変えた src は 4 つ：`gate.py`・`restore_gate.py`（どちらも pre-3a で足した module。A の `71805fe` には無い）と、新しい `entry.py`・`send_entrance.py`。`tests/support`・`tests/prototypes`・`docs/decisions`・`docs/STATUS.md`・`pyproject.toml`・import の契約は変えていない。
- A（`71805fe`）・B（`47d16fc`）・`dev/post-sg1`（`92605ac`）の木は触っていない。

## 12. 限界

- 全部 Fake の上の試験（証人・transport・時計・PEP の登録）。実の通信、実の鍵、実の process の境は試していない。
- thread の試験は、取り合いの窓を広げる仕掛け（段の途中で待つ）で確かめた。あらゆる並びを尽くしたものではない。lock を外す変異は入れていない（落ちたり落ちなかったりするため）。二重の使用を止めるのは `claim` の 1 手で、こちらは変異で確かめた。
- 入口の表（call の状態）は記憶の中だけ。P1 が落ちた後の続きは、復元の決まり（G13）に任せている。
- 独立の点検はまだ。8 章の 1（P3 が P1 の段を確かめられない）は、この単位では閉じていない。
