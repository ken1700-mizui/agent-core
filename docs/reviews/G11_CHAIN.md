# G11 通しの確かめ（pre-3a の部品を Fake だけで 1 本につなぐ）

> 状態：**DRAFT**（2026-12-11。実装者①の記録。独立の点検ではない）
> 枝：`dev/pre-3a`。始め `a93f35e`。指示：G11（G11-plan の案 A）。

## 1. 要約

- G02〜G10 の部品を、Fake だけで 1 本につないだ試験を足した。承認（SpendApproval・RunPlanBinding）→ ALLOCATE → 月の境 → SAG の検査 → 送信の要求（G05）→ 送信の関門（G06）→ 押さえと CHARGE → 失効（2 段階）→ 復元の関門。
- 足したのは 2 file だけ：`tests/unit/test_g11_chain.py`（46 試験）と、つなぎの部品 `tests/pre3a_support/chain.py`。**`src` と `tests/support` は 1 行も変えていない。**
- 指示の 7 つの場面はすべて通った（4 章）。
- 部品どうしの「足りない口」を 22 個（code に印 `GAP-n`）と、印なしの 4 個、見つけた（5 章）。直していない。安全に効くものは 5 つ（5.1）。
- 変異：主な関門を 1 つずつ壊す 32 個を、commit した木で両 UID。32 個とも試験が落ちた（8.3）。
- 回帰（git clone の中、両 UID）：両 UID とも 8108 passed、141 deselected、失敗 0、rc 0（8.4）。
- 既存の `src` の直しが要る所は無かった（止めて相談した所は無い）。判断を仰ぐ点は 9 章に 6 つ。

## 2. 受け取ったもの・作ったもの

- 受け取ったもの：G11 の指示（証拠の `instruction/`）。G11-plan の短報（この会話）。
- 読んだもの：`dev/pre-3a` `a93f35e` の `src` の G02〜G10 の部品の公開の関数と型、それぞれの試験の組み立て方、`docs/reviews/G0x_*.md` の「作っていない」の行。
- 作ったもの：

| file | 中身 |
|---|---|
| `tests/pre3a_support/chain.py`（新） | 偽の P1（`Chain`）と偽の P3（`FakeP3`）。部品から部品へ値を運ぶだけで、決めることは何もしない。部品に口が無い所は `GAP-n` の印を付けた関数で埋めた |
| `tests/unit/test_g11_chain.py`（新） | 場面 1〜7（`test_s1_`〜`test_s7_`、40 試験）、足りない口の今の動き（`test_gap_`、5 試験）、Fake だけを使うことの確かめ 1 試験 |

- 外への通信なし。file も書かない。時計は偽物だけ。管理用の通信（G07）の場面だけ、process の中の AF_UNIX の socketpair を使う（既存の `SocketPairLink`）。

## 3. 鎖の形

1 つの call は、次の順に通る（C2 4.3 と E 34.3 の順）。試験は「どの段で、部品のどの理由で止まったか」を見る。

| 段（`stage`） | 部品 | 止まる理由の例 |
|---|---|---|
| （Run の始め） | `BindingBook.start` → `allocation_for` → `SpendLedger.allocate` → 証人 | `COST_ABOVE_PLAN`、`NOT_IN_PLAN`、`OVER_MONTH_CAP`、`MONTH_STOPPED` |
| `MONTH` | `CallGate.check`（G04） | `NEAR_MONTH_BOUNDARY` |
| `BUDGET` | **つなぎの部品**（GAP-5） | `MONTH_STOPPED`、`ABOVE_ALLOCATION`、`NO_ALLOCATION` |
| `BUILD` | `canonicalize`（G05） | path・header の規則 |
| `SAG` | `sag_checks.admit`（G08） | `CREDENTIAL_FOUND` |
| `APPROVAL` | `check_approval`（A の ExactApproval） | `WRONG_ACTION`、`USED`、`FORGED` |
| `EGRESS` | `egress_check`（G05） | `APPROVAL_MISMATCH` |
| `PERMIT` | `RevocationBook.check_issue`（G09・G10） | `REVOCATION_NOT_ENFORCED` |
| `INSPECT` | `FinalEgressInspector.inspect`（G05） | `INSPECT:FINGERPRINT:url` など |
| `GATE`／`SENT` | `SendGate`（G06） | `REVOKED_GEN`、`OPEN_FAILED`、`OUTCOME_UNKNOWN` |
| （答えの後） | `SpendLedger.charge`・`release` → 証人の checkpoint | — |
| `RESTORE` | `decide_restore`（G09・G10） | `WITNESS_UNREACHABLE` など |

