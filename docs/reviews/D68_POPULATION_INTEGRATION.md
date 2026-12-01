# D68：承認された母集団の三つの区分と、環境に依存しない統合（共通の層）

> 文書の状態：**DRAFT**（D67 と D68 の合同の独立の再審査を待つ）　作成：2026-12-01　根拠：D68（オーナーの指示と判断）
>
> **主張しないこと：**
> - D66 の指摘の解消、D67・D68 の受入は、この文書では判定しません。
> - 実環境での実行、環境の適格の確認、実の CPU の強制は主張しません。数値はすべて合成のものとして明示します。
> - 信頼された起動の部品と、別に信頼された書き出しの digest の出所は実装されていません（7 章）。
>
> **この文書の範囲：** D68-A（`impl/phase-2-evaluation` の共通の層）。D68-B（`dev/weekend-e6-development` の FC-08・受付の試み・判定のケース・終了処理・統合）は、そのブランチの `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md`。
>
> **変わらないこと：** E-5 の正式な受入。厳密な DL-1 の B と H。識別に結び付いた強制、永続の登録と開始の確認、永続化の失敗の後の強制、未確認の終了の間の受付の拒否、OUTCOME_UNKNOWN と費用の保留、最初の試みを証明できない J2 の UNCONFIRMED、過去の記録の互換、SC-1・SC-2 の保留、承認された実行の一覧は空。古い systemd の配置の可用性の限界は、開発の間の暫定の許容で、恒久の製品の契約としては受け入れていない。**製品のコード（`src/`）は変えていない。**

## 1. 開始と終了

| 項目 | 値 |
|---|---|
| 開始 | `e999321dc2ee32da8b97c293246cd3724294fa02`（リモートと一致、作業ツリーはきれい） |
| 履歴の審査の対象（変えない） | D65 `0bf3778`、W1〜W12 `d3bfe1e` |
| D67 の対応 | `7d06860→985e2e5`、`5d69ffd→84ce6cd`、`1a3ef61→dd81fbf`、`e999321→7d92e5c`（patch-id が同じ）。A は B の祖先ではない（cherry-pick のため） |
| D68-A1・A2 | `7dc71b3` |
| D68-A3・A4 の試験 | `15eaa73` |
| D68-A5 | この文書のコミット |

## 2. 承認された母集団の三つの区分（オーナーの判断）

RunSpec に任意の追加の鍵 `population` を置きます（追加。無い RunSpec は D67 の振る舞いのまま：manifest の各受付が固定の実行）。

| 区分 | 対象（ケースの要件で決まる。実行の主体は選べない） | 前もって分かるもの | 照合 |
|---|---|---|---|
| A 固定（`fixed`） | FC-01〜07・09、SV-01〜04、RS-01、J-01、C-01 | ケース、受付、実行の識別 | manifest の受付を一対一。D67 の照合をそのまま |
| B 動的な割り当て（`dynamic`） | FC-08（P1 が承認された操作の中で受付を作る） | ケース、承認された attempt か割り当ての識別 | 生成された受付を、承認された有限の枠に、認証された記録から一度だけ結び付ける |
| C 受付に依らない（`independent`） | IB-01、ISO-*、RES-PIDS・RES-MEM・RES-CPU、DIAG-01、DQ-8-TMPFS・DQ-8-NOEXEC | 承認された一意の case instance、必要な元の証拠、実行の上限 | 偽の受付を作らない。元の証拠を判定器で判定 |

区分は `e6_evidence.category_of` が固定し、RunSpec の読み込みで違う区分を拒否します。

## 3. 動的な割り当てと条件付きの枠（D68-A1）

各枠（`allocations`）は、run（RunSpec の run）、case instance、枠の識別、結び付け（`attempt_id` か `receipt_id` のどちらか一つ）、操作、段階、期待（受付か拒否）、必須か条件付き、許す副作用、母集団の期待、後始末と費用の保留の期待、必要な証拠を持ちます。最大の割り当ての数は、各 instance の `max_allocations`（その枠の数と一致が必要）。

- **結び付け**は認証された主記録だけから導きます（`link_allocations`）：`attempt_id` の枠は、その attempt を名付ける登録の事象、`receipt_id` の枠は、その受付の事象。呼び出し側の主張は使いません。
- **拒否**：承認されない割り当て、枠の識別の重複、枠の二度の消費、二つの枠が同じ受付、他のケースの attempt（固定の受付の attempt・受付の結び付けは読み込みで拒否、実行の時は「固定の受付を主張」で FAIL）、別の run・段階・操作、記録の範囲の外の位置、生成された受付の照合からの漏れ（`judge_population` が manifest の外として FAIL）。
- **観測**（`AllocationObservation`）は、拒否か受付か、前後の主記録の位置だけ。拒否を主張して、その範囲に新しい受付が現れれば FAIL。受付を主張して、結び付いた受付がその範囲に現れなければ FAIL。
- **使われない枠**：拒否を期待する枠は、観測（拒否、範囲に新しい受付なし）が必要。無ければ UNCONFIRMED（「使われない枠」は自動では PASS にならない）。受付を期待する条件付きの枠が使われないときも、拒否を示す観測が要る。必須の枠が作られなければ UNCONFIRMED、拒否されれば FAIL。
- **予期しない受付**は、その予約を後始末しても FAIL。失敗や未確認の操作は、枠を取り消しても消えない（生成された受付は必ず母集団として判定）。
- **費用の保留**（`cost_retained`）：その attempt の P1 の結果が OUTCOME_UNKNOWN、予約が UNKNOWN であること。RELEASED は FAIL、結果が無ければ UNCONFIRMED。

