# G21：復元の残りの判定（R1・R9・R12・`envelope_state`）

状態：**DRAFT**（P138 の点検を受け、G22 で直した。10 章）。枝 `dev/pre-3a`、`be92282` から。元は G21 の指示（G11-plan の案 C）。G01 の計画、E 21.3・21.4、G09 の文書は、この木の `docs/` にある版を読んだ。G11-plan の文書そのものは受け取っていない。

## 1. 要約

- **R1**：証人の `COST_CHECKPOINT` に、台帳の記録 1..`ledger_seq` の Merkle の根（`ledger_root`）を入れた。復元の時、backup の記録から作った根が証人の根と合わなければ止める（`LEDGER_ROOT_MISMATCH`）。根は証人の記録と一緒に `WitnessSigner` の口で署名される（今は試験用の HMAC）。
- **R9**：復元の時、結果の分からない送信をすべて台帳の新しい記録 `OUTCOME_UNKNOWN` に残す。最大額で数え（数は下げない）、自動では送り直さない。
- **R12**：復元の後、台帳は RECOVERING で始まる。オーナーの署名つきの新しい記録 `RESTORE_RESUME`（`MONTH_RESUME` と同じ強さ）までは `ALLOCATE`・`CALL_HOLD`・`HOLD_NEXT_MONTH` を拒む（`RECOVERING`）。`RestoreApplication.owner_resume` もその記録が台帳に無ければ拒む。止まる前の Run は再実行しない。
- **`envelope_state`**：`COST_CHECKPOINT` に各封筒の状態（OPEN／CLOSED）を入れ、復元の時に照らす。G09 で入れなかった理由は「要らない」で、害ではなかった。入れて害が無いと判断した（5 章）。
- G11 の通しの試験に、復元 → RECOVERING → オーナーの再開 → 新しい承認で再び送れる、の場面を足した。
- 変えた src は、すべて pre-3a で足した module（8 個）。Phase 2 までの src と型、守る部品・`c6_foundation`・`e6_c6.py` は変えていない。止めて相談する場面は出なかった（理由は 3 章・5 章）。

## 2. 指示の「最初に」：`be92282` の木でどこまであったか

| 項目 | E 21.3／21.4 の定め | `be92282` で | G21 で |
|---|---|---|---|
| R1 | バックアップの整合性：目録の署名、Merkle の根、Journal の連鎖 | 無い。証人の checkpoint は台帳の先頭の hash だけ。復元の門は checkpoint の seq の hash だけを照らす（`LEDGER_FORKED`）。`LedgerRecords` は seq の順だけを見て、記録どうしの連鎖は見ない。だから門だけで見ると、checkpoint の間の記録が変わっても気づかない | Merkle の根を足した（4.1）。目録の署名・Journal の連鎖は範囲の外（8 章） |
| R9 | CONSUMED／ACTIVE／UNKNOWN の Attempt は OUTCOME_UNKNOWN にして照合 | 一部。`apply_restore` は解放の無い割り当てを封じて全額で数える（G13）。けれど一つ一つの送信を「不明」と記録しない。次の月の押さえは同じ key で頼み直すと「送ってよい」と答える | 記録と送り直しの拒否を足した（4.2） |
| R12 | 復元した Run は RECOVERING。自動で再実行しない。オーナーが新しい Run で始める | 一部。`RestoreApplication` は `STOPPED` で始まるが、`owner_resume()` は署名の無いメモリの中の印。台帳そのものは `RESTORE_APPLIED` の後すぐ新しい割り当てを受ける | 台帳に RECOVERING と署名つきの再開を足した（4.3） |
| `envelope_state` | 21.4 の証人の記録：環境ごとの封筒の状態、変更のたびに | 無い（G09 で入れないと決めた） | checkpoint に入れた（4.4、5 章） |

## 3. R9 の「送り始めた」の決め方（止めて相談の要否）

指示の定義は「押さえがあり CHARGE も RELEASE も無いもの」と「送り始めて答えの無いもの」。

