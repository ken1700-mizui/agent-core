# D61：D60 の指摘（R01〜R11）の訂正と、I-2 の残りの実装

> 文書の状態：**DRAFT**（D62 の独立の再審査を待つ）　作成：2026-11-30　根拠：D61（オーナーの指示）
>
> **主張しないこと：**
> - D60 の指摘が解消したとは、この文書では判定しません。
> - 実環境の時間の性能は測っていません。実環境での実行もしていません。
>
> **資料：**
> - D60 の報告と独立の script は受け取っていません。
> - 反例は、D61 の指示文の記述と実際の source から再構成しました。
>
> **変わらないこと：**
> - E-5 の正式な受入は変わりません。
> - SG-1 は受け入れていません。Phase 2 は 15 の WP のうち 9 が完了です。
>
> **D59 の報告は書き換えません。** D59 の記述のうち誤りだったものは 7 章に挙げます。

## 1. 開始の状態

| 項目 | 値 |
|---|---|
| 開始の HEAD | `b5900f493bac52b688d6d4aeb0bc50fdf31342dd`（手元とリモートが一致、作業ツリーはきれい） |
| I-1 | `c9f6449`（祖先であることを確認） |
| D59 の基準 | `9a9aa8a` |
| D61-A | `06f7df4` |
| D61-B | この報告のコミット |

## 2. 指摘ごとの対処

区分の意味：
- 「実装」：この作業でコードを変えた
- 「手元で確認」：偽の部品と合成のデータで確かめた
- 「実環境で未確認」：E-6 の VM での確認が残る

