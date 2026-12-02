# D74：D73 の指摘への限定した訂正（共通の記録）

> 文書の状態：**DRAFT**（独立の審査を受けていない。次の審査は D75）　作成：2026-12-02　根拠：オーナーの指示「D74 Limited Correction Sprint」
>
> **主張しないこと：** 独立の受入、実環境の実行、実の信頼された起動の部品、正式な E-6 の適格の確認。信頼の出所と鍵はすべて合成。D73 の pytest の実行は収集の前に阻まれたので、下の試験の結果は開発の側の報告であり、独立に確認されたものではない。
>
> **変わらないこと：** E-5 は正式に受入済み。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実の実行はない。`E6_NO_TRUSTED_LAUNCHER` は実の入口で保つ。`src/`、主記録の形式、参照のブランチ（`39d929f`）は変えていない。

## 0. 開始と終了

| 項目 | 値 |
|---|---|
| A `impl/phase-2-evaluation` | 開始 `53cb2941a055a701c2d67a04a9d6b5bf368370f7`。コミット `43c3c53`（共通の訂正）、この記録のコミット |
| B `dev/weekend-e6-development` | 開始 `1c0f04c6bb8c3de0c54a5c04a727003072cdf753`。`24bc0b3`（← A `43c3c53`、`cherry-pick -x`）、`6284d1c`（B 固有）、記録のコミット |
| 共通のファイル | `e6_observations`、`e6_cases`、`e6_trust`、`e6_harness`、`e6_p1_journal` は A と B で同じバイト列（SHA-256 で確認） |
| 環境 | 実効の UID 0、uv の venv の Python 3.12.3、pytest 9.2.0、`uv lock --offline --check` は一致。追加の導入とネットワークの利用はない |

## 1. 指摘ごとの扱い

| 指摘 | 元の場所 | 訂正 | 場所 |
|---|---|---|---|
| D73-01 HIGH 実の dispatch の前の認可 | `e6_observations.py:317,332`、`e6_coordinator.py:889` | `DispatchMonitor` を認可する境界にした。一つの `DispatchAuthorization`（承認された操作、順序と回数を持つ明示の plan、記録から導く phase、事前に分かる target）を、境界で実の method の前に検証して消費する。順序と重複を保ち、包含（subsumes）と集合への変換をやめた。認可は承認された slot から作る（`slot_authorization`）。境界の拒否は受入で FAIL。B：FC-08 の境界（`reserve`、sandbox の `start`）、動的な操作、承認された slot の probe、fixture の準備は明示の認可 | A（共通）、B |
| D73-02 MEDIUM 収集と符号化の上限 | `e6_observations.py:124,171,190,372` | dispatch の前に、観測の最大と seal の分の流れのバイトを予約する。canonical の大きさは JSON の escape と構造の括弧・区切り・鍵を正確に数え、`encode` は上限を超えない。整数の鍵は変換の前に bit 長を確かめる。集めきれない事実は実の結果と `evidence_error` で残す | A（共通） |
| D73-03 HIGH 実行全体の lifecycle と期限 | `e6_lifecycle.py:48,125,139,152,164`、`e6_coordinator.py:560` | 承認された母集団から必要な lifecycle を導き、ちょうど一度ずつ求める。token、既知の緊急の状態、検証された clean-up、disarm の前の clean-up（実の呼び出しの時刻）を求める。run の観測は二つの時計を一点で読み、元の開始を記録する。絶対の期限、作業の上限（finalization の予備を残す）、finalization の開始の上限を確かめる | B |
| D73-04 HIGH SQL の snapshot の復元 | `e6_p1_journal.py:118,125` | snapshot は構造化された JSON のデータ。製品の固定の `SCHEMA_DDL` と版でだけ作り、表と列が schema と完全に一致すること、各値が有界な素の値であることを確かめ、parameterized の INSERT で入れる。書き出された文は実行しない。未知の表・欠けた表・余分な列・不正な値・別の版は拒否 | A（共通）、B（export） |
| D73-05 MEDIUM VerifiedRun の権威 | `e6_trust.py:156,158,166` | `verify_run` は承認された入力のバイトを自ら読み（`read_verified`）、自らの保持した export の digest で、固定の replay（`REPLAY_MODULE`）を export に対して実行し、その再構成した証拠と判定から束を作る。呼び出し側の digest の写像、replay の callback、判定は受け取らない。replay の実装がなければ束を拒否する。束は検証した入力も結ぶ | A（共通）、B（replay が証拠を返す） |
| D73-06 MEDIUM canonical の衝突 | `e6_observations.py:169–178` | 型付きの canonical（版 2）：予約の鍵 `"\x00t"` で bytes・path・identity・dataclass・set を示し、`"\x00"` で始まる文字の鍵は `"\x00s:"` で、整数の鍵は `"\x00i:"` で表す。MAC の domain を v2 にした（版 1 の形を読み替えない） | A（共通） |

