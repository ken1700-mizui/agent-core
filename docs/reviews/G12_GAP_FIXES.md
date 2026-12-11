# G12 足りない口の直し（安全に効く 5 つと判断点 6）

> 状態：**DRAFT**（2026-12-11。実装者①の記録。独立の点検ではない）
> 枝：`dev/pre-3a`。始め `7024515`。指示：G12。元の一覧：`docs/reviews/G11_CHAIN.md` 5 章・9 章。

## 1. 要約

- G11 で見つけた「足りない口」のうち、安全に効く 5 つ（#4・#6 の関門の入口、#5、#9、#19）と判断点 6（#7）を、部品そのものの働きにした。
- 変えた `src` は pre-3a で足した module だけ（8 file）。Phase 2 までの既存の `src`、守るクラス、`tests/support`、`tests/prototypes` は変えていない。
- G11 の通しの試験（7 場面）は、つなぎの部品が代わりにしていた検査を外し、部品の働きで通る。「足りない口」を確かめていた試験のうち 3 本は「閉じた」確かめに書き換えた（5 章）。
- 残りの足りない口は直していない。一覧のまま残す（6 章）。
- `approval_epoch` は今のまま（仮に `owner_epoch` と同じ）。**3A を始める時に決める**（4 章）。
- 赤 49／50（両 UID）→ 緑 1904（両 UID）→ 変異 45／45（両 UID）→ 回帰・静的検査は 8 章。
- 止めて相談する条件（Phase 2 までの `src` や型を変えないと直せない）には当たらなかった。直し方が分かれて安全の強さが変わる所は、強い側を取り、9 章に挙げた。

## 2. 変えたもの

| file | 中身 |
|---|---|
| `src/agent_core_egress/gate.py` | `Receipt` に `request_hash`・`destination_id`。`SendGate` は `registry`・`key` を持ち、封の要求（`SealedRequest`）から自分で bytes を組み立てる |
| `src/agent_core/spend/types.py`・`state.py`・`ledger.py` | 記録 `CALL_HOLD`（`hold_call`）と `USAGE_FLOOR`（`record_usage_floor`） |
| `src/agent_core_egress/ledger_admin.py` | 管理用の通信が 2 つの記録を通す。停止中に通すのは `USAGE_FLOOR` だけ |
| `src/agent_core/spend/binding.py` | `allocation_refused`（binding を `VOID` に）。拒まれた計画だけ、新しい承認で結び直せる |
| `src/agent_core/safety/sag_checks.py` | `StoreRequest.head` と `request_head`。要求の記録は head（method・path・query・header）ごと調べる |
| `src/agent_core/runtime/restore_gate.py` | `RestoreDecision.witness_head_hash`（`USAGE_FLOOR` が名指す証人の記録の hash） |
| `tests/unit/test_g12_gaps.py`（新） | 53 本。部品を 1 つずつ直接呼ぶ |
| `tests/pre3a_support/gate_requests.py`（新） | 関門の試験が使う、封をした偽の要求 |
| `tests/pre3a_support/chain.py`・`tests/unit/test_g11_chain.py` | 5 章 |
| `tests/unit/test_g06*.py`（3）・`test_g09_*.py`（2）・`test_g10_p131_revocation.py`・`test_g07_ledger_admin.py`・`test_g08_sag_checks.py` | 呼び方を新しい口に合わせた（5.3） |

`src` は +329 行／−27 行。

## 3. 直したこと

### 3.1 送信の関門の入口（#4・#6）

- **前**：Receipt は要求も宛先も名指さず、関門は渡された bytes を、渡された宛先へ送った。
- **今**：
  - Receipt は `request_hash`（64 字）と `destination_id` を持つ。
  - 関門は bytes を受け取らない。封の要求を受け、(1) 宛先が Receipt と同じか、(2) 要求から**自分で計算し直した** hash が Receipt の hash と封の hash の両方と同じか、を確かめ、(3) 自分の宛先の登録から HTTP/1.1 の bytes を組み立てて送る。
  - 合わなければ何も出さない（`DESTINATION_MISMATCH`・`REQUEST_MISMATCH`・組み立ての理由）。その Receipt は使用済み（`NOT_DISPATCHED`）になる。
  - 封の要求でない物（bytes・文字列・subclass）や `Credential` でない物は、Receipt を取る前に `BAD_REQUEST`。
  - 同じ Receipt の 2 回目は `RECEIPT_NOT_ISSUED`（前からの働き。同じ要求でも拒む）。