- 台帳は、じかの保存（`FakeSpendStore`）と、G07 の管理用の通信ごし（`LedgerAdminStore` → `LedgerAdminService` → `FakeBackend`）の両方で良い道を通した。
- 「承認した中身」は、宛先・要求の hash（path と本文を含む）・call の最大の額の 3 つの hash にした（GAP-1。部品には定義が無い）。

## 4. 場面と試験

| 場面 | 試験 | 確かめたこと |
|---|---|---|
| 1 良い道 | `test_s1_an_approved_call_passes_every_gate_and_its_charge_matches_the_ledger`（保存じか・管理用の通信ごし） | 承認した本文だけが、承認した宛先に 1 回出る。Receipt は USED。台帳は `ENVELOPE_OPEN, ALLOCATE, CHARGE, RELEASE`、実額 25・解放 75・月の使用 25。binding は CONSUMED。証人の最後の checkpoint は台帳の先頭の seq と hash、月の合計は 25。P1 の印は証人の先頭 |
| 1 | `…an_approval_passes_once`、`…a_signature_that_is_not_the_owners…`、`…two_runs_two_calls…`、`…two_calls_of_one_run…` | 承認は 1 回（2 回目は `USED`）。別の鍵の署名は `FORGED`。2 つの Run・1 つの Run の 2 つの call で、台帳の合計が合う |
| 2 承認と違う | `test_s2_a_call_that_differs_from_the_approved_one_stops`（5 通り） | 1 字足す・1 字変える・別の宛先・別の path・額 +1 は、どれも `APPROVAL`／`WRONG_ACTION`。何も送られず、承認は使われず、その後に承認どおりの call は通る |
| 2 | `test_s2_the_gateway_refuses_on_its_own_when_p1_did_not` | P1 の検査を通さなくても、P3 の EgressCheck が `APPROVAL_MISMATCH` で止める（二重の守り） |
| 2 | `test_s2_a_run_above_its_plan_and_a_call_above_its_allocation_stop` | Run が計画より高い→`COST_ABOVE_PLAN`。計画に無い→`NOT_IN_PLAN`。call が割り当ての残りを超える→`BUDGET`／`ABOVE_ALLOCATION`（つなぎの部品。GAP-5） |
| 3 月の上限 | `test_s3_an_allocation_above_the_month_cap_or_the_envelope_stops` | 3 つ目の ALLOCATE が月の上限を超える→`OVER_MONTH_CAP` |
| 3 | `test_s3_a_stopped_month_passes_nothing_until_the_owner_resumes_it` | 割り当ての超過（130／100）で `MONTH_STOP`。新しい Run は `MONTH_STOPPED`。割り当てを持つ別の Run の call も送られない。オーナーでない署名の resume は `OWNER_SIGNATURE`。オーナーの `MONTH_RESUME` の後は通る |
| 3 | `test_s3_a_month_over_its_cap_stays_stopped_and_the_next_month_is_open` | 月の上限も超えた月は resume できない（`STILL_OVER`）。月が替わると、新しい封筒・Run・call は通る。12 月は止まったまま |
| 3 | `test_s3_no_call_starts_too_close_to_the_month_boundary` | 月の境の手前（60 秒＋余裕 30 分）では call を始めない |
| 4 結果不明 | `test_s4_a_lost_answer_is_unknown_keeps_the_hold_and_is_not_sent_again` | 答えが読めない→`OUTCOME_UNKNOWN`、最大の額 40 が pending、月の使用は 100 のまま。同じ Receipt は `RECEIPT_NOT_ISSUED`、同じ承認は `USED`、自動の再送の規則は False。同じ CHARGE をもう一度書いても記録は増えない。後で実額 30 が分かると、pending と入れ替わる（足されない） |
| 4 | `…a_write_that_fails_after_a_byte…`、`…an_unknown_cost_still_counts_when_another_call_runs_over`、`…a_send_that_definitely_failed…` | 1 byte 出た後の失敗は不明で押さえが残る。不明の 40 がある間に別の call が 70 かかると、使用は 110 で月が止まる。open の失敗は確定の失敗で押さえなし（ただし承認は使われる） |
| 5 失効 | `test_s5_after_a_revocation_no_permit_is_issued_until_it_is_enforced` | RECORDED の間は `PERMIT`／`REVOCATION_NOT_ENFORCED`（承認は使われない）。PEP の ack で ENFORCED になり、通る。証人の floor は世代を上げる前に書かれる |
| 5 | `test_s5_a_revocation_closes_a_request_that_is_partly_written` | 5 byte 出た所で失効→接続は閉じ、`OUTCOME_UNKNOWN`／`REVOKED`、その後は 1 byte も出ない |
| 5 | `test_s5_a_pep_whose_close_failed_is_trusted_only_after_it_is_stopped` | close に失敗した PEP の ack は数えない。次の失効のきれいな ack も数えない（G10 C-1）。`PROCESS_STOPPED` で両方 ENFORCED。新しい PEP で通る。古い PEP からは何も出ない |
| 6 復元 | `test_s6_a_restore_stops_when_the_witness_is_missing_old_or_rolled_back`（5 通り） | 証人に届かない・P1 の印が無い・印が古い・証人が backup の位置まで巻き戻った・それより前まで巻き戻った → どれも止まる。止まっても古い承認は void。Run も call も通らない |
| 6 | `test_s6_after_a_restore_old_approvals_and_spent_budget_do_not_come_back` | 開く場合：台帳は巻き戻り（25）だが月は 85 と数える。失った Run は `run-2`。オーナーの再開まで STOPPED。古い承認は `EPOCH_STALE`・binding は VOID・封筒は CLOSED。古い世代の Receipt は `REVOKED_GEN`、古い PEP の id は `PEP_INSTANCE_REUSED`、古い世代の承認の登録は `EPOCH_STALE`。新しい承認と封筒の後、復元した台帳だけなら通る 60 は拒まれ、15 は通る。call は通る |
| 6 | `test_s6_an_exact_approval_from_before_the_crash_is_not_valid_again` | 前の ExactApproval では送られない（理由は Run が解放済みであること。GAP-20） |
| 7 秘密 | `test_s7_a_registered_secret_in_the_body_stops_at_the_sag`（5 通り） | 本文にそのまま・base64・前に字の付いた base64・改行の入った base64・canary → どれも `SAG`／`CREDENTIAL_FOUND`。何も送られず、承認は使われず、監査の記録に秘密は無い。SAG を通さなくても P3 の inspector が止める |
| 7 | `test_s7_a_registered_secret_in_the_path_stops_at_the_inspector`（2 通り）、`…a_base64_secret_in_the_path_stops` | path の秘密・canary・base64 は `INSPECT` で止まる。何も送られない（承認の 1 回は使われる。GAP-21） |
| 7 | `test_s7_the_same_text_without_the_secret_passes` | 1 字違いの、登録していない文字は通る |