- この木では、送る前に必ず押さえを書く（`CALL_HOLD`、次の月は `HOLD_NEXT_MONTH`。G06d の 4）。だから「送り始めた」送信は、必ず「押さえがあり、まだ終わっていない」か、「答えが無くて `CHARGE` の `pending_unknown` に残った」かのどちらかになる。
- 復元した台帳だけからは、押さえを書いた後に実際に送ったかどうかは分からない。分からない物は全部「不明」にする（安全の側）。
- 結果として、不明にする集合は一通りしかない：終わっていない `CALL_HOLD`、清算の無い次の月の押さえ、最後の `CHARGE` に `pending_unknown` が残る割り当て（`SpendLedgerState.open_sends`）。
- 2 通り目として考えられるのは「送信の記録（P3 の request の記録など）で、送っていないと分かる押さえを不明から外す」形だが、指示の定義（押さえがあれば不明）と食い違い、安全も弱くなるので採らない。安全の強さの違う 2 通りから選ぶ場面ではないので、止めずに進めた。
- 補足：台帳が「送っていない」と示せる押さえ（月の停止の間に書いた次の月の押さえ、`unsent`）も不明に入る。指示の定義どおり、数は今までどおり全額で、`settle_unsent_hold`（0 で清算）は今までどおり `HOLD_MAY_HAVE_BEEN_SENT` か、不明の決まり（下げない）で拒まれる。これを 0 に戻せるようにするかは 9 章の判断点 2。

## 4. 作った物

### 4.1 R1：Merkle の根

- `spend.chain.merkle_root(hashes)`：記録の hash（`entry_hash`）を seq の順に並べた RFC 6962（2.1）の木。葉は `SHA-256(0x00 || hash)`、節は `SHA-256(0x01 || 左 || 右)`、左は n より小さい最大の 2 の冪。記録が無ければ `SHA-256()`。記録の hash の形でない物は `ValueError("RECORD_HASH")`。
- `SpendLedgerState.ledger_root()`：記録 1..head の根。
- `CostCheckpointBody.ledger_root`（任意）。`WitnessWriter.checkpoint` が必ず入れる。
- 署名の口：根は証人の記録の本文に入り、記録ごと `WitnessSigner.sign` で署名される。鍵の決定（0.2-2）の前なので、今は試験用の HMAC（`HmacWitnessSigner`）。鍵が決まれば、`WitnessSigner`／`WitnessVerifier` の実装を差し替えるだけで、根の作り方と照らし方は変わらない。
- 署名される bytes：`witness_message` は `None` の欄を出さない（`exclude_none`）。根と封筒の状態の無い checkpoint は G21 の前と同じ bytes に署名する（試験で固定）。
- 復元の門：
  - 証人の一貫性（`_holds_together`）：一度根を持った証人が、後の checkpoint で根を落とせば `WITNESS_INVALID`。同じ `ledger_seq` に違う根があれば `WITNESS_INVALID`。
  - 照らし：復元した台帳が届くすべての根の seq について、`hash_at(1..seq)` から作った根が証人の根と同じでなければ `LEDGER_ROOT_MISMATCH`。今までの `LEDGER_FORKED`（checkpoint の seq の hash）はそのまま。
  - 根の無い checkpoint だけの証人（G21 の前の記録）は今までどおりに扱う（根の照らしは無い）。

### 4.2 R9：結果の分からない送信

