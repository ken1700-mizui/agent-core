# D114：最小の信頼できる起動器（W-C5、合成の範囲）と approval.py の mac

> 文書の状態：**DRAFT**（実装した agent 自身の確認。独立の審査ではない）
> 日付：2026-12-06。対象：`impl/phase-2-evaluation`（A、`5252936` から）と `dev/weekend-e6-development`（B、`3a60325` から）。
> 指示：D114（案 C の W-C5）。計画：`dev/plan-c-sg1` の `0efb10a` の W49（4.1 の L1〜L11、4.2 の OD-87、4.4、6.1 の W-C5）と W50 の 2.1.4（K-1〜K-8）。

## 0. 要約

- **作業 1（起動器）**：`tests/support/e6_launcher.py`（新しい）に、最小の信頼できる起動器 `TrustedLauncher` を作った。オーナーの許可（`Permit`）を検証して一回だけ使い、実行の主体を起動する唯一の部品で、合成でない anchor（`LauncherAnchor`）を作る唯一の経路である（L7）。
- **T17-F4（C02）を訂正した**：`formal_acceptance` は anchor の型を厳密に確かめる（`e6_trust.anchor_kind`）。受け付けるのは、合成の `OwnerAnchor`（旗が `True` のまま）と、この起動器が発行し、まだ閉じていない `LauncherAnchor` だけ。似せた型・部分クラス・旗を書き換えた anchor は、ほかの何よりも先に `FAIL`（`E6_ANCHOR_REFUSED: ...`）。凍結した B では、似せた anchor と旗を書き換えた anchor で、`REAL` の札を付けた収集の主体が **PASS・qualifying** になっていた（再現、1 章）。
- **今の振る舞いの固定**：合成の `OwnerAnchor` は、これまでどおり `UNCONFIRMED`（`E6_NO_TRUSTED_LAUNCHER`）で終わる。実の環境の入口（`test_e6_real_env`）も変わらない。
- **起動器の anchor でも、配置の分離の外では合格にしない**：起動器が発行した収集の主体そのもの（同じ値の別の物は不可）で、しかも配置（アカウント `e6-authority` と `e6-harness`）が一致するときだけ合格にできる。一致しないときは `UNCONFIRMED`（`E6_LAUNCHER_NOT_DEPLOYED`）。この container にはそのアカウントが無いので、**正式の合格はここでは得られない**（試験では配置の判定だけを差し替えて、そこまでの全部の確認が通ることを確かめた）。
- **作業 2（approval.py の mac）**：`safety/approval.py` の `verify_ledger_mac` は、64 桁の小文字 16 進でない mac を形の不正として比較の前に `False` にする（D112・D113 と同じ）。journal は `OwnerAuthorizationError("OWNER_MAC")` で拒否する。
- **作業中に見つけた同じ型の所見**：`e6_trust.verify_grant` と `formal_acceptance` の bundle の mac の比較も、ASCII 以外の mac で `TypeError` を上げていた。同じく形の確認を足した（6 章）。
- 外部の契約（IPC の形、拒否の符号、記録の形式、設定の書式、`status`）は変えていない。新しい理由の接頭辞 `E6_ANCHOR_REFUSED` と `E6_LAUNCHER_NOT_DEPLOYED` は、試験の支えの中の判定の理由で、外部の契約ではない。
- `tests/support/` の 4 ファイル（`e6_cases.py`・`e6_evidence.py`・`e6_harness.py`・`e6_spec_fixture.py`）には**触れていない**（12 章）。守るクラスと C6-A の試作も変えていない（11 章）。
- 合成の範囲だけ。有料の API、実のモデル、外部の VM、E-5／E-6 の実行、特権の試験、課金はしていない。実の UID の分離は段階 3（VM）で確かめる。

## 1. 先に失敗で再現（凍結した木）

凍結した木は `git archive` で作り（A：`5252936`、B：`3a60325`）、新しい試験だけを足して走らせた。両 UID（1000 と 0）で同じ結果だった。

| 木 | 結果（UID 1000・0 で同じ） | 内訳 |
|---|---|---|
| A `5252936` | 23 failed、10 passed、36 errors | errors は `support.e6_launcher` が無いため（`ModuleNotFoundError`）。failed は下の行 |
| B `3a60325` | 25 failed、11 passed、39 errors | 同上。加えて B の T17-F4 の端から端の 2 件 |

失敗の中身（B の集計。A は B の 2 件を除いて同じ）：