- **hash の読み**：比べるのは、封の鍵つきの `request_hash`（認証情報を入れる前の内容）。C1 9.2 (1)「封をしたリクエストから、Gateway 自身が request_hash を計算し直し、Permit と比べる。認証情報を注入する前の内容で計算する」に合わせた。指示の「実際に出す bytes の hash」を wire の SHA-256 としなかった理由は 9 章の 1。
- **試験**：`test_g12_gaps.py` の関門の 22 本、通しは `test_closed_the_gate_alone_sends_only_the_request_and_destination_of_its_receipt`。

### 3.2 止まった月（#5）

- **前**：止まった月・割り当ての残りを超える call を拒むのは、つなぎの部品だった。
- **今**：台帳に記録 `CALL_HOLD {alloc_id, hold_id, month, amount}` を足した（`SpendLedger.hold_call`）。call を送る前に、その最大の額を押さえる。台帳が拒む理由：

  | 理由 | 条件 |
  |---|---|
  | `UNKNOWN_ALLOCATION` | 割り当てが無い |
  | `ALLOCATION_RELEASED` | 解放済み |
  | `HOLD_MONTH_MISMATCH` | 月が割り当ての月と違う |
  | `MONTH_STOPPED` | 月が止まっている |
  | `ABOVE_ALLOCATION` | 確定＋不明＋今回 が割り当てを超える |
  | `OVER_MONTH_CAP` | 月の合計＋今回 が月の上限を超える |

- 押さえは割り当ての `pending_unknown` に足される。実額が分かったら `CHARGE`（累計）で置き換える。何も出なかった時は `CHARGE` で戻す。
- `CHARGE` は「起きたこと」の記録のままで、止まった月でも書ける（拒むと事実が残らない）。
- 拒まれた押さえは記録を残さない。同じ `hold_id` をもう一度入れても二重にならない（中身が違えば衝突として拒む）。
- 管理用の通信：`CALL_HOLD` は通すが、停止中は通さない。
- **試験**：台帳の 8 本、通しは `test_closed_the_ledger_alone_refuses_the_hold_of_a_stopped_month` と場面 2・3（stage `HOLD`）。

### 3.3 復元の直し（#9）

- **前**：復元の関門が決めた使用済みの下限を台帳に入れる口が無く、つなぎの部品が覚えていた。
- **今**：記録 `USAGE_FLOOR {month, floor, witness_seq, witness_hash}`（`SpendLedger.record_usage_floor`）。
  - 証人の id に結ぶ：`witness_seq`（1 以上）と `witness_hash`（`sha256:<hex>`）。関門の決定が `witness_head`・`witness_head_hash` で渡す。
  - 上げるだけ：当てはめる時に `floor − その時の月の使用` が正なら、その分だけ足す。負や 0 なら何も変わらない。
  - 二重にならない：記録の鍵は `usage_floor:{month}:{witness_seq}`。同じ直しは同じ記録。別の `witness_seq` で同じ `floor` を入れても、月はもう `floor` にあるので足されない。
  - 台帳だけを読み直しても直しの後の額になる（記録から状態を作るため）。印（checkpoint）にも入る。
  - 足した分は、月の使用（`month_usage`）、月の合計（`month_total`）、新しい封筒の検査に数える。月の上限を超えれば、月の止めを書く。
- **試験**：台帳の 7 本、通しは `test_closed_the_ledger_alone_keeps_what_the_restore_gate_corrected` と場面 6。

### 3.4 拒まれた ALLOCATE（#19）

