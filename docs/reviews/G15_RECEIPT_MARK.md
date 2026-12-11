# G15：P1 が印を付けた Receipt と、復元の後の台帳（pre-3a）

状態：**DRAFT**（⑤ dev が書いた。独立の点検はまだ）

## 1. 要約

G14 の「いちばん大きい残る務め」（G14 の 8 章の 1 と 2）を閉じる単位。`dev/pre-3a` の `52b40de` から。

- **Receipt の印（指示の 1）は作れた。** P1 の `SendEntrance` が、押さえ・承認・SAG・EgressCheck が済んだ call についてだけ、Receipt に印（MAC）を付ける。P3 の戸口 `PepEntrance.send` は印を確かめ、合わなければ送らない。一度きりの番号の使い回し、別の PEP 向け・別の台帳向けの Receipt、古い世代の Receipt を拒む。PEP の口を直接持つ呼び手が、形の合った Receipt を自分で作って出しても送れない（指示の 4）。
- **鍵（指示の 2）は口だけ。** 試験用の HMAC。鍵は入口と戸口を組み立てる時に渡す。code にも記録にも書いていない。**実の鍵の置き場と方式はオーナーの判断（0.2-2）の後。** HMAC では P1 と P3 が同じ鍵を持つので、P3 も印を作れる。この限界は 5 章に書いた。口の形は、非対称の署名に替えられる形にしてある。
- **台帳（指示の 3）は、途中まで。** 台帳は、記録だけからは「自分が復元された物か」を知れない（6.1）。そこで、**P1 の始まりが台帳の取っ手に「再起動の後だ」と告げる形**にした：告げられた取っ手は、`RESTORE_APPLIED` の記録を自分で書き終えるまで、`ALLOCATE`・`CALL_HOLD`・`HOLD_NEXT_MONTH` を拒む。入口を通らずに台帳を直接呼んでも、復元の直後は押さえが取れない。**告げられなかった取っ手は、今までどおり押さえを出す**（限界。試験で固定した）。告げなくても拒む形（自動の形）は、古い試験を 5 つの file で 16 本変えることになるので、作らずに止めた（6.3、判断を仰ぐ点の 1）。
- Phase 2 までの既存の src と型は変えていない。変えた src は pre-3a で足した module だけ（2 章）。

## 2. 変えたもの

| file | 中身 |
|---|---|
| `src/agent_core/runtime/send_entrance.py` | 印の byte の形（`RECEIPT_FIELDS`・`receipt_message`）、署名の口 `ReceiptSigner`、試験用の `HmacReceiptSigner`。`SendEntrance` は `receipt_signer` を必ず受け取り、Permit の段（`_permit`）で Receipt に印を付ける。開く時の決まりを 3 つ足した（`LEDGER_AFTER_RESTART`・`LEDGER_NOT_AFTER_RESTART`・`LEDGER_ID_REQUIRED`） |
| `src/agent_core_egress/entry.py` | 同じ byte の形の写し、検証の口 `ReceiptVerifier`、試験用の `HmacReceiptVerifier`（署名の method は無い）。`PepEntrance` は `receipt_verifier`・`ledger_id`・`owner_epoch` を受け取り、`send` が印・宛先・番号を確かめる。`owner_epoch`・`raise_owner_epoch` を足した |
| `src/agent_core/spend/types.py` | 新しい記録 `AppliedRestore`（`RESTORE_APPLIED`）。冪等の key は `restore_applied:<witness_seq>` |
| `src/agent_core/spend/state.py` | `RESTORE_APPLIED` の決まり：どの割り当ても「戻した」か「封じた」時だけ受ける（`RESTORE_NOT_COMPLETE`）。額は動かさない |
| `src/agent_core/spend/ledger.py` | `SpendLedger(..., after_restart=False)`。`after_restart=True` の取っ手は、`apply_restore` が終わるまで `allocate`・`hold_call`・`hold_next_month` を `RESTORE_NOT_APPLIED` で拒む。`apply_restore` は最後に `RESTORE_APPLIED` を書く |
| `src/agent_core_egress/ledger_admin.py` | 管理の口の表（`ENTRY_KINDS`・`STOPPED_ALLOWED`）に `RESTORE_APPLIED` を足した（復元は止まっている間に当てはめるので） |
| `tests/pre3a_support/chain.py` | つなぎの部品：試験の鍵（走るたびに `secrets.token_bytes(32)`）、署名と検証を組み立てて渡す、再起動の後の取っ手に `after_restart` を告げる、`marked_receipt`（入口の外で印を付ける。試験用） |
| `tests/unit/test_g15_receipt_mark.py` | 新しい試験（10 章） |
| `tests/unit/test_g07_…`・`test_g11_…`・`test_g13_…`・`test_g14_…` | 期待を変えた所（7 章） |