## 5. 足りない口（直していない）

種類：**型**（同じものの形が違う）、**名前**（決まっていない）、**順序**（どちらが先か）、**引数**（渡す口が無い）、**部品**（つなぐ部品そのものが無い）。「確かめ」は、その口の今の動きを固めた試験。

### 5.1 安全に効くもの（取り込みの前に決めたい）

| # | 種類 | 足りないこと | 今のつなぎ方 | 確かめ |
|---|---|---|---|---|
| 4 | 部品 | **P3 の入口が無い。** EgressCheck・inspector・HTTP の組み立て・SendGate を順に呼ぶ 1 つの口が無く、gate は渡された bytes をそのまま、渡された宛先に送る | `FakeP3`：検査を通した封の要求からだけ wire を作る | `test_gap_the_gate_alone_sends_any_bytes_for_a_valid_receipt`（有効な Receipt があれば、承認していない bytes が別の宛先に出る） |
| 6 | 引数 | **Receipt が要求を名指さない。** `request_hash` も宛先も無い。承認の期限（壁時計）を gate の単調な時計に直すのも、call の期限を Receipt に入れるのも呼び手 | 横の表（Receipt の id → 要求の hash）。期限は固定 60 秒 | 同上 |
| 5 | 部品 | **止まった月・割り当ての残りを超える call を、送る前に拒む口が無い。** 台帳の止めが拒むのは `ALLOCATE` と `ENVELOPE_OPEN` だけ。割り当てを持つ Run の call は、止まった月でも台帳としては書ける | call の前に `month_stopped` と割り当ての残りを見る（段 `BUDGET`） | `test_gap_the_ledger_alone_takes_a_call_of_a_stopped_month` |
| 9 | 引数 | **復元の関門の直し（`usage_floor`・`ledger_corrections`）を台帳に入れる口が無い。** 台帳の検査は復元した記録だけで数える | 月ごとの直しを覚え、`ALLOCATE` の前に足して上限と比べる | `test_gap_the_ledger_alone_forgets_what_the_restore_gate_corrected`（台帳だけだと、本当は 360 になる 275 が上限 300 の下で通る） |
| 19 | 順序 | **ALLOCATE が拒まれた Run の binding が BOUND のまま残る。** 同じ run id で始め直すと `RESUME_NOT_RECOVERING`、別の run id だと `PLAN_ALREADY_BOUND`。戻す口が無い | そのまま（計画は使えなくなる） | `test_s3_an_allocation_above_the_month_cap…`（BOUND を確かめる）。始め直しの 2 つの理由は手で確かめた（証拠の `tools/check_gap19.py`） |

