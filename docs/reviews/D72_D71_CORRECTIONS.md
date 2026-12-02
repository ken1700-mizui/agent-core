# D72：D71 の指摘への限定した訂正（共通の記録）

> 文書の状態：**DRAFT**（独立の審査を受けていない。次の審査は D73）　作成：2026-12-02　根拠：オーナーの指示「D72 Limited Residual Correction Sprint」
>
> **主張しないこと：** 独立の受入、実環境の実行、実の信頼された起動の部品、正式な E-6 の適格の確認。信頼の出所と鍵はすべて合成。
>
> **変わらないこと：** E-5 は正式に受入済み。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実の実行はない。`E6_NO_TRUSTED_LAUNCHER` は実の入口で保つ。製品のコード（`src/`）と主記録の形式は変えていない。

## 0. 開始と終了

| 項目 | 値 |
|---|---|
| 対象 A（`impl/phase-2-evaluation`） | 開始 `66c9ce045fdfe2ec028c205ca600f9daf2fd0d82`（リモートで一致を確認） |
| 対象 B（`dev/weekend-e6-development`） | 開始 `1bfe01f31665c129c7d0d79a3e8d5ef9f208df2a`（同上） |
| 参照のブランチ（`dev/parallel-infrastructure-development`） | `39d929f7906b9afecfac653718cd5003ff2886f4`（読むだけ。変えていない） |
| A のコミット | `df75c23`（D71-01/02/03）、`096103a`（D71-06/07/08）、`556634e`（lifecycle の種類と invocation の予約）、`9c2be5f`（P1 の snapshot の SQL の文字列の識別）、この記録のコミット |
| B のコミット | 上の 4 つの `cherry-pick -x`：`903afe1`、`dd465cc`、`b86ca39`、`22c864b`（共通のファイルは A と同じ内容）、B 固有：`0d43c6b`、記録のコミット |

共通のファイル（`e6_observations`、`e6_cases`、`e6_trust`、`e6_harness`、`e6_p1_journal`）は A と B で同じバイト列（SHA-256 で確認）。

## 1. D71 の指摘ごとの扱い

| 指摘 | 扱い | 場所 |
|---|---|---|
| D71-01 HIGH 流れの完全性 | 訂正。`CollectorTrust.session_id`（権威の承認した収集の session）。各観測が session を持ち、seal は順序付きの流れ全体の連鎖の digest（各観測の MAC）、件数、session を認証する。別の session、並べ替え、差し替え、重複、追加、seal の後の観測は FAIL。欠けた行・seal のない流れは明示的に不完全（UNCONFIRMED） | A（共通） |
| D71-02 HIGH 実行前の確認と実の操作の識別 | 訂正。`TrustedCollector.call` は action の前に session・invocation（予約）・制御された操作・認可・容量を確かめる。操作の名前は `DispatchMonitor`（制御された境界に一度だけ設置）が見たもの。B の coordinator は動的な操作を drive の前に予約し、境界で識別する（`PlannedCase.operation` は削除） | A（共通）、B |
| D71-03 MEDIUM 有限の収集と検証 | 訂正。`Limits`（合成の局所の上限。E-6 の閾値ではない）：scalar、整数の bit、合計、項目、深さ、観測と流れのバイトと件数。流れは遅延して読み、重複は一度の走査で数える | A（共通） |
| D71-04 HIGH 保護された最後の P1 の読み取り | 訂正。最後の読み取りを予約された finalization の保護された lifecycle の中へ（予算、token、共通の処分）。失敗は記録して run は終える。停止した run では読まない | B |
| D71-05 HIGH 実行全体の独立の再現 | 訂正。run の上限と時計の関係、各 lifecycle を信頼された観測として記録。export の時計のファイルは観測された関係を持つ。replay は元の証拠から実行全体の判定を導く（`e6_lifecycle`）。報告は比べるだけ | A（観測の種類）、B |
| D71-06 HIGH P1 の journal の正本の証拠 | 訂正。読み取りは attempt の journal の head と費用の ledger の位置を別々に持ち、journal の read-only の snapshot を名指す。受入と replay は snapshot から製品の read-only の接続口で結果を再構成する。snapshot の識別は SQL の文字列の SHA-256（export は文字列だけを許すため） | A（共通）、B |
| D71-07 MEDIUM DIAG-01 の移動 | 訂正。W13 の識別と封じ込めを移植し、完了した収集の認証された内容の digest を完了の境界で観測に結ぶ。B は DIAG-01 の観測を finalization の後に行い、最終の受入で判定する | A（共通）、B |
| D71-08 MEDIUM 正式な受入と検証済みの export の結び付き | 訂正。`VerifiedRun`（権威が anchor で封をした一つの束：grant、E/V/spec、検証済みの入力、収集の session、保持した export の digest、replay の再構成した証拠、完全な replay の判定）。`formal_acceptance` は束だけを評価する | A（共通） |