- **前**：ALLOCATE を拒まれた Run の binding が `BOUND` のまま残り、計画が使えなくなった。
- **今**：`BindingBook.allocation_refused(run_id)` が binding を `VOID`（終わりの状態）にする。
  - 無効の binding は `start`・`retry`・`consume` のどれにも使えない（`BINDING_VOID`）。
  - 同じ計画は、**新しい承認**に入っていれば結び直せる。拒まれた計画だけが対象で、ほかの計画の id を別の承認にもう一度入れるのは前と同じく `RUN_PLAN_EXISTS`。
  - 結び直した binding は新しい承認の物。古い承認で始めると `BINDING_OF_ANOTHER_APPROVAL`。
  - 拒まれた Run の id は使用済み。結び直しの後も使えない（`RUN_ALREADY_BOUND`）。
- **試験**：binding の 5 本、通しは場面 3（`test_s3_an_allocation_above_the_month_cap_or_the_envelope_stops`）と場面 6。

### 3.5 判断点 6：SAG に見せる要求の記録（#7）

- **前**：SAG に見せるのは本文だけ。path の秘密は inspector で止まり、その時には承認の 1 回が使われていた。
- **今**：`StoreRequest.head` に、`request_head(method, path, query, headers)` で作った head を入れる。
  - head は本文と同じ scanner で調べる（記録の形。path は区切りごと）。見つけた物の `view` は `head_` で始まる。
  - head は大きさ、文字の決まり（深すぎる JSON・二重の encode）、監査の hash に入る。
  - 要求の記録（`REQUEST_RECORD`）の本文に head が無ければ `REQUEST_HEAD_REQUIRED`。head をほかの target に付けると `BAD_REQUEST`。
  - path の秘密・canary・base64 は stage `SAG` で止まり、承認は使われない。監査の記録に秘密は出ない。
- **試験**：SAG の 11 本、通しは場面 7（`test_s7_a_registered_secret_in_the_path_stops_at_the_sag`、`…a_base64_secret_in_the_path_stops`）。inspector が単独でも同じ要求を拒むことも確かめている。

## 4. approval_epoch（指示の 6）

**今のまま。** つなぎの部品では、仮に `owner_epoch` と同じ値にしている（`Chain.approval_epoch`、GAP-13）。証人の `GENERATION_FLOOR` に `approval_epoch` を足すか、`owner_epoch` と同じ物とするかは、**3A を始める時に決める。** この単位では部品も記録の形も変えていない。

## 5. G11 の通しの試験の直し

### 5.1 つなぎの部品から外したもの

| 外したもの | 代わりに決める部品 |
|---|---|
| stage `BUDGET`（月の止め・割り当ての残り・月の違いを見る） | 台帳の `hold_call`。stage は `HOLD`、理由は台帳の理由 |
| `FakeP3` の横の表（Receipt の id → 要求の hash）、`NOT_CHECKED`・`RECEIPT_FOR_ANOTHER_REQUEST` | 関門（Receipt の hash と宛先） |
| `FakeP3` での wire の組み立て | 関門 |
| `usage_correction` と `OVER_MONTH_CAP_AFTER_RESTORE` | 台帳の `USAGE_FLOOR`。理由は台帳の `OVER_MONTH_CAP` |
| SAG に本文だけ見せる | head も見せる |

足したもの：ALLOCATE が拒まれたら `allocation_refused` を呼ぶ。押さえは Permit の前（承認を使う前）に取り、何も出なかった時（Permit の拒み、inspector の拒み、関門が出さなかった、open の確定の失敗）は `CHARGE` で戻す。

鎖の順：`MONTH` → `BUILD` → `SAG` → `APPROVAL` → `EGRESS` →（記録）→ **`HOLD`** → `PERMIT` → `INSPECT` → `GATE`。

### 5.2 書き換えた試験（`test_g11_chain.py`、46 本のまま）