P1 の package（`agent_core`）は Gateway の package（`agent_core_egress`）を import できず、逆も同じ（G05 の契約）。そのため byte の形は両方に 1 つずつ写しがある。2 つが同じであること（表と、ある Receipt の byte 列そのもの）を試験で固定した。

## 3. 印の中身

印が覆うのは Receipt の全部の欄（15 個、順は固定）：

| 欄 | 型 | 指示の言葉 |
|---|---|---|
| `receipt_id`・`permit_id`・`attempt_id` | 文字 | （関門が読む id） |
| `pep_instance_id` | 文字 | PEP の id |
| `revocation_gen` | 整数 | 失効の世代 |
| `expires_mono`・`approval_expires_mono` | 小数 | （関門が読む期限） |
| `request_hash` | 文字 | 要求の hash |
| `destination_id` | 文字 | 宛先 |
| `hold_id` | 文字 | 押さえの id（= call の id） |
| `approval_id`・`owner_epoch` | 文字・整数 | 承認の id と世代 |
| `ledger_id` | 文字 | 台帳の id |
| `nonce` | 文字 | 一度きりの番号（`secrets.token_hex(16)`） |
| `key_generation` | 整数 | 鍵の世代の番号 |

byte の形（`receipt_message`）：1 行目は `agent-core/send-receipt/v1`。続いて欄ごとに 1 行、`名前=<s|i|f>:<値>`（小数は `float.hex()` の形）、行の終わりは改行。型は厳密に見る（`bool` は整数ではない、`str` の子の型も不可）。文字は空でなく、200 字まで、印字できる字だけ（値の中に行を作れないように）。整数は 0 以上、小数は有限。欄が足りない・多い時も含め、外れれば `BAD_RECEIPT`。

印を付けるのは `SendEntrance._permit` の 1 か所だけ。そこに着くのは、押さえ（`CALL_HOLD`）、承認の 1 回目の確かめ、SAG、PEP の EgressCheck、記録が済み、取り消しの確かめ・承認の 2 回目の確かめ・使用の数え（`claim`）を通った後。それより前で止まった call には印が作られない（各段で止めて、署名の口が呼ばれないことを試験で確かめた。署名の口を使う所が 1 つであることは、源の文から確かめた）。

## 4. 戸口の順（`PepEntrance.send`）

1. EgressCheck の印（`Checked`）を取り出して捨てる（G14 と同じ。1 回きり）。
2. Receipt を自分の写しに取る。以後、呼び手の物は読まない。
3. 形（`BAD_RECEIPT`）→ 鍵の世代（`RECEIPT_KEY_GENERATION`）→ 印（`RECEIPT_NOT_AUTHENTIC`。印が無い・文字でない時も）→ 自分の PEP 向けか（`RECEIPT_OTHER_PEP`）→ 自分の台帳向けか（`RECEIPT_OTHER_LEDGER`）→ 承認の世代が戸口の世代より古くないか（`RECEIPT_STALE_EPOCH`）。
4. 一度きりの番号。印が本物で自分向けの Receipt が初めて出された時に、番号を「使った」にする。この後どこで拒まれても、番号は戻らない。2 度目は `RECEIPT_REPLAYED`。
5. `NOT_CHECKED`（1 の印が生きていない）→ 要求の型 → `RECEIPT_MISMATCH` → 資格 → EgressCheck をもう一度 → 関門（G14 と同じ）。失効の世代が古い Receipt は、今までどおり関門が `REVOKED_GEN` で拒む。

どの拒みも、送る前に終わる（`ABORTED_BEFORE_DISPATCH`、`refused_at = EGRESS`）。関門の型の `Receipt`（9 欄）をそのまま出すと `BAD_RECEIPT`。