## 2. 元の反例と訂正後の結果

凍結の基準（B `1bfe01f`、一時的な detached の作業ツリー）で再現した（`D71-01` 混在した行と seal が受け入れられる、`D71-02` 重複の action が拒否の前に実行される、`D71-06` attempt_head が ledger の位置と同じ）：3 件とも True。訂正後は恒久の回帰の試験で、それぞれ拒否される。

| 反例 | 訂正後 | 試験 |
|---|---|---|
| 同じ binding と鍵の二つの session の行と seal の混在 | FAIL（別の session、seal が認証しない） | `test_d72_a_stream.py::test_d71_01_two_sessions_...` |
| 件数だけの seal を別の行の集合に再利用 | FAIL | `test_d71_01_a_seal_is_never_reused_...` |
| 重複・seal の後の呼び出しが action を実行 | action の計数 0 | `test_d71_02_a_duplicate_invocation_...`、`..._after_the_seal_...` |
| 実の sandbox の実行を reserve と表示（承認と label の両方） | 境界は sandbox_run、受入は FAIL | `test_d71_02_the_operation_is_...`、`test_d71_02_fc08_with_a_reserve_...`（A）、`test_d72_b_lifecycle.py::test_d71_02_fc08_approved_and_labelled_reserve_...`（B） |
| 最後の P1 の読み取りが保護の外、例外が run を終わらせない | 保護の中、失敗は記録、run は終わる | `test_d72_b_lifecycle.py::test_d71_04_*` |
| 不正な時計の証拠が replay で PASS | FAIL | `test_d71_05_clock_substitution_is_never_pass` |
| UNCONFIRMED の finalization が replay で PASS | UNCONFIRMED | `test_d71_05_an_unconfirmed_finalization_...` |
| attempt_head が ledger の位置の重複 | 拒否（「not P1's journal」） | `test_d72_a_p1.py::test_d71_06_the_old_attempt_head_is_refused` |
| 移動で DIAG-01 の replay が失敗 | 二つの別の場所で PASS | `test_d72_a_diag.py::test_d71_07_relocation_...` |
| 承認された digest と別の run の証拠 | FAIL | `test_d72_a_formal.py::test_d71_08_an_approved_digest_...` |

組み合わせ：重複と seal（`test_d71_02_duplicate_plus_sealed_...`）、部分の操作と中断した収集（`test_d71_02_partial_operation_plus_interrupted_...`）、最後の読み取りの例外と緊急の停止（`test_d71_04_final_reading_failure_with_an_emergency_fails`）、承認された digest と差し替えた証拠（`test_d71_08_*`）、移動した証拠と内容の改ざん（`test_d71_07_tampered_content_after_relocation_...`）、不正な時計と失敗した finalization（`test_d71_05_invalid_clock_plus_failed_finalization`）。

## 3. W13〜W16 の再利用と出所

| 出所 | 再利用 | 限界 |
|---|---|---|
| W13 `8494cd0`（`e6_cases.py`、`e6_observations.py`、`e6_coordinator.py`） | `DiagnosticSource.evidence_identity`、`contained_diagnostic`、canonical の identity の hook（A に移植）、DIAG-01 の判定の延期（B に移植）。W13 の混在したコミットは A に cherry-pick していない | 内容の digest の結び付きは D72 で追加 |
| W14 `0d1282e`（`e6_launcher.py`） | export の保持を session に結ぶ考え方だけ（`VerifiedRun` の設計） | 試作のまま。コードは持ち込んでいない |
| W15 `421e0b9` | session のモデルを読んだ。収集者の識別や新しい鍵だけでは完全性の証明にならないので、連鎖の digest を seal に入れた | コードは持ち込んでいない |
| W16 `b263024`（`JournalFileP1Reader`） | 読み取りの形（`e6_p1_journal.py` に出所を記載）。W16 が ledger の位置を attempt_head に重ねていた欠陥は訂正 | 実の P1 の journal の場所と利用者は環境に依存 |

W14〜W16 の既存の試験が D71 への準拠を示すとは見なしていない。

## 4. 変えた期待（弱めたものはない）

- 一つの観測だけを署名し直す試験は、流れ全体を封じ直す（妥協した収集者のモデル）：`test_d68_a_population.py` の `_swap`、`test_d68_a_a_refusal_needs_its_evidence`。署名していない偽造は封じ直さずに渡す（`test_d68_a_a_legacy_unauthenticated_claim_is_refused`）。
- `test_d70_a_population.py`：件数を変えた seal は連鎖を保つ。P1 の journal と食い違う読み取りは「not P1's journal」で FAIL（以前の文言は「cost reservation was RELEASED」、古い final は UNCONFIRMED から FAIL）。
- `test_d68_a_population.py` の単体の試験は実の合成の P1 の journal（一つの attempt）を読む。
- `test_d70_a_independent.py` の正式な受入の 2 件は `VerifiedRun` を使う。
- canonical は整数の鍵を区別できる形（`\x00int:`）で受け入れる（以前は拒否。既存の digest は変わらない）。