| 指摘 | 対処 | 区分 |
|---|---|---|
| R01 HIGH 移行の排他 | `TransitionLease`：検査の**前に**記録のロックを取り、手放すまで持ち続ける。許可（`authorize`）は保持中で、その下の検査に問題がない時だけ出す。単独の `check-transition` は時点の観察（`clear`）だけで、`ready` には決してならない。ロックを持つ間は DS が記録を開けないので、新規の受付も処理中の reserve・register・start の受付も起こらない。cleanup 待ちの親も確認する | 実装、手元で確認。実の切り替えは未実施（承認外） |
| R02 HIGH 診断の失敗の隔離 | 行と head の構造（キーと型）を MAC と項目の使用の前に検査する。不正な形は `DiagnosticError`（書き手は failed、検証は不完全）。書き手の起動の失敗は `__main__` で捕まえ、DS の起動を止めない。主の記録の認証と FAIL_SAFE は変えていない | 実装、手元で確認 |
| R03 HIGH J2 の最初の試み | 毎回の kill の**前に**、見えたメンバーと、episode の始まりなら**試みの意図**（`intent_ns`）を、既存の `members` の事象（項目の追加だけ）で永続する。episode は最初の意図を crash と再起動の後も保つ。KILLED の basis は `first_intent_seq`・`first_intent_ns` を持つ。意図がなければ `not_observed` と記録する。意図は「試みた証明」ではない。`kill_at_ms` と KILL_REQUESTED の `written` は変えていない | 実装、手元で確認 |
| R04 MEDIUM CP-1' | 新しく見えたメンバーを kill の**前に**永続する（安全な順序に戻した）。crash の後も、生きているメンバーが推論を止める | 実装、手元で確認 |
| R05 MEDIUM B より前の強制 | `timing: 3`：登録の時刻を ns で記録する（`at_boot_ns`、`deadline_boot_ns`、`final_bound_boot_ns`）。`deadline_boot_ms` は B の**切り上げ**なので、今の ms（切り捨て）がそれ以上でも B より前ではない。精密な時計は `boot_ns`（本番は BOOTTIME の ns）。D59 の `timing: 2` と、それより前の記録は保存した値のまま使い、精度を与え直さない（drain では過去の扱い） | 実装、手元で確認 |
| R06 HIGH 証拠の偽の合格 | `load_record`：主の記録の MAC・鎖・head を検証し、承認した `Manifest`（記録の id と全受領）に結び付ける。識別は「両方欠けているから等しい」を認めない。J1 は EMPTY の観測・同じ識別・時刻の順序を要求する。J2 は episode の最初の要求と、最初の意図を要求する。NOT_APPLICABLE は証拠が要る。`judge_population` は manifest の全受領を判定し、欠け・未解決・予期しない受領を落とさない。J3 は分類だけ（PASS にしない） | 実装、手元で確認 |
| R07 HIGH 診断の完全性 | `begin` で必須の観測の一覧（digest）に結び付ける。必須の観測がすべて揃い、切れた行がなく、有効な head がある時だけ完全。一覧なし、承認されていない空、submit の前に失われた観測は不完全 | 実装、手元で確認 |
| R08 MEDIUM 診断の寿命 | 行の大きさを待ち行列に入れる**前に**検査する。保留の seal に上限（16）を設ける。`flush` は put から時間の上限を守る。`close` は書き手を止めて join し、書き手の I/O のロックの下で fd を閉じる（上限つき）。閉じた後や失敗の後の submit は失われたと数える | 実装、手元で確認 |
| R09 HIGH 承認と上限の強制 | `Approval`（ケース、区分、構成の digest）に結び付けた `require_bounds`。未知の区分は拒否する。`bounded_run` は次の順に強制する：<br>1. adapter が上限を適用する<br>2. 外部の緊急の停止を先に仕掛ける<br>3. 操作・出力・時間を数える<br>4. 後始末を必ず行う<br><br>事前の確認は、項目ごとの具体的な測定の事実を要求し、`{"ok": true}` を受け付けない | 実装、手元で確認。**実の adapter は未実装**（10 章） |
| R10 MEDIUM DQ-8 の因果 | v2 のプログラムは、マウント行・準備・原因を key=value で出す。判定は次を要求する：<br>- tmpfs の `size` が上限であること<br>- probe が成功したこと<br>- ENOSPC で止まったこと<br>- 書けた量が境界（上限から 1 MiB 以内）であること<br>- noexec のマウントであること<br>- 写しの一致と mode 755<br>- rc 126 と「Permission denied」<br><br>rc 0 は不合格。`e6` に Docker の接続の経路を加えた（conftest）。E-5 のプログラムは変えていない | 実装、手元で確認。Docker では未実行 |
| R11 MEDIUM NV-1 の影響 | `affects`：製品、`tests/support`、どの conftest、`pyproject.toml`、`uv.lock`、workflow、tools の変更は影響あり。影響がないのは、文書と他の試験のファイルだけ。`authenticate`：承認した digest の JUnit だけを証拠にする（`authentic` の旗は廃止）。過去の数と分類は変えていない | 実装、手元で確認 |

## 3. 修正の前と後の反例

**修正の前**は、`b5900f4` の一時的な worktree（作業用の領域。コミットしない）で再構成の script を走らせた。**修正の後**は、回帰の試験の結果。

| 指摘 | 修正の前（`b5900f4`） | 修正の後 |
|---|---|---|
| R01 | `inspect` の直後に別の保持者がロックを取れた | lease の保持中は取れない（`test_r01_a_lease_keeps_every_other_holder_out_until_released`） |
| R02 | 行の `row` の欠けで、書き手の起動が `KeyError` | 例外なし、failed、DS は執行を続ける（4 通り） |
| R03 | 再起動の後の最初の記録された試みが 8 000 005 000 ns（最初の 5 000 00x xxx ns が消えた） | `first_intent_ns` < 6 000 000 000、意図の事象を指す |
| R04 | 生きているメンバーを落とした推論で EXPIRED_UNSEEN として閉じた | KILL_UNCONFIRMED |
| R05 | 保存した B（ms）が真の B より 900 000 ns 早い | B を切り上げ、B より前の ms では止めない |
| R06 | （静的に確認）boot の欠け、inode の欠け、`populated`、後の要求、作った no-request で合格 | すべて UNCONFIRMED、母集団は不合格 |
| R07 | 必須 0 の begin/seal も、切れた末尾も `complete=True` | どちらも不完全 |
| R08 | （静的に確認）submit の後の大きさの検査、上限のない seal、止まる flush、join しない close | 各試験（停滞した書き手を含む） |
| R09 | （静的に確認）上限を使わない、固定の 30・40 秒、一般の ok で合格 | 承認の結び付き、`bounded_run`、事前の確認の具体の事実 |
| R10 | （静的に確認）written_mib=0、rc=0 が合格 | どちらも不合格 |
| R11 | （静的に確認）conftest・builders の変更でも REUSABLE | TARGETED |