| G11 の試験 | 今 | 理由 |
|---|---|---|
| `test_gap_the_gate_alone_sends_any_bytes_for_a_valid_receipt` | `test_closed_the_gate_alone_sends_only_the_request_and_destination_of_its_receipt` | G11 は「関門は何でも送る」を固めていた。今は逆：別の本文・別の宛先・生の bytes を拒み、Receipt の要求だけを 1 回送る |
| `test_gap_the_ledger_alone_takes_a_call_of_a_stopped_month` | `test_closed_the_ledger_alone_refuses_the_hold_of_a_stopped_month` | 台帳が押さえを拒む。`CHARGE` が書けることは残した |
| `test_gap_the_ledger_alone_forgets_what_the_restore_gate_corrected` | `test_closed_the_ledger_alone_keeps_what_the_restore_gate_corrected` | 保存した記録だけから作った台帳が 85 を数え、275 の封筒を拒む。同じ直しは二重にならない |
| `test_s7_a_registered_secret_in_the_path_stops_at_the_inspector` | `…_stops_at_the_sag` | `INSPECT`（承認は使用済み）→ `SAG`（承認は未使用） |
| 場面 2・3・6 の `("BUDGET", …)` | `("HOLD", …)` | 決めるのが台帳になった。理由の名前も台帳の物：`NO_ALLOCATION`→`UNKNOWN_ALLOCATION`、解放済みは `ALLOCATION_RELEASED`、12 月の Run を 1 月に呼ぶと `HOLD_MONTH_MISMATCH`（前は `MONTH_STOPPED`。台帳は月の違いを先に見る） |
| 場面 3：拒まれた Run の binding は `BOUND` | `VOID`。新しい承認で結び直して送れる所まで足した | #19 |
| 場面 1・4：台帳の記録の並び | `CALL_HOLD` が入る。確定の失敗は `CALL_HOLD`→`CHARGE`（戻し） | 押さえが記録になった |
| 場面 6：復元の後に 275 の封筒を開く | 275 は `OVER_MONTH_CAP`、215 は開く。月は 85 から数える | 直しが台帳に入ったので、封筒の検査にも効く |

残した `test_gap_` は 2 本（#22、#2・#3）。直していない口なので、そのまま。

### 5.3 既存の試験で変えた期待

| 試験 | 変えた所 | 理由 |
|---|---|---|
| `test_g06_send_gate.py`・`test_g06c_p121_fixes.py`・`test_g06d_q09_fixes.py`・`test_g09_revocation.py`・`test_g09_restore_gate.py`・`test_g10_p131_revocation.py` | 関門の呼び方だけ：`send(id, 宛先, bytes)` → `send(id, 封の要求)`、Receipt に hash と宛先、`SendGate` に登録と鍵 | 口の形が変わった。期待（状態・理由・送られた bytes）は変えていない |
| `test_g07_ledger_admin.py` の停止中に通す記録の試験 | 3 つ → 4 つ（`USAGE_FLOOR` を足した）。名前も `…the_safe_side_records` に | 9 章の 4 |
| `test_g08_sag_checks.py` の helper | 要求の記録の本文に、きれいな head を付ける | head の無い要求の記録は拒むようにしたため |

試験を消したり skip したりはしていない。

## 6. 残りの足りない口（直していない）

G11 の一覧から、直した #5・#7・#9・#19 を除いた物。番号は G11 のまま。