- 台帳の新しい記録 `OUTCOME_UNKNOWN`（`subject`：`CALL_HOLD`／`NEXT_MONTH_HOLD`／`CHARGE_PENDING`、`ref_id`：押さえか CHARGE の id、`alloc_id`、`amount`：最大額、`witness_seq`／`witness_hash`）。key は `outcome_unknown:<subject>:<ref_id>:<witness_seq>`。和は動かさない。
- 台帳が受けるのは、その送信がまだ開いていて、記録の値が台帳と同じ時だけ（違えば `OUTCOME_UNKNOWN_MISMATCH`）。
- `apply_restore` は、封の前に、`open_sends` のすべてを記録する（`RestoreApplied.unknown` に id を返す）。途中で失敗して走り直しても、書いた物は key で見つかり、二重にならない。
- 最大額で数える：`CALL_HOLD` は割り当ての封で全額（G13）。次の月の押さえは清算まで全額で、不明の押さえは額より下で清算できない（`HOLD_SETTLE` の `kept < amount` は `OUTCOME_UNKNOWN`）。`CHARGE_PENDING` の割り当ては封で全額（解放済みの物は pending のまま）。
- 送り直さない：同じ id の `CALL_HOLD` は `HOLD_SETTLED`（封で終わっている）。同じ key の次の月の押さえを頼み直すと、前は「送ってよい」と答えたが、今は `OUTCOME_UNKNOWN`。新しい押さえは封で `ABOVE_ALLOCATION`。
- 記録は台帳の checkpoint（G06e）を通っても残る（記録から読むので、checkpoint の形は変えていない）。

### 4.3 R12：RECOVERING とオーナーの再開

- `SpendLedgerState.recovering`：`RESTORE_APPLIED` があり、同じ witness seq の `RESTORE_RESUME` が無い時、その witness seq（複数なら最大）。台帳は、その間 `ALLOCATE`・`CALL_HOLD`・`HOLD_NEXT_MONTH` を `RECOVERING` で拒む。G22 で `ENVELOPE_OPEN` も拒むようにした（10 章）。封筒を閉じる、`CHARGE`（起きた事の記録）、`RELEASE`、清算、`OUTCOME_UNKNOWN`、停止は今までどおり。
- 台帳の新しい記録 `RESTORE_RESUME`（`ledger_id`、`witness_seq`、`applied_hash`：その `RESTORE_APPLIED` の hash、`owner_signature`）。オーナーは `chain.restore_resume_message`（専用の label）に署名する。台帳の確かめは `MONTH_RESUME` と同じ（`_check_owner` に共通化）：オーナーの検証鍵があること、台帳の id、P1 の鍵でないこと、署名。加えて、その witness seq の `RESTORE_APPLIED` があること（`NOT_RECOVERING`）、hash が合うこと（`APPLIED_MISMATCH`）。
- `SpendLedger.resume_after_restore(witness_seq=, owner_signature=)`、`SpendLedger.restore_resumed(witness_seq)`。
- `RestoreApplication.owner_resume()`：適用した台帳に `RESTORE_RESUME` が無ければ `OWNER_RESUME_NOT_RECORDED`（前は署名の無い印だけ）。`RestoreLedger` の protocol に `restore_resumed` を足した。
- 止まる前の Run を再実行しない：止まる前の割り当ては封じられ（新しい押さえ無し）、承認は R7 で無効、入口の開いた Run は 0、再開は何も送らない。同じ run id の新しい割り当ては `RUN_USED`。新しい Run はオーナーの新しい封筒と承認（新しい epoch）で始める。
- 管理の口（G07）：`ENTRY_KINDS` に 2 つを足した。`OUTCOME_UNKNOWN` は復元の記録なので停止中も受ける（`STOPPED_ALLOWED`）。`RESTORE_RESUME` はオーナーの記録で、`MONTH_RESUME` と同じく停止中は受けない。

### 4.4 `envelope_state`

- `EnvelopeMark`（`envelope_id`、`state`：OPEN／CLOSED）と `CostCheckpointBody.envelopes`（任意。id の順、重複なし）。`WitnessWriter.checkpoint` が台帳のすべての封筒の状態を入れる（`SpendLedgerState.envelope_states`）。
- 証人の一貫性：一度封筒の状態を持った証人が後で落とす、封筒を忘れる、CLOSED を OPEN に戻す、のどれも `WITNESS_INVALID`。
- 照らし：復元した台帳が届く checkpoint に載った封筒は、復元した台帳に無ければ `ENVELOPE_NOT_RESTORED`。backup の後の checkpoint にだけある封筒は止めずに報告する（`RestoreDecision.envelopes_after_backup`、報告の行 `ENVELOPE_AFTER_BACKUP`）。R7 は今までどおり、復元した封筒をすべて無効にする。
- 「封」の状態：この木の台帳の封筒は OPEN と CLOSED だけで、「封」（seal）の状態は無い（`ALLOCATION_SEAL` は割り当ての封で、封筒の物ではない）。指示の「開・閉・封」のうち、無い「封」は作っていない（9 章の判断点 3）。