### 5.2 そのほか

| # | 種類 | 足りないこと | 今のつなぎ方 |
|---|---|---|---|
| 1 | 名前 | ExactApproval と SealedRequest の `action_hash` が何を覆うかの定義が無い | 宛先・要求の hash・最大の額の hash（`action_digest`） |
| 2 | 型 | hash の形：ExactApproval は `sha256:<hex>`、SealedRequest と `Approval` は素の 64 字（`test_gap_two_hash_forms_and_two_label_enums`） | 前の `sha256:` を取る |
| 3 | 型 | ラベルの enum が 2 つ（`sag_checks.Label` と egress の `DataLabel`。値は同じ） | 値で写す |
| 7 | 名前 | SAG に見せる「要求の記録」の中身が決まっていない（本文だけか、path・header もか） | 本文だけ。だから path の秘密は inspector で止まる（#21） |
| 8 | 型・名前 | gate の `Ack` は PEP の id を持たず、`Evidence` と別の型。Permit の scope の名前（どの宛先がどの scope か）も未定 | `evidence_of`。scope は `egress:<destination_id>` |
| 10 | 部品 | 台帳の状態から証人の `CostCheckpointBody`・`MonthTotal` を作る関数が無い（`confirmed`・`held` の定義、月の一覧） | `month_totals`：`confirmed` は確定額の合計、`held` は月の使用の残り |
| 11 | 部品 | 復元した台帳を `RestoredLedger` として見せる adapter が無い | `EntriesLedger` |
| 12 | 部品 | P1 側の証人の先頭の印の置き場（G10 で出た宿題） | 記憶の中（落ちても残る物として扱う） |
| 13 | 引数 | `approval_epoch` が証人の `GENERATION_FLOOR` に無い。復元の後にどの値から進めるかの元が無い | `owner_epoch` に合わせる（9 章の 2） |
| 14 | 型 | `allocation_for` は `Allocate` の body を返すが、`SpendLedger.allocate` は field を取る | `model_dump` で開く |
| 15 | 引数 | `CHARGE` は割り当ての累計。call ごとの額を累計にするのも、call ごとの不明の額を覚えるのも呼び手 | call の id ごとの表 |
| 16 | 順序 | `RevocationBook.record` は中で世代を上げる。証人の floor を先に書くには、呼び手が次の値を自分で作る | 先に `世代 + 1` の floor を書き、後で同じ値かを見る |
| 17 | 部品 | 復元の決定を当てはめる部品が無い（void → `void_approval`、封筒を閉じる、世代、新しい PEP、STOPPED とオーナーの再開） | `Chain.restore` |
| 18 | 型 | id の形：A の承認は型付きの id（`<種類>_<site>_<hex>`）、pre-3a は素の文字列 | 承認の 3 つの id だけ A の形で作る |
| 20 | 部品 | ExactApproval の使用の回数と失効は A の trusted ledger にあり、この鎖には無い | 記憶の中の表。復元の後に回数が戻らないことは確かめていない |
| 21 | 順序 | inspector は C2 4.3 の順で `PERMIT_CONSUMED` の後。inspector が拒むと、承認の 1 回と Receipt は使われた後になる（設計どおり） | そのまま |
| 22 | 順序 | 失効が RECORDED の間、別の scope の Permit は新しい世代で出るが、PEP はまだ前の世代。gate は `REVOKED_GEN` で拒む（安全側）。承認の 1 回は使われる（`test_gap_a_permit_of_another_scope…`） | そのまま |
| —（印なし） | 部品 | 秘密の登録が 2 か所（SAG の scanner と inspector。鍵も別） | 同じ秘密を両方に登録 |
| —（印なし） | 部品 | `BindingBook`・`RevocationBook` は記憶の中だけ。落ちると、RECORDED のままの失効も消える（復元の後は世代の更新で覆う） | backup の承認から作り直す |
| —（印なし） | 順序 | 台帳と証人のどちらを先に書くか、台帳には書けたが証人に書けない時にどうするかが、部品に無い | 台帳 → 証人。証人に書けない場面は試していない |
| —（印なし） | 部品 | 送信の Lease（`grant_lease`）と、gate の `stop`・`resume` を誰が呼ぶか（Supervisor） | 送るたびに 3 秒を渡す |