| # | 種類 | 足りないこと |
|---|---|---|
| 4（残り） | 部品 | EgressCheck → inspector → 関門 を順に呼ぶ **1 つの入口**は無い。関門は「Receipt の要求と宛先だけを送る」を自分で守るが、EgressCheck と inspector を通したかは見ない（Receipt を出す側の務め） |
| 6（残り） | 引数 | 承認の期限（壁時計）を関門の単調な時計に直すのも、call の期限を Receipt に入れるのも呼び手 |
| 1 | 名前 | ExactApproval と SealedRequest の `action_hash` が何を覆うかの定義が無い |
| 2 | 型 | hash の形が 2 つ（`sha256:<hex>` と素の 64 字） |
| 3 | 型 | ラベルの enum が 2 つ（値は同じ） |
| 8 | 型・名前 | 関門の `Ack` は PEP の id を持たず `Evidence` と別の型。Permit の scope の名前も未定 |
| 10 | 部品 | 台帳の状態から証人の `CostCheckpointBody`・`MonthTotal` を作る関数が無い。月の一覧も無い（`USAGE_FLOOR` だけがある月は、つなぎの部品の一覧に出ない） |
| 11 | 部品 | 復元した台帳を `RestoredLedger` として見せる adapter が無い |
| 12 | 部品 | P1 側の証人の先頭の印の置き場 |
| 13 | 引数 | `approval_epoch` が証人の floor に無い（4 章。3A を始める時に決める） |
| 14 | 型 | `allocation_for` は body を返すが、`SpendLedger.allocate` は field を取る |
| 15 | 引数 | `CHARGE` は割り当ての累計。call ごとの額を累計にするのも、call ごとの押さえを覚えるのも呼び手 |
| 16 | 順序 | `RevocationBook.record` が中で世代を上げる。証人の floor を先に書くには、呼び手が次の値を自分で作る |
| 17 | 部品 | 復元の決定を当てはめる部品が無い（`USAGE_FLOOR` を書くのも、今はつなぎの部品） |
| 18 | 型 | id の形が 2 つ（A は型付き、pre-3a は素の文字列） |
| 20 | 部品 | ExactApproval の使用の回数と失効は A の trusted ledger にあり、この鎖には無い |
| 21 | 順序 | inspector は `PERMIT_CONSUMED` の後（設計どおり）。inspector が拒むと承認の 1 回は使われた後。path の秘密については SAG が先に止めるようになった |
| 22 | 順序 | 失効が RECORDED の間、別の scope の Permit は新しい世代で出るが、PEP はまだ前の世代（関門が拒む。安全側） |
| — | 部品 | 秘密の登録が 2 か所（SAG と inspector。鍵も別） |
| — | 部品 | `BindingBook`・`RevocationBook` は記憶の中だけ（無効にした binding・使用済みの run id も、落ちると消える） |
| — | 順序 | 台帳と証人のどちらを先に書くか、片方だけ書けた時にどうするか |
| — | 部品 | 送信の Lease と、関門の `stop`・`resume` を誰が呼ぶか |

G12 で新しく分かった、呼び手の務め（**G14 で部品にした**：押さえを取る順・id・戻しは送信の入口 `SendEntrance` の物。残る務めは `G14_SEND_ENTRANCE.md` の 8 章）：

- **押さえを Permit の前に取るのは呼び手。** 台帳は頼まれた押さえを拒むだけで、押さえ無しに送ることは止めない（関門は台帳を知らない）。
- **押さえの id は、復元をまたいで重ならないこと。** つなぎの部品は初め、復元の後に同じ id を出して台帳に拒まれた（衝突。安全側）。PEP の id を入れて直した。id の作り方は部品に無い。
- **何も出なかった時に押さえを戻すのは呼び手**（`CHARGE`）。戻し忘れは、使える額が減る側（安全側）。

復元の後の決まり（G13 で足した。点検 P135 #1。くわしくは `G13_P135_FIXES.md` の 3.1）：

- **復元の前に出した物は、復元の後は使えない。** 復元した台帳で解放されていない割り当ては封じられ（`ALLOCATION_SEAL`）、全額を使用済み（不明）として数え、新しい押さえを受けない。古い Run は新しい call を出せない（binding が生きていない）。復元の前の ExactApproval は、使用済みかどうかに関わらず通らない（owner の世代に結んである）。復元の前の Receipt は、新しい失効の世代で無効になる。**続けるには、新しい承認・新しい計画・新しい割り当てが要る。**
- **呼び手の務め**：復元の決定を `RestoreApplication` で当てはめる（台帳は、自分が復元された物かどうかを知らない）。その前に、復元した承認を `BindingBook` に入れ、新しい世代の floor を証人に書く。何かを始める・使う・送る前に `check` を呼ぶ。call の前に `BindingBook.check_call` を呼ぶ。ExactApproval は `epoch_bound_action` の値で署名し、同じ値で照らす。P1 より長生きした PEP を `apply` に渡す。
- **押さえの id は 1 回の call だけの物。** その割り当てに `CHARGE`・`RELEASE`・封が書かれた後は、同じ id の `hold_call` は `HOLD_SETTLED` で拒まれる（G13、P135 #3）。新しい id で取り直す。