| 再現した弱点 | 試験 | 凍結での振る舞い |
|---|---|---|
| T17-F4：似せた anchor（duck） | `test_d114_b_launcher_formal.py::test_t17_f4_a_duck_typed_anchor_no_longer_passes` | `('PASS', True)`：正式の合格、qualifying |
| T17-F4：旗を書き換えた `OwnerAnchor` | `...::test_t17_f4_a_flipped_owner_anchor_no_longer_passes` | `('PASS', True)` |
| T17-F4：似せた anchor（duck・旗・部分クラス）が理由の前に拒否されない | `test_d114_launcher.py::test_t17_f4_an_imitation_anchor_is_refused_before_anything_else`（3） | `E6_ANCHOR_REFUSED` で拒否されない |
| 同：`verify_grant` と権威が似せた anchor を受け付ける | `...::test_t17_f4_an_imitation_anchor_neither_verifies_a_grant_nor_makes_an_authority`（3） | 受け付ける |
| 同：bundle より先に anchor を判定しない | `...::test_t17_f4_the_anchor_is_judged_before_the_bundle`（3） | bundle の型の理由が先に出る |
| e6_trust の grant と bundle の mac（6 章） | `...::test_a_non_ascii_grant_or_bundle_mac_is_refused_not_raised`（4） | `TypeError` |
| approval.py の mac（作業 2） | `test_d114_approval_mac.py`（5＋5） | `TypeError`（journal の型つきの拒否から漏れる） |

**今の振る舞いの固定**（凍結でも通る。訂正の後も通る）：

- `test_d114_b_launcher_formal.py::test_pin_a_synthetic_owner_anchor_ends_at_no_trusted_launcher`：合成の `OwnerAnchor` は `UNCONFIRMED`（`E6_NO_TRUSTED_LAUNCHER`）、qualifying は `False`。
- `test_d114_launcher.py::test_pin_a_non_synthetic_owner_anchor_is_still_refused`：合成でない `OwnerAnchor` は作れない（既存の拒否）。
- 既存の `test_e6_real_env` の `_trusted_anchor` は変えていない。実の環境の入口は、引き続き `E6_NO_TRUSTED_LAUNCHER` で拒否される。

結果の全文は証拠の枝の `repro/red_{f525,f3a6}_uid{1000,0}.txt`。

## 2. 起動器の作り（`tests/support/e6_launcher.py`）

### 2.1 部品

| 部品 | 役目 |
|---|---|
| `OwnerAuthority(anchor_id, key)` | オーナーの側（VM の外）。`authorize(...)` で許可を作り、署名する。`revoke`・`is_revoked` で取り消しの一覧を持つ。試験と B10 の照合のための合成の役 |
| `Permit` | 許可。anchor、launch id、発行の時刻、期限、V、E、RunSpec の正準の digest、収集の主体とその由来、入力の閉じた一覧（名前ごとに digest と上限）を、オーナーの鍵の HMAC で束ねる |
| `TrustedLauncher.open(key_path, *, anchor_id, harness_uid, identity, is_revoked, ...)` | 権威の置き場の鍵を一度だけ読み、起動器を開く。中に権威（`e6_trust.SyntheticLauncher`）を持つ |
| `launch(permit, input_root)` | 許可の検証、一回の使用、識別の確認、入力の読み込み、新しい収集の鍵、権威の grant。結果は `Launch`（主体に渡すのは `SubjectView`：launch id、RunSpec、検証した入力の `bytes` だけ） |
| `retain_export(launch, digest)` | 書き出しの digest を、その launch について一度だけ保持する |
| `verify(launch, export_dir)` | 権威が自分で照合して、検証した bundle を作る |
| `LauncherAnchor` | 合成でない anchor。起動器だけが作れる（内部の印）。部分クラス・変更・削除・copy・deepcopy・pickle を拒否する。repr に鍵を出さない |
| `OperationRecord`・`verify_record` | 起動器の操作の記録（HMAC の鎖、ASCII の JSON 行）と、その照合 |
| `deployment_matches(euid, harness_uid)` | 配置の判定。アカウント `e6-authority` の UID が自分の実効 UID（0 でない）で、`e6-harness` の UID が harness の UID のときだけ真 |

### 2.2 一回の起動の順番（D95 の 13 段との対応）