## 5. 鍵（指示の 2）

- 今あるのは口と、試験用の HMAC-SHA-256 だけ。`HmacReceiptSigner(key, key_generation=…)` と `HmacReceiptVerifier(key, key_generation=…)`。鍵は 32 byte 以上。`repr` に鍵は出ない。
- **鍵は、入口と戸口を組み立てる時に渡す。** code にも記録にも書かない。試験では、つなぎの部品が走るたびに `secrets.token_bytes(32)` で作る。
- **鍵の出どころ・置き場・入れ替えは作っていない。** 世代は番号 1 つ（`key_generation`）で、戸口は自分の検証の口と違う番号の Receipt を拒む。入れ替えの手順（古い世代をいつまで受けるか、など）は無い。**実の鍵の置き場と方式はオーナーの判断（0.2-2）の後。**
- **HMAC の限界：P1 と P3 が同じ鍵を持つ。** だから P3（や、P3 の鍵を読める者）は、P1 を通らずに本物と区別できない印を作れる。今の形が止めるのは「鍵を持たない呼び手」（PEP の口だけを持つ code）で、「P3 自身」ではない。
- **非対称の署名に替えられる形。** P1 の口は `sign(message) -> 文字` と `key_generation`、P3 の口は `verify(message, mac) -> 真偽` と `key_generation` だけ。P1 に秘密の鍵の署名、P3 に公開の鍵の検証を入れれば、P3 は検証だけになり、新しい Receipt を作れない。入口・戸口・byte の形は変えなくてよい（`mac` は文字の欄 1 つ）。`HmacReceiptVerifier` に署名の method は無い（試験で固定）。

## 6. 台帳（指示の 3）

### 6.1 台帳だけでは知れない

復元された台帳は、**正しく署名された、古い時点の写し**。記録の鎖も署名も合っている。「これが最後に書いた物か、戻された古い物か」は、台帳の外（証人の頭）と比べて初めて分かる（G13 の復元の門がそれをする）。台帳の記録だけを見る取っ手には、復元とふつうの続きの区別が付かない。

### 6.2 作ったもの（告げる形）

- 新しい記録 `RESTORE_APPLIED`（証人の頭の `witness_seq`・`witness_hash` 付き）。`apply_restore` が最後に書く。台帳の決まり：どの割り当ても「戻した」か「封じた」時だけ受ける。封じ残しのある台帳に「当てはめた」とは書けない。額は動かさない。同じ頭に 1 回（同じ `witness_seq` で違う hash は衝突）。
- `SpendLedger(..., after_restart=True)`：P1 の始まりが「最初の起動ではない」と告げた取っ手。**`apply_restore` がこの取っ手を通って終わるまで、`ALLOCATE`・`CALL_HOLD`・`HOLD_NEXT_MONTH` を `RESTORE_NOT_APPLIED` で拒み、何も書かない。** 入口を通らずに直接呼んでも同じ。途中で失敗した当てはめでは開かない。`CHARGE`・`RELEASE`・止める記録（もう起きた事の記録）と、復元の記録そのものは止めない。
- 入口が取っ手と始まりの印を突き合わせる：最初の起動の印に `after_restart` の取っ手は `LEDGER_AFTER_RESTART`、復元の印に告げられていない取っ手は `LEDGER_NOT_AFTER_RESTART`。つなぎの部品が告げ忘れれば、入口は開かない。

指示は `CALL_HOLD`・`ALLOCATE` の 2 つ。`HOLD_NEXT_MONTH` も新しい押さえなので、同じに拒む形にした（厳しい側。判断を仰ぐ点の 2）。

### 6.3 作らなかったもの（自動の形）と、どこまでできたか

「告げられなくても、記録を見つけた取っ手は `RESTORE_APPLIED` まで拒む」形を、一度入れて測った。**pre-3a の試験が 25 本落ち、うち 16 本は G15 より前の 5 つの file**（G02 の 2 人の書き手 1、G06b 1、G06d 4、G06e 6、G07 4）。どれも「記録のある store に新しい取っ手を作って続きを書く」試験（ふつうの再起動、2 つの取っ手）。この形にすると、ふつうの再起動もすべて復元の門と `apply_restore` を通ることになり、台帳の使い方が大きく変わる。指示の「止めて相談：3 が台帳の形を大きく変える時」に当たると判断し、**入れずに戻した**（木に残っていない）。