## 7. 入れていないもの

G11 の 7 章のまま（月をまたぐ押さえ、印の file、`assess_restore`、`live_smoke`、thread の場面など）。加えて：

- `CALL_HOLD` と、月をまたぐ押さえ（`HOLD_NEXT_MONTH`）の合わせ方。月が違えば `HOLD_MONTH_MISMATCH` で拒むだけ。
- 古い形の印（`floors` の無い checkpoint の body）は、field が合わないので `CHECKPOINT_FORM` で拒まれる（code から読んだ。その試験は足していない）。印の版の番号は上げていない。【G13：試験を足した。G13 で印に `call_holds` と `sealed` も増え、それらの無い印も同じく拒まれる】

## 8. 結果

### 8.1 commit（`dev/pre-3a`）

| commit | 中身 |
|---|---|
| `880b7ff` | 直しと試験 |
| `f62b445` | 試験 1 つ（変異 G7 が生き残ったため足した。8.4） |
| （この文書） | 文書だけ |

### 8.2 赤（直す前の木 `7024515`）

`test_g12_gaps.py` は、新しい名前（`CallHold`・`UsageFloor`・`request_head`）が無いので、そのままでは import の誤りになる。足りない名前だけを仮に置いた写しで走らせた：**49 failed、1 passed（UID 1000・UID 0 とも）**。通った 1 本は、前からの働き（拒まれていない計画は別の承認に入れられない）を固める試験。

### 8.3 緑（`tests/unit` の pre-3a の試験、`-k "g0 or g1"`）

`880b7ff` の中身で、UID 1000・UID 0 とも **1904 passed**、SigIgn `…1000`。うち `test_g12_gaps.py` 50 本、`test_g11_chain.py` 46 本。8.4 で足した 3 本を入れた木（`test_g12_gaps.py` 53 本）は、8.5 の回帰で確かめた。

### 8.4 変異（変えた所だけ、両 UID）

45 個：関門 8、押さえ 8、管理用の通信 3、下限 10、binding 6、SAG 10。走らせる試験は `test_g12_gaps.py` と `test_g11_chain.py`（管理用の通信の 2 つは `test_g07_ledger_admin.py` も）。

- 1 回目（`880b7ff`）：44 検出、**1 生き残り**（G7：関門が `Credential` でない物を受ける）。試験が無かった。
- 試験を足した（`test_the_gate_takes_a_credential_object_only`、3 通り。変異 G7 の木で 3 failed を確かめた）。
- 2 回目（`f62b445`）：**45／45 検出（UID 0・UID 1000 とも）**、SigIgn `…1000`。

### 8.5 回帰（git clone の中、両 UID、SIGINT・SIGHUP の wrapper 経由）

木は `f62b445`（clone の HEAD を記録）。`tests` 全体を 1 回ずつ。

| UID | 結果 | rc | SigIgn |
|---|---|---|---|
| 1000（clone の持ち主 ubuntu） | **8161 passed**、141 deselected、失敗 0（606 秒） | 0 | `0000000001001000` |
| 0（clone の持ち主 root） | **8161 passed**、141 deselected、失敗 0（610 秒） | 0 | `0000000001001000` |

wrapper の記録：`SigIgn before …1001 after …1000`（SIGHUP を既定に戻した）。G11 の終わりは 8108。差の 53 は `test_g12_gaps.py`。走りの後の `/tmp` は 1777。

### 8.6 静的な検査・守るもの

`f62b445` の木で：