| 順 | すること | 失敗のとき | D95 の段 |
|---|---|---|---|
| 1 | 受け付けの鍵（待たない lock）を取る | 「another launch is in admission (refused without waiting)」 | 10（即座の拒否、OD-87-9） |
| 2 | 閉じていないこと。許可の型と MAC（形の確認の後で比較） | 「E6_NO_PERMIT: ...」。何も消費しない | 1 |
| 3 | 使用済みでないこと、取り消されていないこと、期限の中、発行の時刻が未来でない、寿命が上限以下 | 各理由で拒否 | 1・2 |
| 4 | 許可の形（launch id、時刻、入力の一覧、上限、digest の形、V・E の形） | 拒否 | 1 |
| 5 | 進行中の起動が無いこと | 「another launch is in progress (refused without waiting)」 | 10 |
| 6 | **ここで launch id を使用済みにする**（以後の失敗でも戻さない） | — | 10 |
| 7 | コードの識別（V・E・digest）を、入力を読む**前に**確かめる | 「the code is not the authorized identity」 | 3 |
| 8 | 入力の置き場に、許可した名前だけがあること。各入力を記述子で一度だけ読む（link を辿らない、通常のファイル、書き込み不可、上限以内、digest の一致） | 各理由で拒否 | 5〜7 |
| 9 | RunSpec の入力の digest が許可のものと同じで、E について読み込めること | 拒否 | 7・8 |
| 10 | 新しい収集の鍵とセッション（`secrets.token_bytes(32)`）、権威の grant | 権威の `TrustError` | 9（全部の確認の後でだけ発行） |
| 11 | 記録（`launched`） | — | 11 の前 |

どの失敗も例外で止まり、記録に `refused` と理由を残す。部分の結果を渡さない（L9）。

### 2.3 正式の受入の判定（`e6_trust.formal_acceptance`）

1. 最初に `anchor_kind(anchor)`：型が厳密に `OwnerAnchor` なら旗が `True` であることを確かめて「synthetic」。型が厳密に `LauncherAnchor` なら `anchor_problem`（発行したものか、発行した起動器が閉じていないか）を確かめて「launcher」。それ以外は `FAIL`（`E6_ANCHOR_REFUSED: the anchor is neither an owner anchor nor one the trusted launcher issued`）。
2. 以後は既存の確認（bundle の型、mac の形と値、保持の台帳、照合の結果など）。
3. 終わりに：「synthetic」なら `UNCONFIRMED`（`E6_NO_TRUSTED_LAUNCHER`）。「launcher」なら `e6_launcher.qualification`：その grant についての launch が無いか、収集の主体がその launch で発行した物そのものでないなら `FAIL`。配置が一致しないなら `UNCONFIRMED`（`E6_LAUNCHER_NOT_DEPLOYED`）。両方を満たすときだけ `PASS`・qualifying。

## 3. L1〜L11 をどう満たしたか

「合成で確かめた」は、この container の UID 1000 と 0 で、試験と変異で確かめたこと。「段階 3」は VM で確かめること。