## 6. つないで分かったこと（口ではないもの）

1. **管理用の通信の上限**【測った値。試験ではない】：管理用の通信ごしだと、1 つの Run（call 1 つ）で読み 11 回・書き 3 回になった（つなぎの部品が状態を何度も読むため。台帳も書くたびに読む）。上限（読み 60 回／時、PROVISIONAL）だと、時計を止めたままでは 6 つ目の Run が `RATE_LIMITED` → `UNAVAILABLE` で止まる（安全側）。証拠の `tools/count_admin.py`・`count_admin2.py`。
2. **結果不明のまま Run を終える**：`RELEASE` は 1 回だけで、不明の額は外れない（`test_s4_a_write_that_fails_after_a_byte…`：解放 60、使用 40）。後で実額が小さいと分かっても、差は戻らない。設計どおり（E.Z37）で、安全側。
3. **確定の失敗でも承認は使われる**：open の失敗（何も出ていない）でも、ExactApproval の 1 回は使われた後。次の試みには新しい承認が要る（`test_s4_a_send_that_definitely_failed…`）。
4. **path の秘密は、承認を 1 回使ってから止まる**（#7 と #21 の合わせ技）。本文の秘密は SAG で止まり、承認は使われない。
5. **復元は 2 つの鍵で守られる**：古い承認は、`void_approval`（binding は VOID）と世代（`EPOCH_STALE`）の両方で止まる。片方だけ壊す変異（C02・C32）は、どちらも試験が落ちる。