- `ruff check`：All checks passed。`ruff format --check`：468 files already formatted。
- `mypy`：no issues found in 468 source files。
- `lint-imports`（`PYTHONPATH=src`）：14 kept、0 broken。
- `secret_scan`：`--mode index`（commit の前）・`--mode commit`（後）とも rc 0。
- 守るクラス・名前（`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation`）：11 か所とも `7024515` と同じ。
- 範囲：変えた `src` の 8 file は、どれも A との分かれ目（`68d2f72`）に無い（pre-3a で足した module）。`tests/support`・`tests/prototypes`・`docs/decisions`・`docs/STATUS.md` は変えていない。

## 9. 判断を仰ぐ点（読みと選び）

1. **関門が比べる hash。** 指示は「実際に出す bytes の hash」。wire の bytes には関門が入れる認証情報があり、P1 はそれを見ないので、P1 が出す Receipt に wire の hash は入れられない。そこで、C1 9.2 (1) のとおり、認証情報を入れる前の要求の、鍵つきの `request_hash` を比べ、bytes は関門が自分で組み立てる形にした（呼び手は bytes を渡せない）。このため関門は封の鍵と宛先の登録を持つ。
2. **`CALL_HOLD` を新しい記録にしたこと。** 記録の種類が 1 つ増えた。設計（E 34.3）では call ごとの予約は Journal の cost ledger の務めだが、指示のとおり台帳の働きにした。月の上限（`OVER_MONTH_CAP`）も見る。
3. **`USAGE_FLOOR` の数え方。** 足した分は「使われたかもしれない額」として `month_total` にも数える（月の止め・再開の検査に効く）。印の body に `floors` が増えた（形の変更。版は 1 のまま）。
4. **停止中に `USAGE_FLOOR` を通すこと。** 復元の直後は STOPPED（R5）で、直しはその間に書く必要がある。数を上げるだけの記録なので安全側と読み、G07 の「停止中に通す 3 つ」に足して 4 つにした。
5. **結び直せるのは、ALLOCATE を拒まれた計画だけ。** 期限切れ・世代の更新・復元で無効になった binding の計画は、前と同じく同じ id では入れ直せない。
6. **head の中身。** 指示は path。query と header も入れた（判断点 6 の文のとおり）。method も先頭の行に入る。
7. **拒まれた要求は Receipt を使う。** 合わない要求を出した Receipt は `NOT_DISPATCHED` になり、正しい要求でも使えない（試しを許さない側）。

## 10. 限界

- すべて Fake。実の通信・実の file・実の時計は使っていない。費用 $0。CI・PR・実のモデル・有料の API は使っていない。
- 独立の点検ではない。変異は自分で選んだ 45 個で、変えた所だけ。
- EgressCheck と inspector を通さずに Receipt を出せば、関門はその要求を送る（6 章 #4 の残り）。
- 押さえを取らずに送ることは、部品では止まらない（6 章）。
- `BindingBook` は記憶の中だけなので、`VOID` と使用済みの run id は落ちると消える。
- **`USAGE_FLOOR` の証人は、台帳では確かめない**（G13 で書き足した。点検 P135 #5）。記録は証人の seq と hash を名指すが、台帳は証人を読まないので、その記録が本当に証人にあるかは見ない。`USAGE_FLOOR` は月の数えを上げるだけ（下げない）なので、偽の値を書いても使える額は増えない：害は無い。G13 の `ALLOCATION_SEAL` も同じ（数えを上げ、割り当てを閉じるだけ）。
- **復元の後**（G13 で書き足した）：復元の前の割り当て・承認・Receipt・Run は使えない（6 章の「復元の後の決まり」）。これは部品（`RestoreApplication`・`SpendLedger.apply_restore`・`BindingBook.check_call`・`epoch_bound_action`）を呼び手が使った時に成り立つ。呼ばなければ成り立たない。
- 受け取っていない元の文書：Phase 0 の最初の報告の全文は受け取っていない（AGENTS.md 8）。この単位は G11 の文書と code を元にした。