| 要件 | 作り | 合成で確かめた | 段階 3 に残す |
|---|---|---|---|
| L1 外で動く。別の UID。anchor と鍵は harness から読めない・書けない | 権威の置き場の鍵を、link を辿らない一つの記述子で一度だけ読む。通常のファイル、link 数 1、所有者は自分の実効 UID、mode はちょうど 0400、32〜1024 バイト。上の各ディレクトリは root か自分の所有で harness の所有でなく、group・other が書けない（root の sticky ディレクトリは除く）。harness の UID は別の UID で root でない。配置はアカウントで決め、呼び出し側では決めない | mode 0440・0404・0444・0600・0640・0500・04400 の拒否、harness の UID が自分・root・UID でない場合、symlink・hard link・短い鍵・他人が書けるディレクトリ・無い鍵、アカウントでの配置の判定。**「harness の UID から読めない」は、所有者と mode の確認から導く形で確かめた**（所有者が自分、mode 0400、harness は別の非 root の UID） | 実の `e6-authority`・`e6-harness` で、harness・p1・p2・ds・collector の各 UID が実際に EACCES になること（W50 K-5）。鍵の所有者の確認の変異（L1-g）は chown が要るので、ここでは殺せない（10 章）。OD-87-4 のプロセスの強化 |
| L2 使う前に許可を検証 | `Permit` の全部の欄を HMAC で束ねる。型、MAC の形と値、anchor id、launch id、期限、取り消し、V・E、RunSpec の digest、収集の主体と由来、入力の閉じた一覧 | 許可の欠け、別の型、別の鍵、同じ鍵で別の anchor id、ASCII 以外の mac、各欄の書き換え | — |
| L3 checkout は V そのもの | 入力を読む前に `identity`（配置では `checkout_identity` ＝ `e6_identity.verify_execution`）を呼ぶ | 識別が入力より先に確かめられること（入力が壊れていても識別の理由が出る）、V==E の不正、`checkout_identity` が既存の確認そのものであること | 実の checkout（bytecode を書かない、後の import の拒否）は既存の `verify_execution` の範囲。VM での実の checkout は段階 3 |
| L4 入力は記述子で一度、上限つき、検証した `bytes` を渡す | 2.2 の 8。`SubjectView` に検証した `bytes` だけを渡す | 欠け・余分・書き換え・書き込み可能・link・上限超え・fifo、上限なし・空・RunSpec なし・`/` を含む名前（理由の文字列まで固定） | — |
| L5 収集の鍵は実行ごとに新しく | launch ごとに `secrets.token_bytes(32)` とセッション。収集の主体は `Launch` の権威の側に置き、`SubjectView` には入れない | launch ごとに鍵とセッションが違う、主体の repr に鍵が無い、発行した物と同じ値の別の物は受入で `FAIL` | 収集の主体を別のプロセスにする形（W15 の形。frame の上限、封印、中断）は W-C2／段階 3（7 章） |
| L6 書き出しの digest を一度だけ保持 | `retain_export`：digest の形、launch ごとに一度、台帳。`verify` は権威が自分で照合した bundle を作る | 二度目の保持と別の起動器の launch の拒否、再生なしでは bundle を作らず記録に残すこと、B で実の書き出しと再生からの bundle | VM の外へ写すまでの時間（運用、B10） |
| L7 合成でない anchor は起動器の経路だけ。型を厳密に確かめる | `LauncherAnchor`（内部の印、部分クラス不可、不変、copy 不可）。`anchor_kind` は厳密な型で判定 | 印なしで作れない、copy・deepcopy・pickle・変更・部分クラスの拒否、発行していない anchor と閉じた起動器の anchor の拒否、似せた anchor・旗の書き換えの拒否（T17-F4） | 同じプロセスの中では、どのコードも物に届く。分離は段階 3 |
| L8 一回の使用（プロセスの中は原子的） | 待たない lock の中で使用済みにする。受け付けた時点で消費し、後の失敗でも戻さない。進行中は即座に拒否 | 再使用、失敗の後の再使用、進行中の二つ目、`sys.monitoring` で受け付けの最中に割り込んだ並行の受け付け（待たずに拒否） | 再起動をまたぐもの：4.4 の運用の手順で代える（8 章） |
| L9 どの失敗も閉じた側 | 例外で止め、記録に残す。受入は `FAIL` か `UNCONFIRMED` | 各拒否の理由、部分の結果を渡さないこと | systemd の `RuntimeMaxSec`・`Restart=no`、VM の外の緊急の停止、それが応答しない場合の「結果は不明」（W50 BC-10a） |
| L10 DS の配置を変えない | DS のコードと配置に触れていない | 差分に DS が無いこと | VM での unit の配置（BC-10a は DS の unit と別） |
| L11 起動器の操作を記録し、照合できる | `OperationRecord`：seq・op・prev・mac の HMAC の鎖（オーナーの鍵）。`close` で封印。鍵とその digest は記録しない | 書き換え・切り詰め・並べ替え・別の鍵・ASCII 以外のバイトの検出、`open`・`refused`・`launched`・`retained`・`verified`・`close` の順 | 記録を VM の外へ写して独立の担当が照合すること |

## 4. T17-F4 の訂正と、正式の経路の固定

- 訂正：2.3 の 1。`verify_grant` と `SyntheticLauncher.__init__` も同じ `anchor_kind` を最初に呼ぶ。
- 固定：合成の anchor は `E6_NO_TRUSTED_LAUNCHER`。起動器の anchor は、配置の外では `E6_LAUNCHER_NOT_DEPLOYED`。
- **この container で正式の合格が出ないこと**：`deployment_matches` は `pwd` のアカウントで決まり、呼び出し側からは変えられない。合格まで通る試験（`test_in_its_deployed_separation_the_whole_path_qualifies`）は、この関数だけを monkeypatch で差し替える。同じプロセスの中で差し替えられること自体は、2.3 と L7 の「分離は段階 3」の範囲。

STATUS の T17-F4 は「訂正済み（D114、内部受入前）」にした。

## 5. 作業 2：approval.py の mac（D113 の所見）

- 所見：`verify_ledger_mac` は `owner_mac` をそのまま `hmac.compare_digest` に渡していた。ASCII 以外の文字では `TypeError` になり、`apply_owner_ledger` の型つきの拒否（`OwnerAuthorizationError("OWNER_MAC")`）から漏れていた。
- 訂正：`_MAC_FORM = re.compile(r"[0-9a-f]{64}")` の `fullmatch` を比較の前に置き、型が `str` でないか形が違えば `False`。
- 試験：`tests/unit/test_d114_approval_mac.py`（18）。ASCII 以外の 5 つ（末尾の é、全部 é、アラビア・インドの数字、全角の 0、孤立したサロゲート）と、ASCII の形の不正 7 つ。journal の拒否が `OWNER_MAC` で、上限が設定されないこと。正しい mac は通り、1 桁違い・大文字・`str` でない値は `False`。