## 7. 入れていないもの

- 月をまたぐ call の押さえ（G04b の `next_month_holds`・`CallExposure`、G06d の `SpendHoldNotSendableError`）。
- 台帳の印の file（`SpendCheckpointFile`、G06e〜g、G10 の add1）。この鎖は file を書かない。
- 台帳の側の復元の判定（`assess_restore`）。復元は `decide_restore` だけ。
- `live_smoke`（E 36）、削除（`denylist`）、`access_epoch` のずれ、データの方針の期限。
- G07 の停止中の制限（`is_stopped` はつないだが、場面にしていない）。
- thread を使う場面（送信と失効の競り合い）。G06 の試験にある。
- 封筒の移し替え、Run の再開（`RESUME`）と再試行（`retry`）。

## 8. 結果

### 8.1 commit

- `577497c`：試験 2 file（`tests/unit/test_g11_chain.py`、`tests/pre3a_support/chain.py`）。
- 文書の commit と push の後の先頭は、証拠の `PROVENANCE.md` に書く。
- CI は走らせていない。PR は作っていない。

### 8.2 緑

- `tests/unit/test_g11_chain.py`：46 passed（UID 1000・UID 0。SigIgn `0000000001001000`）。
- 赤は無い（`src` を変えない単位なので、試験は今の木で通るのが正しい。壊すと落ちることは変異で見た）。

### 8.3 変異（commit した木 `577497c`、両 UID）

`src` の関門を 1 つずつ壊し、`tests/unit/test_g11_chain.py` を走らせた。32 個、両 UID とも 32 KILLED、生き残り 0、当たらなかったもの 0。

| 部品 | 変異 | 数 |
|---|---|---|
| G03 承認と binding | C01 計画より高い Run、C02 古い世代の承認の登録 | 2 |
| G02 台帳 | C03 月の上限、C04 止まった月の ALLOCATE、C05 resume の署名、C06 上限を超えたままの resume、C07 超過で止めない、C08 CHARGE を足す、C09 不明の額を数えない | 7 |
| G04 月の境 | C10 境の手前でも始める | 1 |
| ExactApproval（A） | C11 別の action、C12 使用済み | 2 |
| G08 SAG・文字の検査 | C13 登録した秘密を見つけない、C14 base64 を読まない | 2 |
| G05 EgressCheck・inspector | C15 承認と比べない、C16 action だけ比べる、C17 何も見つけない、C18 登録した秘密を見つけない | 4 |
| G06 送信の関門 | C19 Receipt を 2 回使える、C20 別の世代の Receipt、C21 答えの消失を完了にする、C22 途中の要求を閉じない、C23 PEP の id の使い回し | 5 |
| G09・G10 失効 | C24 RECORDED の間に Permit、C25 close_failed の ack を数える、C26 後のきれいな ack を数える | 3 |
| G09・G10 復元 | C27 印が無くても進む、C28 印より後ろの証人、C29 届かない証人を空として読む、C30 復元した台帳だけで数える、C31 世代を上げない、C32 古い承認を残す | 6 |

- 1 回目（root だけ、commit の前）：C08 と C09 が生き残り、C32 は当て方の誤りで当たらなかった。試験を 2 つ足し（`…two_calls_of_one_run…`、`…an_unknown_cost_still_counts…`）、C32 の当て方を直した。1 回目の log は証拠の `mutants/first/`。
- つなぎの部品（試験の側）は変異していない。