## 2. 以前の振る舞い（凍結の基準での再現）と訂正後

基準 A `53cb294`・B `1c0f04c` の一時的な detached の作業ツリーで確かめた（D73-04 は静的な確認だけ。敵対的な SQL は実行していない）。

| 反例 | 基準での結果 | 訂正後（試験） |
|---|---|---|
| expected=reserve で sandbox_run が実行された | 実行された（True） | 境界で拒否、動作の計数 0（`test_d74_a_shared.py::test_d73_01_expected_reserve_never_runs_a_sandbox`） |
| 二つの reserve が一つの操作にまとめられた | まとめられた | 二つ目は拒否、順序と回数を記録（`..._two_reserves_are_never_collapsed_into_one`） |
| 誤った during_stop の認可で reserve・sandbox_run・reserve が実行された | （D73 の報告） | 最初の dispatch から拒否、計数 0（`..._a_wrong_phase_dispatches_nothing`） |
| `max_stream_bytes=1` でも action が実行された | 実行された | dispatch の前に拒否（`test_d73_02_no_stream_capacity_means_no_dispatch`） |
| 100 個の NUL が `max_total_bytes=102` で 602 バイト | 602 | 拒否、境界ちょうどと 1 超え（`..._escapes_and_structure_are_counted_exactly`） |
| 巨大な整数の鍵で ValueError | ValueError | `ObservationError`（`..._oversized_integer_key_...`） |
| FC-08 の case の lifecycle を除いて封じ直しても PASS | PASS | PASS にならない（B `test_d74_b_lifecycle_formal.py::test_d73_03_a_removed_case_lifecycle_...`） |
| token と緊急の状態を None にしても PASS | PASS | PASS にならない（`..._unknown_token_or_emergency_...`） |
| 開始 0 秒、最初の観測 10 秒、上限の 1 秒後に完了しても PASS | PASS（FC-08 の承認された上限 600 秒、完了 601 秒で再現） | FAIL（`..._the_original_start_fixes_the_deadline`） |
| `from_dump` が書き出された SQL を実行 | 静的な確認（`executescript`） | 文を実行しない（`test_d73_04_*`） |
| 呼び出し側の入力の写像と replay の callback を受け付けた | 受け付けた（引数がある） | 引数がない、replay の実装がなければ拒否、B で実の replay（`test_d73_05_*`） |
| 整数の鍵 1 と NUL＋`int:1` の文字の鍵の digest が同じ | 同じ | 異なる（`test_d73_06_*`） |

指示された組み合わせ：誤った操作と足りない証拠の容量、繰り返しの invocation と入れ子の dispatch、保護の証拠の欠けと成功したケース、遅れた時計の観測と失敗した finalization、差し替えた export と作られた replay の結果、canonical の衝突と認証された証拠の差し替え。すべて試験にした（A の `test_d74_a_shared.py`、B の `test_d74_b_lifecycle_formal.py`）。

## 3. 試験（実効の UID 0。すべてに `-m "not privileged and not sandbox and not simulation and not e5 and not e6"`）

選んだファイルに privileged・sandbox・e5・simulation の印がないことを実行の前に確かめた（一致なし）。全件と実の e6 の印は実行していない。