## 6. 作業中に見つけた所見：e6_trust の grant と bundle の mac

- `e6_trust.verify_grant` の grant の mac と、`formal_acceptance` の bundle の mac も、ASCII 以外の文字で `TypeError` を上げていた（凍結の A で 4 件の `TypeError` を再現）。
- 同じ `_MAC_FORM` の確認を足した。grant は `TrustError`、bundle は `FAIL`。試験：`test_a_non_ascii_grant_or_bundle_mac_is_refused_not_raised`（4）。

## 7. W14・W15 の取り込みの分類（OD-87-14）

設計の参照：`dev/parallel-infrastructure-development` の `39d929f`。D95 の 13 段（2.2 の表）と訂正した寿命（作業者の消失、未完の確認、期限の超過、不確かな後始末は REJECTED）に照らした。W14・W15 のモジュール（`support.e6_launcher` の旧版、`e6_separation`、`e6_collector_process`）は A・B のどちらにも無い。D114 の起動器は新しく書いたもので、旧版を写していない。

### 7.1 W14（`tests/unit/test_w14_launcher.py`）

| W14 の試験 | 分類 | D114 での形 |
|---|---|---|
| `test_w14_an_authorized_launch_hands_over_verified_inputs` | 直して | `test_an_authorized_launch_hands_over_the_verified_inputs`。主体の見える物（`SubjectView`）に鍵が無いことを足した |
| `test_w14_a_missing_or_foreign_authorization_is_refused` | 直して | `test_a_missing_or_imitated_permit_is_refused`。同じ鍵で別の anchor id、ASCII 以外の mac を足した |
| `test_w14_single_use_expiry_and_revocation` | 直して（分けて強めた） | `test_a_permit_is_used_once_even_when_the_launch_fails`（失敗でも消費）、`test_expired_early_and_long_lived_permits_are_refused`（未来の発行、寿命の上限）、`test_a_revoked_permit_is_refused`、`test_a_second_launch_during_a_launch_is_refused_at_once`、`test_a_concurrent_admission_is_refused_without_waiting`（OD-87-9、D95 の段 10） |
| `test_w14_identities_are_verified_before_any_use` | 直して | `test_the_code_identity_is_checked_before_any_input`（D95 の段 3 を段 5 の前に）、`test_the_checkout_identity_is_the_repository_check` |
| `test_w14_the_runspec_must_be_the_authorized_digest` | そのまま | `test_the_runspec_must_be_the_authorized_digest` |
| `test_w14_the_input_inventory_is_closed_bounded_and_verified`（6 通り） | 直して | 同名（`test_the_input_inventory_is_closed_bounded_and_verified`）。fifo を足し、理由の文字列まで固定した |
| `test_w14_unbounded_or_empty_inventories_are_refused` | 直して | `test_unbounded_empty_or_runspec_less_inventories_are_refused`（RunSpec なし、`/` を含む名前を足した） |
| `test_w14_the_full_synthetic_flow_retains_the_export_digest` | 直して（一部を捨てる） | 保持の一回は `test_the_export_digest_is_retained_once_for_the_launch`。全体の流れは B の `test_in_its_deployed_separation_the_whole_path_qualifies`（実の書き出しと再生）。旧版の `formal_acceptance(grant=..., export_digest=...)` の呼び方は今の署名に無いので捨てる |
| `test_w14_each_launch_has_its_own_collector_key` | そのまま | `test_each_launch_has_its_own_collector_key_and_session`（セッションも確かめる） |
| `test_w14_the_real_launcher_still_refuses` | 直して（一部を捨てる） | 旧版の `real_launcher()` は捨てる。合成の anchor が `E6_NO_TRUSTED_LAUNCHER` で終わる固定と、配置の外の `E6_LAUNCHER_NOT_DEPLOYED` で代える |

### 7.2 W15（`tests/unit/test_w15_separation.py`）

W15 の価値は「収集の主体と実行の主体を子プロセスに分ける」形にある。プロセスの中の同じ性質は、A・B の D70・D72 の試験（`test_d72_a_stream.py`・`test_d70_a_mutations.py`）で既に確かめている。今回は取り込まず、W-C2／段階 3 で直して取り込む（捨てない）。