## 4. 製品の安全と crash の回復の変更

1. **kill の前の永続化を戻した**（R03・R04）。kill の前に fsync があるため、J は増えます。オーナーが許した安全側の選択で、時間の性能は測っていません。
2. **crash の点：**

| 点 | 内容 | 再起動の後 |
|---|---|---|
| CP-0 | 意図の前 | 何も起きていない |
| CP-1 | 意図の後、kill の前 | 意図が episode の最初の基準として残る（保守的） |
| CP-1' | kill の後、記録の前 | メンバーは永続済み |
| CP-2 | KILL_REQUESTED の後 | 拒否が続く |

3. **閉鎖：** episode が閉じると、次の episode は新しい意図から始まります。
4. **変えていないもの：** 即時の安全の停止、識別に結び付いた操作、登録と開始の確認の永続、未確認の間の受付の拒否、OUTCOME_UNKNOWN と費用の保留、SC-1・SC-2。

## 5. 期限と J2 の意味

| 項目 | 内容 |
|---|---|
| B | 登録の時刻（ns）＋ D ＋ G |
| H | B ＋ 1 s |
| 通常の強制 | `now_ms ≥ ceil(B / 1 ms)` の時だけ。H は延ばさない |
| J1（L3） | Q・J・L・E。B が厳密なので、切り捨ての 1 ms は加えない（D59 の加算は廃止）。時刻の順序が崩れていれば未確認 |
| J2 | episode の最初の永続の意図から、確認の観測の終わりまで。意図がなければ未確認。遅れた正当な KILLED は L1 では KILLED、J2 では不合格 |

## 6. 移行と過去の記録

- 排他は lease で行う（2 章 R01）。
- 新しい時間（timing 3）の作業は、過去の記録（timing 2 を含む）が残る間は拒否する。
- 保存した期限は書き換えない。実の切り替えと配備はしていない。

## 7. D59 の記述の訂正

D59 の報告と D59 の試験のうち、次のものを訂正しました。報告そのものは残します。

| D59 の記述 | 訂正 |
|---|---|
| 「期限の到達した対象では、`members` の記録を kill の後に書く」「CP-1' は fail closed」 | 誤り（R04）。kill の前に戻した |
| 「BOOTTIME の切り捨てで B より早くならない」 | 誤り（R05）。登録の時刻の切り捨てで早くなりえた |
| 「J2 の基準は再起動で変わらない」 | 不十分（R03）。記録の前の crash で失われえた |
| 移行の検査が READY を返すこと | 誤り（R01）。排他が続かない |
| 診断の記録の完全性 | 不十分（R07） |
| J1・J2・事前の確認・上限・DQ-8・NV-1 の判定 | 偽の合格の経路があった（R06・R09〜R11） |

**試験の変更：** D59 の試験のうち、安全でない順序や、廃止した API と形式を前提にした期待を、訂正の後の動作に合わせて書き換えました。消した試験はありません。D59 の DQ-8 の parametrize は、新しい出力の形式に合わせて減らし、より厳しい場合は D61 の試験に加えました。

## 8. I-2 の残りの実装