## 5. P5-C

D71 は P5-C を、指定された局所の要件（上書きされる一つの liveness の記録、以前の版の DB を開く、四つの Phase 1 v3 の journal の fixture での既存の monitor）の範囲で独立に解決した。B の要件の一覧（101 行のまま）に記録し、`docs/e6/REQUIREMENT_TRACEABILITY.md` を再生成した。ISO-X と RES-3 のオーナーの判断の状態、必須の診断の保守的な分類は変えていない。行の数は試験の数ではない。

## 6. 確認の範囲（D70 の逸脱と D72）

- **D70 の記録の限界：** D70 の記録には命令の文はあるが、実効の UID、印の式（`-m`）、追加の選択の設定、試験のログ、JUnit の結果はない。除外の数（sandbox 56、simulation 34、e5 41、e6 3）に privileged は含まれていない。この環境の実効の UID は 0（root）で、`privileged` の試験は root では選ばれて実行される設定（`tests/conftest.py`）のため、D70 の全件の実行で privileged の試験が走った可能性があるが、**確認できない**（記録がない）。D70 の見出しの「非 root」は確認できない記述。全件は再実行していない。
- **D72：** 実効の UID は 0。すべての実行に `-m "not privileged and not sandbox and not simulation and not e5 and not e6"` を明示し、ファイルを明示して選んだ（全件は実行していない。実の e6 の印は呼んでいない）。選んだファイルに privileged・sandbox・e5・simulation の印がないことを確認した（`test_d59_e6_evidence.py` の一致は文字列の中だけ）。

| 命令（`uv run --offline python -B -m pytest -q -p no:cacheprovider -m "not privileged and not sandbox and not simulation and not e5 and not e6"` ＋ ファイル） | 結果 |
|---|---|
| A：`test_d72_a_{formal,diag,p1,stream}`、`test_d70_a_*`、`test_d68_a_*`、`test_d67_a_*`、`test_d65_corrections_{a,b}`、`test_d63_corrections_b`、`test_d61_corrections_b`、`test_d59_e6_evidence`、`test_e6_real_env`（18 ファイル） | 632 成功、3 除外（`e6`）、失敗・エラー・skip なし |
| B：`test_d6*_*`、`test_d7*_*`、`test_weekend_*`、`test_e6_real_env`、`test_d59_e6_evidence`（47 ファイル） | 1036 成功、3 除外（`e6`）、失敗・エラー・skip なし |
| うち D72 の新しい試験 | A：stream 29、P1 14、DIAG 7、formal 9（59）。B：lifecycle 21 |
| ruff check、ruff format --check、mypy、lint-imports | A・B とも合格（A 342 ファイル、B 380 ファイル、10 契約） |
| secret scan（各コミットの前の index と後の commit） | 0 件 |

一度、A の `9c2be5f` の元のコミットが ruff の指摘（PT012）を残して作られた。push の前に直して、その未 push のコミットを修正した（`--amend`、push していない履歴だけ）。

## 7. 依存

追加の依存、権限、ネットワーク、Docker・systemd・tracefs の操作、CI、実の e6 の印の実行はない。P1 の snapshot は一時的なディレクトリの合成の journal だけ。

## 8. 残る局所の欠けと環境の前提

- 局所：`DispatchMonitor` は同じプロセスの中の境界（合成）。実の境界（P2・DS の socket、Docker の作成）は環境に依存。`VerifiedRun` の anchor は合成で、呼び出し側が鍵を持てば作れる（権威の証明ではない）。lifecycle の時計の関係は合成の時計（offset 0）で確かめた。
- 環境：信頼された起動の部品、実の adapter、P1 の journal の実の場所と利用者、外部の緊急の停止、VM の外の保管、収集の鍵と anchor の配送、適格の確認。
- オーナー：RES-3 の実の基準、ISO-X の手順の作者、必須の診断の観測を持つケースの集合の最終化。

## Resumption (agent-facing)

1. Read `AGENTS.md`, `docs/STATUS.md`, this file, and the D72 section of `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md` on `dev/weekend-e6-development`.
2. Shared support files (`e6_observations`, `e6_cases`, `e6_trust`, `e6_harness`, `e6_p1_journal`) must stay byte-identical on A and B; change them on A first and cherry-pick with `-x`.
3. Always run tests with an explicit marker expression excluding privileged, sandbox, simulation, e5 and e6 (the container runs as UID 0), on explicitly selected files.
4. D72 is not independently accepted; D73 is the next review.