| W15 の試験 | 分類 | 今ある同じ性質（プロセスの中） | 取り込む時に直す点 |
|---|---|---|---|
| `test_w15_a_normal_session_is_sealed_and_verifies` | 直して（段階 3） | `test_d71_01_a_sealed_stream_of_the_approved_session_verifies` | 今の `ObservationStream` の封印の形に合わせる |
| `test_w15_the_subject_never_holds_a_key` | 直して（段階 3） | D114 の `SubjectView` に鍵が無いこと（同じプロセスの中の契約） | 実の UID と環境変数・argv の確認 |
| `test_w15_another_session_s_key_never_verifies` | 直して（段階 3） | `test_d71_01_acceptance_refuses_a_stream_of_another_session` | — |
| `test_w15_invocation_reuse_is_refused_by_the_collector` | 直して（段階 3） | `test_d71_02_a_reserved_invocation_is_observed_once_and_never_after_the_seal`、`test_d70_any_changed_operation_or_reused_invocation_fails` | — |
| `test_w15_the_subject_cannot_forge_signed_fields` | 直して（段階 3） | `test_d71_02_the_operation_is_the_one_the_boundary_dispatched` | 子プロセスからの frame の形 |
| `test_w15_message_and_request_bounds_hold` | 直して（段階 3） | `test_d71_03_*`（上限の 4 つ） | `MAX_FRAME` を今の上限の表に合わせる |
| `test_w15_an_interrupted_collection_is_never_complete` | 直して（段階 3） | `test_d71_01_a_truncated_or_interrupted_stream_is_explicitly_incomplete`、`test_d71_02_partial_operation_plus_interrupted_collection_is_never_pass` | 訂正した寿命（作業者の消失は REJECTED）に合わせる |
| `test_w15_record_linkage_is_bounded_by_the_record` | 直して（段階 3） | — | 今の記録の照合（C1）に合わせる |
| `test_w15_the_children_are_fixed_scripts_of_this_repository` | 直して（段階 3） | — | 子の script の識別を E の blob の照合（L3）に入れる |

## 8. 再起動をまたぐ二重の使用の運用の手順（W49 4.4。起動器の文書としての記載）

プロセスの中の一回の使用は、起動器が原子的に守る（L8）。再起動をまたぐものは、部品では守らず、次の運用で代える（W49 4.4、オーナー承認済み）。

1. **許可の期限を短くする**：許可の寿命は、1 回の実行の予定の時間＋余裕に限る。起動器は寿命が `MAX_PERMIT_LIFETIME_NS` を超える許可を拒否する。**値は仮に 4 時間**（`4 * 3600 * 10**9`）とし、B8 で固定する（OD-87-10）。
2. **VM の外の台帳**：オーナーは VM の外の台帳に、launch id を発行・使用済みの順で記録する（W50 K-6）。
3. 権威は起動の時に、launch id を台帳と照らす（手作業でよい）。起動器の記録（L11）の `launched` の行に launch id と許可の mac がある。
4. 1 回の正式な実行の後、VM を破棄する（PF-11、W50 K-7）。再起動の後の実行は、新しい許可でだけ行う。鍵は VM の寿命ごとに VM の外で作る（W50 K-2〜K-4）。
5. この手順は防止の部品ではない（W49 1.3 の 2 に運用の代わりとして書く）。

## 9. 試験

| 試験のファイル | 枝 | 数 | 中身 |
|---|---|---|---|
| `tests/unit/test_d114_launcher.py` | A・B 共通 | 51 | 固定、T17-F4（理由の水準）、権威の置き場、配置、anchor、許可、期限、取り消し、一回の使用、並行、識別、入力、収集の鍵、保持、記録、閉じた起動器、ASCII 以外の mac |
| `tests/unit/test_d114_approval_mac.py` | A・B 共通 | 18 | 作業 2 |
| `tests/unit/test_d114_b_launcher_formal.py` | B だけ | 6 | 実の FC-08（偽物の上）、実の書き出しと再生からの bundle での T17-F4 の端から端、固定、起動器の経路の配置の外・配置の中・発行していない収集の主体・閉じた起動器 |

並行の試験は `sys.monitoring` の LINE の出来事で `TrustedLauncher._admit` の `self._used.add(` の行で一つ目の thread を止め、その間に二つ目の受け付けが待たずに拒否されることを確かめる。

訂正の後：A の新しい試験 69 passed、B の新しい試験 75 passed（両 UID）。

## 10. 変異の試験

`/tmp/d114/mut/m_launcher.py`・`m_trust.py`・`m_approval.py`（証拠の枝の `mut/`）。各変異を作って試験を走らせ、元に戻ったこと（バイトの一致）を確かめた。