**どこまでできたか：**

- できた：復元だと告げられた取っ手は、入口の外から直接呼ばれても、当てはめが済むまで押さえも割り当ても出さない。当てはめが済んだことは台帳の記録（`RESTORE_APPLIED`）に残る。
- できていない：**告げられなかった取っ手**（組み立てが `after_restart` を渡し忘れた、または悪意のある code が自分で `SpendLedger` を作った）は、復元された store の上でも今までどおり押さえを出す。入口は開かないが、台帳の直接の呼び出しは通る。これは試験 `test_limit_a_handle_that_was_not_told_of_the_restart_still_gives_a_hold` で固定した。
- 閉じるには、(a) 6.3 の自動の形（古い試験 16 本の期待を変える。ふつうの再起動も `RESTORE_APPLIED` を書く決まりにする）か、(b) store の側（管理の口の service）が「証人の頭と合うまで `CALL_HOLD`・`ALLOCATE` を受けない」形、のどちらか。どちらも判断が要る（9 章の 1）。

## 7. 既存の試験で変えた期待

| file | 変えた所 | 理由 |
|---|---|---|
| `test_g07_ledger_admin.py` | 止まっている間に受ける記録の表が 5 → 6 | `RESTORE_APPLIED` を足した |
| `test_g13_p135_fixes.py` | 同じ表（6 つ）。`apply_restore` の記録の列の最後に `RESTORE_APPLIED`、記録の数 +1（3 か所） | `apply_restore` が最後に 1 つ書く |
| `test_g11_chain.py` | 場面 4：同じ Receipt の 2 度目は `RECEIPT_REPLAYED`（前は関門の `RECEIPT_EXISTS`）。関門の型の Receipt は `BAD_RECEIPT`。場面 6：古い Receipt は入口の外で印を付けて作り、古い失効の世代は `REVOKED_GEN`、古い承認の世代は `RECEIPT_STALE_EPOCH` | 戸口が先に番号と世代を見る。印の無い Receipt は形で拒まれるので、世代の確かめに届かせるには印が要る |
| `test_g14_send_entrance.py` | 戸口に直接出す Receipt は印付き（`_marked`）。戸口の公開の名前 12 → 14（`owner_epoch`・`raise_owner_epoch`）。入口・戸口の組み立てに新しい引数。復元の印に告げられていない取っ手は `LEDGER_NOT_AFTER_RESTART`（前の期待 `RESTORE_NOT_APPLIED`・`RESTORE_OTHER_LEDGER` は、告げた取っ手の chain で確かめる） | 新しい決まりが先に答える |

試験を消したり、弱めたり、飛ばしたりはしていない。G11 の 7 場面と P135（G13）の 3 場面は通る。

## 8. 残る務め

1. **告げられなかった台帳の取っ手**（6.3）。
2. **実の鍵**（5 章）。置き場・方式・入れ替え。HMAC のままでは P3 が印を作れる。
3. **生き残った PEP は、復元の後の新しい承認の世代を自分では知らない。** 戸口の `raise_owner_epoch` を誰が呼ぶかは呼び手（失効の世代の `revoke` と同じ）。呼ばれなければ、古い承認の世代の Receipt は世代では拒まれない（古い失効の世代・番号・期限では拒まれる）。
4. **番号の覚えは PEP の instance の命の間だけ、記憶の中。** 捨てない（増え続ける）。PEP が作り直されれば `pep_instance_id` が変わるので、前の Receipt は `RECEIPT_OTHER_PEP`。
5. **印が言うのは「P1 の入口がこの段を通した」まで。** 押さえが今も立っているか、承認が今も生きているかを、P3 は台帳に聞いていない（期限と世代で見るだけ）。
6. G14 の 8 章の 3〜9（印は Python の決まりごと、Lease、入口の設定、記憶の中だけの表 など）はそのまま。

## 9. 判断を仰ぐ点（読みと選び）