## 5. `envelope_state` を入れて害が無いかの判断

G09 の理由（G09 文書 2.4 の終わり）：「R7 で復元した封筒をすべて無効にするので、封筒の巻き戻りは使われない。封筒の額は割り当て（`SPEND_ALLOCATION`）で数える。」これは「要らない」の理由で、害の理由ではない。

考えた害と結論：

| 害の候補 | 結論 |
|---|---|
| 署名される bytes が変わり、前の証人の記録が読めなくなる | 無い。欄が `None` の時は bytes に出さない（試験で固定） |
| 証人へ書く回数が増え、書けない時の停止（G18）が増える | 無い。新しい記録の種類ではなく、今の checkpoint に載せるだけ。書く回数は同じ |
| 復元の門が正しい復元まで止める | 無い。止めるのは、証人が自分と食い違う時と、backup の届く所の封筒が復元に無い時だけ。backup の後に開いた封筒は止めずに報告 |
| R7（全部無効）と食い違う | 無い。R7 はそのまま。照らしは足すだけ |
| 封筒の数だけ checkpoint が大きくなる | 小さい。P1 は単一のオーナーで、封筒は月と環境ごと。上限は置いていない（8 章） |

害が無いので入れた。止めて相談の場面ではない。

## 6. 試験

- 新しい試験 `tests/unit/test_g21_restore_rest.py`（30 関数、35 件。うち 7 関数・2 件の値は変異の後に足した）と、G11 の通しの場面 1 件（`test_s6_after_a_restore_p1_recovers_until_the_owner_signs_and_a_new_approval_sends`）。
- 赤（`be92282` に試験だけを入れた写し、両 UID、その時の新しい試験 26 件と G11 の通し 48 件）：26 failed, 48 passed。新しい試験の 25 件と G11 の新しい場面 1 件が赤。赤にならない 1 件（`test_r1_the_gate_checks_every_root_the_restored_ledger_reaches`：backup の最後の記録を変えると止まる）は今の木でも `LEDGER_FORKED` で成り立つ守り。記録 `red/`。
- 直した後：新しい試験と G11 の通し 74 passed。pre-3a の試験（`-k 'g0 or g1 or g2'`）2357 passed。
- 期待を変えた既存の試験（すべて「復元の後は RECOVERING」と「再開は台帳の記録が要る」による。各所に `G21 changed` の注を書いた）：
  - `test_g07_ledger_admin.py`・`test_g13_p135_fixes.py`：停止中に受ける記録の一覧に `OUTCOME_UNKNOWN`。
  - `test_g13_p135_fixes.py`：偽の台帳に `restore_resumed`、再開の前に台帳の記録、封の後の決まりの前にオーナーの再開。
  - `test_g14_send_entrance.py`：再開の前に `OWNER_RESUME_NOT_RECORDED`、記録の後に再開。
  - `test_g15_receipt_mark.py`：`RESTORE_APPLIED` の後の割り当ては `RECOVERING`、再開の後に今までの決まり。
  - `test_g16_p136_fixes.py`：封の後の決まりの前にオーナーの再開、偽の台帳に `restore_resumed`。
  - 試験の部品 `tests/pre3a_support/chain.py`：`owner_resumes_after_restore` がオーナーの署名で `RESTORE_RESUME` を書いてから部品の再開を呼ぶ。`owner_resumes_restore` を足した。