### 8.4 回帰（git clone の中、両 UID）

`577497c` の clone（走らせる UID の持ち物）の中で、`tests` 全体。

| UID | clone の先頭 | 結果 | SigIgn |
|---|---|---|---|
| 1000 | `577497c` | 8108 passed、141 deselected、失敗 0、rc 0 | `0000000001001000` |
| 0 | `577497c` | 8108 passed、141 deselected、失敗 0、rc 0 | `0000000001001000` |

- G10 の終わり（8062）から 46 増えた（この単位の試験の数）。e5 の 41 試験は走らせていない（今までどおり）。
- **開示（自分の誤り）**：1 回目の回帰は、走らせる script の誤りで、SIGINT・SIGHUP を既定に戻す wrapper を通っていなかった（wrapper が別の命令を包んでいた）。SigIgn は `0000000001001001`（SIGHUP を無視したまま）。結果は両 UID とも同じ 8108 passed・rc 0 だったが、約束の形ではないので、script を直して全体をやり直した。上の表はやり直しの結果。1 回目の log は証拠の `regression/first_sighup_ignored/`、誤った script は `tools/final_chain_first.sh`。緑と変異の走りは、初めから wrapper を通っている。

### 8.5 静的な検査・守るもの

`577497c` の木で（証拠の `static/`）。

| 検査 | 結果 |
|---|---|
| `ruff check .` | 通った |
| `ruff format --check .` | 466 file、直す所なし |
| `mypy` | 466 file、問題なし |
| `lint-imports`（`PYTHONPATH=src`） | 契約 14 個、破れ 0 |
| `tools/secret_scan.py` | index（commit の前）・commit（後）・worktree とも rc 0 |
| 守るクラス（AST の比べ、`a93f35e` と） | 11 個とも同じ |
| 変えた範囲（`a93f35e..577497c`） | 新しい 2 file だけ（+1962 行）。`src`・`tests/support`・`tests/prototypes`・`docs/decisions` は 0 file |

## 9. 判断を仰ぐ点

1. **P3 の入口（#4・#6）をどこに作るか。** Receipt に `request_hash` と宛先を入れる（型の変更）か、P3 に「封の要求と Receipt を受けて、検査・点検・組み立て・送信をする」1 つの口を作るか。今は gate だけ呼べば何でも送れる。
2. **`approval_epoch` をどの世代に結ぶか（#13）。** 証人の floor に足す（記録の形の変更）か、`owner_epoch` と同じ物とするか。この単位は後者で仮に置いた。
3. **止まった月・残りを超える call を拒む所（#5）。** 台帳の側（call の前の記録を足す）か、A の Cost Engine の予約に任せるか。
4. **復元の直しを台帳に入れる形（#9）。** 直しの記録を台帳に足す（記録の形の変更）か、P1 の別の保存に持つか。
5. **拒まれた ALLOCATE の後の binding（#19）。** binding を戻す口を作るか、台帳を先に確かめてから bind するか、計画ごと使えなくするのを正とするか。
6. **SAG に見せる要求の記録の中身（#7）。** path・query・header も見せれば、path の秘密も承認を使う前に止まる。

## 10. 限界

- これは Fake だけの通しである。実の socket、実の時計、実の保存、別の process・別の UID は使っていない。
- つなぎの部品は試験の側の code で、本物の配線ではない。段 `BUDGET` と `RESTORE`、復元の当てはめは、つなぎの部品の動きを見ている（部品の動きではない）。5 章の表でそれを分けた。
- 足りない口の一覧は、この 7 場面をつないで当たったものだけ。7 章の部品をつなげば、ほかにも出るはずである。
- 変異は主な関門ごとに 1〜7 個で、G02〜G10 のそれぞれの単位の変異（各文書）の代わりではない。
- 6 章の 1 の数は、このつなぎの部品での値で、本物の P1 の読みの回数ではない。