1. **台帳の自動の形を入れるか**（6.3）。入れるなら、ふつうの再起動の決まり（毎回 `RESTORE_APPLIED` を書く、など）と、古い試験 16 本の期待の変更が要る。
2. **`HOLD_NEXT_MONTH` も拒む**（指示は 2 つ。厳しい側に足した）。
3. **番号は、本物の Receipt が初めて出された時に使われる。** その後どこで拒まれても戻らない（P1 はその call の押さえを戻すので、同じ Receipt が後で通ってはいけない）。印が合わない Receipt は番号を使わない（鍵を持たない者が P1 の番号を先に潰せないように）。
4. **Receipt の欄を全部、印に入れた**（指示の 8 つに加えて、id・期限・鍵の世代）。関門が読む欄を 1 つでも外すと、そこを書き換えられる。
5. **戸口が承認の世代の下限を持つ**（`owner_epoch`、`raise_owner_epoch`）。「古い世代の Receipt を拒む」を、失効の世代（関門）と承認の世代（戸口）の両方で読んだ。
6. **入口は、id の無い台帳では開かない**（`LEDGER_ID_REQUIRED`）。印に台帳の id を入れるため。
7. **管理の口は、止まっている間も `RESTORE_APPLIED` を受ける**（復元は止まっている間に当てはめる。額は動かない）。
8. **`apply_restore` は、告げられていない取っ手でも `RESTORE_APPLIED` を書く**（記録の形を 1 つにするため）。

## 10. 試験（指示の 4）

`tests/unit/test_g15_receipt_mark.py`（69 本、引数付きを含む）：

- **byte の形**：P1 と P3 の表が同じ。ある Receipt の byte 列そのもの。欄を 1 つ変えると byte が変わる。型・空・改行・長さ・負・nan・欄の過不足は `BAD_RECEIPT`（両方の写しで）。
- **署名と検証の口**：往復、違う鍵、書き換え、短い鍵、世代の型、`repr` に鍵が出ない、検証の側に `sign` が無い。
- **P1 が渡す Receipt**：押さえの id・承認の id・世代・台帳・PEP・失効の世代・番号（32 桁、call ごとに違う）・鍵の世代が入り、印が合う。**Permit より前で止まる call（BINDING・BUILD・SAG・APPROVAL・HOLD・EGRESS・PERMIT・使用済み）では署名の口が呼ばれない。** 署名の口を使うのは `_permit` だけ（源から）。
- **PEP の口を直接持つ呼び手**：関門の型だけ・印なし・空の印・0 の印・文字でない印・別の call の印・違う鍵の印・欄を 1 つ足した物 → 送れない。本物の印の欄を 1 つ書き換える（14 欄それぞれ。宛先・hash を含む）→ 送れない。鍵の世代違い、別の PEP、別の台帳、古い承認の世代、古い失効の世代 → 送れない。番号の使い回し（拒まれた後・送った後・別の id で）→ 送れない。読むたびに値が変わる物を出しても、関門に渡るのは確かめた写し。
- **入口と PEP の鍵が違う**：送れず、押さえは戻る。
- **台帳**：告げられた取っ手が 3 つを拒み何も書かない／当てはめの後に開く／同じ頭に 1 回／違う hash は衝突／封じ残しがあれば記録を受けない／途中で失敗すれば閉じたまま／checkpoint と管理の口（止まっている間）を通る／告げられていない取っ手は今までどおり。
- **復元した P1**：当てはめの前の直接の `hold_call`・`allocate` は拒まれる。止まった復元でも拒まれる。当てはめの後、記録の最後は `RESTORE_APPLIED`。**限界の固定**：告げられなかった取っ手は押さえを出す。

G11 の 7 場面（`test_g11_chain.py`）と P135 の 3 場面（`test_g13_p135_fixes.py`）は、7 章の期待の変更のうえで通る。

## 11. 結果

（回帰が終わった後に書く）

## 12. 限界

- 全部 Fake の上の試験（証人・transport・時計・PEP の登録）。実の通信、実の鍵、実の process の境は試していない。
- HMAC は試験用。P3 が同じ鍵を持つ（5 章）。鍵が漏れた時の扱い、入れ替えは無い。
- 台帳の決まりは「告げられた取っ手」に限る（6.3）。
- 番号の覚えは記憶の中だけで、捨てない（8 章の 4）。
- 2 つの package にある byte の形の写しは、試験が同じに保つ（code の上で 1 つにはできない。import の契約のため）。
- 独立の点検はまだ。