- 変異（変えた所だけ、両 UID、試験は G21 の試験と、変えた所に関わる既存の試験 12 本）：70 個。1 回目で 57 個を殺し、13 個が残った。残った物に向けて試験を 7 件足し（記録の hash の前後に余りのある形、再開の署名文の bytes、新しい記録の key、二つの復元の RECOVERING、最後の CHARGE と清算済みの押さえ、状態の側の再開の確かめ、checkpoint の間の根と台帳の先頭の根）、2 回目で 12 個を殺した。残る 1 個 L04（台帳の取っ手が `RESTORE_APPLIED` を見つけない時に別の hash を使う）は等価：状態の確かめ（`_check_restore_resume`）が同じ `NOT_RECOVERING` で必ず拒む。殺した 69、等価 1、両 UID で同じ結果。記録 `mutants/`。
- 全体の回帰（既定の選び方、長い模擬・e5・e6・特権は除く）：`61cb0dd` を、走る UID の持ち物の git clone の中で 1 回、SIGINT・SIGHUP を既定に戻す wrapper 経由で、両 UID。UID 1000：8618 passed, 141 deselected, 失敗 0（rc 0）。UID 0：8618 passed, 141 deselected, 失敗 0（rc 0）。SigIgn は両方 `0000000001001000`（SIGINT・SIGHUP は無視していない）。basetemp は走りごとに専用の深いフォルダ。`/tmp` は 1777 のまま。記録 `regression/`。
- 回帰の後の変更：`test_g21_restore_rest.py` の使わない変数の名前を 1 つ変えた（ruff RUF059）だけ。その試験と G11 の通しを両 UID で走らせ直した（83 passed）。src は回帰の木と同じ。
- 文書を入れた後：文書を読む試験（`docs/` を読む `tests/unit` の 36 本）を両 UID で 1800 passed。
- 静的検査：ruff（rc 0）、ruff format（474 files、rc 0）、mypy（481 files、rc 0）、lint-imports（14 kept、0 broken）、守る定義の AST は `be92282` と同じ（11 個）、秘密の検査は各コミットの前後で rc 0。変えた src 8 個は、すべて `dev/pre-3a` の上で足された module（G02・G07・G09・G14 のコミット）。

## 7. 変えた所

src（すべて pre-3a で足した module）：`ports/witness.py`、`runtime/restore_gate.py`、`runtime/send_entrance.py`、`spend/chain.py`、`spend/ledger.py`、`spend/state.py`、`spend/types.py`、`agent_core_egress/ledger_admin.py`。

## 8. 限界

- R1 の「目録の署名」「Journal の連鎖」は作っていない。backup の目録（manifest）はこの木に無く、Journal は Phase 2 の物で pre-3a の module の外。今の根は台帳の記録だけを縛る。
- 根は checkpoint のたびに全記録から作る（O(n)）。P1 の規模では足りるが、記録が多くなれば差分で作る形に替える。
- 証人の封筒の状態は checkpoint の時の物。オーナーが封筒を開いた・閉じた直後に checkpoint の前で P1 が失われると、その変化は証人に無い。R7 で復元した封筒は全部無効になるので、使える額は増えない。
- 署名は試験用の HMAC。鍵の決定（0.2-2）の後に実の署名に替える。
- RECOVERING は台帳の決まり。送信の入口は今までどおり `RestoreApplication.check()`（`STOPPED`）で先に止める。
- （G22 で追記。P138 指 1）最後の checkpoint より後の記録は、どの根にも縛られない。P1 の鍵があれば書き換えられる（連鎖を付け直せば復元は開く）。月の floor は証人の数を下回らない。checkpoint を取る間隔は、実の鍵の決定（0.2-2）の時に見直す。P1 の鍵が無ければ、署名の確かめで拒まれる。

## 9. 判断を仰ぐ点