| 部品 | 内容 | 場所 |
|---|---|---|
| 故障のケース | FC-01〜09、SV-01〜04、RS-01 の定義。状態ごとの期待、根拠、回復、後始末、fault の adapter の protocol と偽の adapter、評価（有効な basis のない KILLED、別の cgroup の kill、未確認の間の受付、P1 の OUTCOME_UNKNOWN は不合格。調べていない受付は未確認） | `tests/support/e6_cases.py` |
| 別の UID の inbox | 所有者・群・0640・リンクの数・symlink・別の利用者の読み取り・不正な受け渡しの拒否 | 同上 `judge_inbox` |
| 資源と隔離 | capabilities、NNP、seccomp（禁止の操作の試み）、ネットワーク（試験用の宛先だけ）、ホストの目印、Docker のソケット、pids、memory | 同上 `judge_isolation` |
| trace の収集 | 上限つき、CPU の網羅、損失、未知の事象、fork・exit の寿命の結び付き、削除の主体（`actor_unknown` が既定）、signal の事象を保持（A/B の証拠） | `tests/support/e6_trace.py` |
| 証拠の受入 | 必須のケースの全件、母集団、診断の完全性、trace の完全性。どれかが欠ければ PASS にしない | `e6_cases.accept_run` |
| 実環境の試験 | 承認に結び付いた門。証拠は認証した記録と manifest からだけ。adapter がない操作は `E6_ADAPTER_MISSING` で失敗する | `tests/unit/test_e6_real_env.py` |

**偽の adapter で確かめたもの：** FC-01・02・03・04・05・09、RS-01、SV-01 を、本物の Supervisor の論理と偽の cgroup で走らせ、評価が PASS になることを確かめた。

**実環境の adapter（未実装）の前提：**
- E-6 の VM と root の故障の注入の手段（rmdir、chown、cgroup.procs、tmpfs の権限）
- systemd の `systemctl`（restart、kill、watchdog）
- tracefs の `options/record-tgid`、cgroup・sched の tracepoint、cgroup の id と inode の対応
- 試験用のネットワークの宛先
- 外部の緊急の停止（VM の側）
- P1・P2・DS の別の OS 利用者

これらは環境の承認の後でしか作れません。部分的な実装を完成とは呼びません。

## 9. 手元の確認（非 root。Docker・systemd・ネットワークなし）

| # | 命令（要旨） | 結果 |
|---|---|---|
| 1 | 再構成の script（修正の前、`b5900f4` の worktree） | R01・R02・R03・R04・R05・R07 の反例を再現 |
| 2 | `pytest -m "not privileged" tests/unit/test_d61_corrections_a.py` | 22 成功 |
| 3 | Supervisor・E-5 の判定・supervisor_world を使う 21 ファイル（D61-A の後） | 489 成功、33 除外（e5） |
| 4 | `test_d61_corrections_b.py` | 56 成功 |
| 5 | `test_d59_e6_evidence.py`（訂正の後） | 41 成功 |
| 6 | 影響のある 33 ファイル（最終） | 611 成功、102 除外（sandbox 56、e5 41、e6 5） |
| 7 | `pytest -m e6 tests/unit/test_e6_real_env.py`（許可なし） | 5 件とも門で失敗（fail closed） |
| 8 | ruff check、ruff format --check | 合格 |
| 9 | mypy（317 ファイル） | 合格 |
| 10 | import-linter | 10 契約を維持 |
| 11 | 秘密情報の検査（index、コミット） | 0 件 |

**途中の失敗（修正済み）：**
- D59 の試験のうち、安全でない順序や古い形式を前提にしたもの（7 章）。
- 診断の完全性の試験の呼び出し（必須の一覧の欠け）。
- 型と lint の指摘。

**全件の pytest は実行していません。**

## 10. 実行していないもの、環境に依存するもの

- E-6 の実環境の試験（印 e6）。DQ-8 v2 は実の Docker で未実行。
- 実の fault・systemd・trace・実行の adapter（前提は 8 章）。
- Q・J・L・E の実測。kill の前の fsync による J の増加も、測っていない。
- NV-1：388 件すべてが対象のまま（実行していない）。
- 対象のカーネルの tracepoint の対応。

## 11. オーナーの判断が要る事項

- D62 の独立の再審査。
- 実環境の adapter の作成（環境の承認の後）。
- 環境と費用、破壊しない事前の確認、破壊的な試験と正式な実行、NV-1 の限定の確認、証拠の保管。