## 4. 共通の受入の照合（D68-A2）

`accept_e6` の中で `reconcile_instances` が、辞書や集合にする前に照合します：重複の受付・instance・観測・trace の窓は FAIL。各実行は承認された instance を名付ける。固定は受付を一対一、動的は承認された割り当てが作った受付（記録から）、受付に依らない実行は元の証拠で判定（`Verdict` を証拠として渡すと FAIL）。各 instance の実行の欠けは UNCONFIRMED（使われない条件付きの枠とは区別）。各受付の停止の episode と最終の状態は、実効の母集団（manifest の受付と結び付いた受付）で `judge_population` が判定。D67-A の訂正（重なる承認済みの停止の帰属、trace の生存期間の検査）はそのまま。外側の調整役は唯一の防御ではありません（負の試験は `accept_e6` を直接呼ぶ）。

## 5. 承認された run と終了処理の上限（D68-A3）

任意の追加の鍵 `run_bounds`：`total_s`、`preparation_s`、`finalization`（ケースと同じ上限の形。区分は `non_destructive` だけ：作業や副作用を作らない）、`external_protection`（`required` だけ）。全体は、準備、承認された各ケースの実行（固定は受付ごと、動的と受付に依らない instance は一つずつ）の時間、終了処理の和以上でなければ拒否。`verify_unchanged` が変更を検出します。`run_bounds` の無い RunSpec は読み込めますが、調整役は実行を拒否します（D68-B）。実環境の値は決めていません（試験の値は合成）。

## 6. CPU の証拠の契約（D68-A4、RES-3）

`e6_independent.judge_cpu`：実際の quota と period（承認された CPU の数と一致）、承認された作業の識別、承認された有限の測定の窓（不確かさの範囲で一致）、各試行の前後の使用と throttling の counter（減らない、throttled ≤ periods、throttled の時間 ≤ 窓）、使用 ≤ 承認された上限×（窓＋不確かさ）×（1＋許容）、承認された試行の数、run と環境の結び付き、測定の出所、負でない不確かさ。設定された制限（`configured`）と観測された強制（`enforcement_observed`：全試行で throttling）を分けて返します。承認された許容・作業・試行の数が無ければ UNCONFIRMED（blocked）。`synthetic` の基準は合成の判定器の試験でだけ PASS し、`accept_e6` では常に UNCONFIRMED（資格にならない）。実の CPU の強制は主張しません。

## 7. 信頼された外部の出所（未実装、環境に依存）

| 値 | 必要な信頼された出所 | 今 |
|---|---|---|
| 期待する V | 実行の主体の外の信頼された起動の部品（オーナーの管理） | 無い。実の入口は `E6_NO_TRUSTED_LAUNCHER` で拒否 |
| 実行の E | 同上（`TrustAnchor`） | 同上 |
| 承認された RunSpec の digest | 同上と、V の承認の一覧（今は空） | 実の digest は追加していない |
| 実際の環境の設定 | 環境の適格の確認（承認された設定の digest） | 未実施 |
| 信頼された書き出しの digest | 書き出しの後に別の経路で記録される値（起動の部品かオーナーの記録） | 無い。合成の試験は別の経路の代わり |

合成の fixture は、実の承認と明確に区別します（試験の中だけで承認し、`e6_approved_runs.py` は空）。

## 8. 互換と限界

- `population`・`run_bounds` の無い RunSpec：D67 の照合と判定のまま（既存の回帰試験はすべて成功）。`population` の無い RunSpec に割り当てや受付に依らない実行を渡すと FAIL。
- 拒否の観測そのものは、主記録に拒否の事象が無いため、harness の観測（と記録の範囲に新しい受付が無いこと）で示します。
- 合成の母集団の run（`harness.population_run`）は動的な区分を含みません（実の P1・broker・DS の FC-08 は D68-B）。共通の層の動的な照合は、合成の記録の事象で試験しています。

## 9. 手元の確認（非 root、Docker・systemd・ネットワークなし）

| 命令 | 結果 |
|---|---|
| `uv run --offline python -B -m pytest -q -p no:cacheprovider tests/unit/test_d68_a_population.py tests/unit/test_d68_a_bounds_cpu.py tests/unit/test_d67_a_identity.py tests/unit/test_d67_a_population.py tests/unit/test_d67_a_trace.py tests/unit/test_d65_corrections_b.py tests/unit/test_d65_corrections_a.py tests/unit/test_d63_corrections_b.py tests/unit/test_d61_corrections_b.py tests/unit/test_d59_e6_evidence.py tests/unit/test_e6_real_env.py` | 476 成功、3 除外（`e6`）、失敗・エラー・skip なし |
| うち `test_d68_a_population.py` / `test_d68_a_bounds_cpu.py` | 57 / 39 成功 |
| `uv run --offline ruff check .`、`ruff format --check .` | 合格（331 ファイル） |
| `uv run --offline mypy` | 合格（331 ファイル） |
| `PYTHONPATH=src uv run --offline lint-imports` | 10 契約を維持 |
| `python3 -I tools/secret_scan.py --mode index` / `--mode commit --rev HEAD`（各コミット） | 0 件 |

変えた既存の試験の期待：なし（D68-A は追加だけ）。全件の pytest は実行していません。最終の正式な試験の数は決めていません。

## 10. 残る判断と次の作業

- オーナー：RES-3 の実の許容・作業・試行の数、実の run と終了処理の上限の値、信頼された起動の部品と書き出しの digest の出所。
- 次：D68-B（共通の訂正の cherry-pick、FC-08 の統合、受付の試み、判定のケース、終了処理、統合の検証、対応表）。その後、D67 と D68 の合同の独立の再審査。