1. RECOVERING の間に封筒を開くことを許している（新しい承認の準備のため）。割り当てと送信は拒む。封筒を開くことも再開の後にするか。→ **G22 の答え：開けない（拒む）。起きたことの記録だけは通す。** 10 章。
2. 台帳が送っていないと示せる次の月の押さえ（`unsent`）も、指示の定義どおり不明として全額のまま。0 での清算（`settle_unsent_hold`）を、不明の記録があっても許すか。
3. 封筒の「封」の状態は、この木に無い。E 21.4 の `envelope_state` に「封」を足す必要があるか（足すなら台帳の新しい記録になる）。
4. `RESTORE_RESUME` を管理の口の停止中に受けない（`MONTH_RESUME` と同じ）。復元の後の停止の解き方と合わせて決める。→ **G22 の答え：`RESTORE_RESUME` は RECOVERING だけを解き、月の止め・`SPENDING_STOPPED`・folder の止まりは解かない。** 試験で固定した。10 章。

## 10. G22 の追記：P138 の直しと、9 章への答え

状態：**DRAFT**。`edcae31` から。元は G22 の指示と P138 の報告（`claude/p138-evidence` `4749dfa`）。

### 10.1 P138 低 1：Permit を出す段で、止まりをもう一度確かめる

- 原因（P138 の見立てのとおり）：`SendEntrance.call` は止まりを入口でだけ聞き、`_permit` は聞き直さなかった。PEP の確かめ（EgressCheck）で待つ間に、取り消しが途中で失敗して入口が止まっても、待っていた call は送られた（P138 R2–R4。別の scope の取り消しの失敗でも同じ：R6）。
- 直し：`_permit` で、Run が終わったかの確かめの次、取り消しの確かめの前に `self.stopped` を聞く（入口の止まり＝台帳の取っ手の止まり。folder の止まりも含む）。止まっていれば `("STOPPED", 理由)` を返し、押さえを返して終わる。承認の使用は数えない。止まりを取り消しより先に言うのは、入口と同じ順。
- 試験（`tests/unit/test_g22_permit_stop.py`、13 件）：
  - 台帳の書き込みの失敗（R3）、帳の記録の失敗（R4）、それぞれ同じ scope と別の scope（R6）で、待っていた call は送られない（PEP の送信 0、bytes 0）。結果は `STOPPED` と止まりの理由（`WRITE_FAILED`・`REVOCATION_NOT_RECORDED`）。押さえは返り（未確定 0）、月の数は下がらない。次の call も入口で `STOPPED`。
  - 証人の floor の失敗（R2、同じ scope と別の scope）：止まりの理由は `WITNESS_NOT_WRITTEN`。call は Permit の段で拒まれ、押さえは台帳で返るが、その後の checkpoint が書けない（証人が P1 の印の所に無い）ので、call は `WitnessWriteError` で終わる。送信は 0。
  - checkpoint の失敗（R5）：前から送られない。例外で終わる形を固定した。
  - 待つ間に台帳の取っ手が止まる、folder が止まる（別の取っ手から）：どちらも `STOPPED`、送信 0。
  - 止まりで拒んだ call は承認の使用を数えない。取り消しの成功と止まりが重なれば `STOPPED` を先に言う。
  - 対照：取り消しが成功すれば `PERMIT REVOCATION_NOT_ENFORCED`（前と同じ）。別の scope の取り消しが成功しただけなら Permit の段は通る（PEP は世代が古いので `REVOKED_GEN` で拒む。PEP の側の確かめ）。

### 10.2 9 章の 1 への答え：RECOVERING の間は封筒を開けない

- `SpendLedgerState.check` の RECOVERING の拒みに `ENVELOPE_OPEN` を足した。通すもの：起きたことの記録（`CHARGE`・`RELEASE`・`HOLD_SETTLE`・`OUTCOME_UNKNOWN`・`REVOCATION_RECORDED`、停止）と、狭めるだけの `ENVELOPE_CLOSE`。これらは RECOVERING ではなく、それぞれの決まりで判断する（封じた割り当ての `RELEASE` は前と同じく `ALLOCATION_SEALED`）。
- 試験：RECOVERING の間の `open_envelope` と状態の確かめは `RECOVERING`、何も書かない。再開の後は開ける。遅い `CHARGE`、次の月の押さえの清算、取り消しの記録、二つ目の復元は通る。
- 期待を変えた既存の試験：`test_g21_restore_rest.py` の `test_r12_after_a_restore_the_ledger_is_recovering_and_refuses_new_spending`（前は RECOVERING の間に封筒を開いていた。注 `G22 changed`）。ほかの既存の試験は変わらない（pre-3a の組 2383 件が通った）。