| 命令（`uv run --offline python -B -m pytest -q -p no:cacheprovider -m "<上の式>"` ＋ ファイル） | 結果 |
|---|---|
| A：`test_d74_a_shared.py`、`test_d72_a_{formal,diag,p1,stream}.py`、`test_d70_a_{population,independent,mutations}.py`、`test_d68_a_{population,bounds_cpu}.py`、`test_d67_a_{identity,population,trace}.py`、`test_d65_corrections_{a,b}.py`、`test_d63_corrections_b.py`、`test_d61_corrections_b.py`、`test_d59_e6_evidence.py`、`test_e6_real_env.py`（19 ファイル） | 653 成功、3 除外（`e6`）、失敗・エラー・skip なし |
| B：`test_d6*_*.py`、`test_d7*_*.py`、`test_weekend_*.py`、`test_e6_real_env.py`、`test_d59_e6_evidence.py`（45 ファイル） | 1067 成功、3 除外（`e6`）、失敗・エラー・skip なし |
| D74 の新しい試験 | A（共通）`test_d74_a_shared.py` 23、B `test_d74_b_lifecycle_formal.py` 10 |
| ruff check、ruff format --check、mypy、lint-imports、secret scan | A・B とも各コミットの前に合格（A 343、B 382 ファイル、10 契約、秘密 0 件） |

## 4. 変えた期待（同等以上の置き換え）

- D69-02 の 3 件（`test_d70_a_population.py`）、`test_d69_01_a_receipt_beyond_...`、`test_d68_a_an_unapproved_allocation_fails`、B の `test_d68_b2_an_unexpected_admission_fails`：以前は実行の後で「別の操作」「別の phase」「承認の外の receipt」「新しい作業の受付」を見つけていた。今は境界で dispatch の前に拒否される（防ぐ）ので、理由は「the boundary refused」や「not in the authorized phase」。結果は FAIL のまま。
- `test_d72_a_stream.py` の D71-02 の試験：label と callback の代わりに認可。拒否は例外ではなく、拒否の観測で示し、動作の計数 0 を確かめる。
- `test_d70_a_independent.py::test_d70_canonical_forms_are_bounded`：bytes の canonical は型付きの形（版 2）。
- `test_d72_a_formal.py`、`test_d70_a_independent.py` の正式な受入の 2 件：共通の試験では replay の実装を明示的に外して拒否を示す。束を使う正の経路と全ての関門は B の `test_d74_b_lifecycle_formal.py` で、実の export と replay で試す（より強い）。
- B の `test_d72_b_lifecycle.py` の D71-02 の 3 件と時計の試験：境界での拒否、新しい時計の項目（`run_start_ns`、`run_clock_now_ns`、`collector_now_ns`）。
- B の `test_d68_b2_a_substituted_receipt_fails`：同じ差し替えが、観測の receipt を記録に結び付ける所で先に見つかる場合も受け入れる（どちらの理由でも FAIL）。

削除・skip した試験はない。

## 5. 要件の一覧と P5-C

101 行の要件の一覧と、D71 が局所の要件の範囲で解決した P5-C は変えていない。

**D72 の B のファイルの数の訂正：** D72 の共通の記録（`D72_D71_CORRECTIONS.md` の6章）は B の選択を「47 ファイル」と書いたが、独立に確かめられた選択は 43 ファイルだった（B の記録は 43）。47 は誤り。欠けた過去の実行の証拠は補わない。

## 6. 依存と範囲

追加の依存、権限、ネットワーク、Docker・systemd・tracefs、CI、実の e6 の印、E-5 の再実行はない。`src/` と `.github/` は変えていない。workflow は `workflow_dispatch` だけ（push では起動しない）。

## 7. 残る限界と前提

- D73-01：境界は同じプロセスの中の合成。目標の識別は事前に分かる場合だけ固定（FC-08 で作られる receipt は事前に分からない）。B の FakeE6World（動的な操作のない偽の世界）には境界がない。
- D73-03：保護の時刻は coordinator の `_Tracked` が見た実の呼び出しの時刻（外部の停止の部品の証拠ではない）。実環境の時間の閾値は決めていない。
- D73-04：snapshot の行の数と値の大きさの上限は合成の局所の値。
- D73-05：anchor は合成。replay の実装は B にあり、A では束を作れない（拒否）。
- 環境：信頼された起動の部品、実の adapter、外部の緊急の停止、VM の外の保管、鍵と anchor の配送、適格の確認。オーナー：RES-3 の実の基準、ISO-X の手順の作者。

## Resumption (agent-facing)

1. Read `AGENTS.md`, `docs/STATUS.md`, this file and the D74 section of `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md` on B.
2. Every dispatch through a monitored boundary needs an open `DispatchAuthorization` (approved slot via `slot_authorization`, or an explicit fixture/probe authorization).
3. Keep shared files byte-identical on A and B (change on A, `cherry-pick -x`).
4. Run tests only with the explicit marker expression above (UID 0) on explicitly selected files.