| 範囲 | 数 | B・UID 1000 | B・UID 0 | A・UID 0（共通の試験だけ） |
|---|---|---|---|---|
| 起動器（L1〜L11） | 39 | 38 検出（L1-g が残る） | 37 検出（L1-b・L1-g が残る） | 35 検出（L1-b・L1-g・L5-a・L5-b が残る） |
| e6_trust（T-a〜T-l） | 12 | 12 検出 | 12 検出 | 10 検出（T-k・T-l が残る） |
| approval（A-a〜A-d） | 4 | 2 検出（A-b・A-d が残る） | 2 検出 | 2 検出 |
| 合計 | 55 | 52／55 | 51／55 | 47／55 |

残った変異の説明：

- **L1-g（鍵の所有者を確かめない）**：鍵の所有者を自分以外にするには chown（特権）が要る。特権の試験はしないので、ここでは殺せない。段階 3 の K-5 で確かめる。
  - 【D116 で訂正】「ここでは殺せない」は不正確だった。UID 0 で走る試験なら chown で所有者を変えられるので、今でも殺せる。ただし、リポジトリの印の決まり（`pyproject.toml`：「the setup needs a privilege only root has」は `privileged`）では chown の試験は `privileged` の印が要り、`privileged` の試験は今は走らせない。そこで chown の試験は段階 3 に回し、代わりに特権の要らない試験（`fstat` の結果を差し替えて、所有者が別の UID の鍵を見せる）を足した。この試験で L1-g は両 UID で殺せる（`D116_Q01_P113_FIXES.md`）。
- **L1-b（harness が root でもよい）**：UID 0 では、harness の UID 0 は先に「自分と同じ UID」で拒否されるので、観測できる違いが無い（同値）。UID 1000 では検出する。
- **A-b（isascii だけ）・A-d（fullmatch でなく search）**：形の確認を通っても、`compare_digest` は ASCII の形の不正に対して `False` を返すので、結果は同じ（同値）。ASCII 以外の文字（本来の所見）は A-a・A-c で検出する。
  - 【D116 で訂正】A-d は同値ではなかった。`search` は `"0"*64+"é"` や `"é"+"0"*64` のような ASCII 以外の文字を前後に持つ値でも当たり、その後の `compare_digest` が `TypeError` を投げる（拒否の理由の形にならない）。D116 でこの 2 つの値を approval の試験に足し、A-d を両 UID で殺した。A-b（isascii だけ）は、ASCII の形の不正は `compare_digest` が `False` を返すので、同値のまま。
- **A の L5-a・L5-b・T-k・T-l**：実の bundle が要る経路で、A には B だけのモジュールが無い。B で検出する。

## 11. 回帰と静的検査

### 11.1 回帰

既定の試験の集合（A 59 ファイル、B 70 ファイル）、D80 の組（B）、C6-A の全試験（両方の枝）、E-6 の判定器の試験（`support.e6_*` を import するファイル全部。A 30、B 61）、既知の失敗のファイル `test_wp2_02_broker_process.py` を、両 UID で走らせた。`-W error::ResourceWarning`、既定の fd の上限、UID 0 の basetemp は root の 0700 のディレクトリ。

| 実行 | UID 1000 | UID 0 |
|---|---|---|
| A の既定の集合（59 ファイル） | 2150 passed | 2150 passed |
| B の既定の集合（70 ファイル） | 2279 passed | 2279 passed |
| B の D80 の組 | 2 passed（34 deselected） | 2 passed（34 deselected） |
| C6-A の全試験（A） | 1082 passed | 1082 passed |
| C6-A の全試験（B） | 1082 passed | 1082 passed |
| E-6 の判定器の試験（A、30 ファイル） | 840 passed（3 deselected） | 840 passed（3 deselected） |
| E-6 の判定器の試験（B、61 ファイル） | 1296 passed（3 deselected） | 1296 passed（3 deselected） |
| `test_wp2_02_broker_process.py`（A） | 6 passed | 6 passed |
| `test_wp2_02_broker_process.py`（B） | 6 passed | 6 passed |

- deselected は既定の印の除外（`privileged`・`sandbox`・`simulation`・`e5`・`e6`）と `-k` の選択による。
- 既知の失敗 `test_wp2_02_broker_process.py::test_a_peer_of_another_uid_is_refused_by_p2` は、今回は両 UID・両方の枝で出なかった。
- 回帰の開始（2026-12-06T20:47Z）の後に、mypy のために新しい試験の型注釈だけを 2 か所直した（`test_d114_launcher.py` の局所変数の注釈、`test_d114_b_launcher_formal.py` の fixture の戻り値の型）。振る舞いは変わらないが、直した後に新しい 3 本を両 UID・両方の枝で走らせ直した（A 69 passed、B 75 passed）。
- 全文は証拠の枝の `reg/runs/`。