### 10.3 9 章の 4 への答え：`RESTORE_RESUME` は RECOVERING だけを解く

- 働きは G21 のままで変えていない（P138 で確かめ済み）。試験で形を固定した：
  - 復元の封で月が上限を超えて止まった（`MONTH_STOP`）後、オーナーの `RESTORE_RESUME` で RECOVERING は解けるが、月は止まったまま（`ALLOCATE` は `MONTH_STOPPED`）。月を解くのは `MONTH_RESUME` だけ。
  - 台帳の取っ手の止まり（`SPENDING_STOPPED`）の中でも `RESTORE_RESUME` は書ける（使う記録ではない）。RECOVERING は解け、止まりは残る（`ALLOCATE` は `SPENDING_STOPPED`）。
  - P1 の folder から開き直した後、folder が止まった中で再開しても、folder の止まりは残る（新しい Run は `SPENDING_STOPPED`）。
- 管理の口（`ledger_admin`）の停止中に `RESTORE_RESUME` を受けないことは、G21 のまま。

### 10.4 P138 指 2：復元した先頭の seq での封筒の照らし

- 試験 `test_g22_an_envelope_first_seen_at_the_backups_head_must_be_restored`：証人が封筒を初めて見たのが backup の先頭の checkpoint（seq が先頭と同じ）で、Journal にその封筒が無ければ `ENVELOPE_NOT_RESTORED` で止まる。ある時は開く。code は変えていない（正しかった）。P138 の変異 O02（`seq <= head` を `<`）はこの試験で殺される。

### 10.5 P138 指 1

- 8 章に限界として書いた。

### 10.6 試験と結果

- 赤：`edcae31` の写しに新しい試験を当てて、両 UID で 12 失敗・42 合格（`_permit` の 10 件と、RECOVERING の封筒の 2 件）。境の試験、再開の範囲の試験、R5、対照は前から通る（守りの試験）。
- 変異（変えた所と O02 だけ、両 UID、同じ結果）：14 個。1 回目で 12 個を殺した。残った P02（止まりを承認の使用を数えた後に聞く）に向けて試験を足し、2 回目で殺した。P03 は変異の作り違い（元と同じ位置に戻していた）で、取り消しの確かめの後に置く形（P03b）に作り直し、「止まりを先に言う」の試験で殺した。O02 も殺した。等価・残りは 0。
- 全体の回帰（`1f55fa9` の git clone の中、SIGINT・SIGHUP を既定に戻す wrapper 経由）：UID 1000・UID 0 とも 8637 合格、141 除外、失敗 0、rc 0。SigIgn は `0000000001001000`、`/tmp` は 1777 のまま。
- 静的検査：ruff・ruff format・mypy（482 file）・lint-imports（14 守られ、0 破れ）すべて rc 0。守る部品の定義は `edcae31` と同じ。
- 秘密の検査（index・commit）：rc 0。

### 10.7 変えた所

- src（どちらも pre-3a で足した module）：`runtime/send_entrance.py`（`_permit`）、`spend/state.py`（RECOVERING の拒みと docstring）。
- 試験：新しい `tests/unit/test_g22_permit_stop.py`。`tests/unit/test_g21_restore_rest.py` に G22 の節（6 件）と、期待を変えた 1 件。
- 文書：この文書（状態、4.3、8 章、9 章、10 章）。
- 変えていない：Phase 2 までの src と型、守る部品、`tests/support`、`tests/prototypes`（`c6_foundation` を含む）、`e6_c6.py`、`docs/decisions`、`docs/STATUS.md`。