### 11.2 静的検査

| 検査 | A | B |
|---|---|---|
| `ruff format --check` | 通る | 通る（441 ファイル） |
| `ruff check` | 通る | 通る |
| `mypy` | Success（393 ファイル） | Success（441 ファイル） |
| `PYTHONPATH=src lint-imports` | 10 kept、0 broken | 10 kept、0 broken |
| `tools/secret_scan.py`（index・commit） | 出力なし、rc=0 | 出力なし、rc=0 |
| 守るクラスの AST（`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation`） | `5252936` と同一 | `3a60325` と同一 |
| C6-A の試作（`tests/prototypes/c6_foundation`） | 差分なし | 差分なし |

### 11.3 ②の枝（`dev/w-c6-judge` の `ffdd391`）との前向きの互換

`ffdd391` の木に D114 の 3 ファイルと試験を置いて、D114 の試験と `test_d72_a_formal.py`・`test_d70_a_independent.py` を走らせた：104 passed（UID 0）。②の枝が変えたのは `tests/support/` の 4 ファイルだけで、D114 が変えたファイル（`e6_trust.py`、`e6_launcher.py`、`approval.py`）と重ならない。

## 12. `tests/support/` の 4 ファイル

`e6_cases.py`・`e6_evidence.py`・`e6_harness.py`・`e6_spec_fixture.py` には**触れていない**（A・B とも差分なし）。D114 が `tests/support/` で変えたのは `e6_trust.py`（変更）と `e6_launcher.py`（新しい）だけ。

## 13. 未確認の項目

- 実の `e6-authority`・`e6-harness` の UID での読みの拒否（EACCES）。段階 3（W50 K-5）。
- systemd の unit の `Restart=no`・`RuntimeMaxSec` の振る舞い（W50 BC-10a。unit の設定の名前は対象の版で未確認）。
- 鍵の長さの要件：起動器は 32〜1024 バイトとした。W50 K-2 の「長さの要件は未確認」に対する仮の値。
- `MAX_PERMIT_LIFETIME_NS` の 4 時間は仮。B8 で固定。

## 14. 判断を仰ぐ点

1. **配置の門（`E6_LAUNCHER_NOT_DEPLOYED`）**：起動器の anchor でも、アカウント `e6-authority`・`e6-harness` が一致しないときは `UNCONFIRMED` にした。この container では正式の合格が出ない。この設計でよいか。代わりに「配置の確認は段階 3 の点検（W51）でだけ行い、コードでは門を置かない」もありうるが、閉じた側に倒すため門を置いた。
2. **許可の寿命の仮の値 4 時間**：B8 で固定するまでの値としてよいか。
3. **鍵の長さ 32〜1024 バイト**（W50 K-2 の未確認への仮の値）。
4. **残った変異**：L1-g は特権が要るので段階 3 へ。A-b・A-d は同値として扱う。これでよいか。
   - 【D116 で訂正】A-d は同値ではなかったので試験を足して殺した。L1-g は特権の要らない試験で殺し、chown の試験（`privileged`）は段階 3 へ回す（10 章の訂正）。A-b だけが同値として残る。また、アカウントの名前は D116（Q01-F8）で W50 1.1 の `agentcore-e6-authority`・`agentcore-e6-harness` にそろえた。
5. **W15 の扱い**：取り込まず、W-C2／段階 3 で「直して」取り込む（7.2）。捨てるものは無い。これでよいか。
6. **新しい理由の接頭辞**（`E6_ANCHOR_REFUSED`、`E6_LAUNCHER_NOT_DEPLOYED`）：試験の支えの中の判定の理由として足した。E-6 の仕様の理由の一覧に載せるか。

## 15. コミット

- A（`impl/phase-2-evaluation`、`5252936` から）：作業 2 `3326e5e`、作業 1 `1ad4f91`、この記録の文書と STATUS。
- B（`dev/weekend-e6-development`、`3a60325` から）：A の二つのコミットの `cherry-pick -x`（patch-id は A と一致）、B だけの試験 `test_d114_b_launcher_formal.py`、記録の文書の `cherry-pick -x`（STATUS は B のために作り直す）。
- 証拠：`agent-core-evidence` の `claude/d114-evidence`（`main` の `cbf6b60` から）、`reviews/d114/`。
