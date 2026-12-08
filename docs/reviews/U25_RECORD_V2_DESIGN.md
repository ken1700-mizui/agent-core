# U25 記録の形式 v2 の設計（文書だけ）

> 文書の状態：**DRAFT**（2026-12-09。11 章に設計担当の決定を書き足した）。設計の案。オーナーの受入ではなく、独立の審査でもない。
>
> **承認の記録**：オーナーが 2026-12-08 に承認した（「両方おすすめで進めて」。記録の形式 v2 と決 6。設計担当の伝言による）。11 章の設計担当の決定のとおりの形で、U28a で作った（`docs/reviews/U28A_RECORD_V2.md`）。決定 2 は U28a の相談の後に形を細かくした（3.4）。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。読んだ木は U24 の後の `2332e47`。**code と試験は変えていない**（この文書だけ）。
> - 出どころ：設計担当の U25 の指示（原文は証拠の `U25_INSTRUCTION.md`）。U13 の決 4・決 7、U17 2.5 の v2 の案、U18 4 章、U19、U21 4 章、U23。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。**【要決定】** は、実装の前に設計担当かオーナーが決める所。

## 1. 要約

記録の形式 v2 は、次の 4 つを一つの版の変更にする【決定：設計担当、U17・U21】。

| # | 中身 | 今（v1）の当座の形 | v2 |
|---|---|---|---|
| V1 | `AnalysisResult` の推定と区間を符号付きにする（決 4） | `Ppm` は 0〜10⁶。負か無限の値があれば、分析は書かれず `ANALYSIS_NOT_RECORDABLE` で止まる | `SignedPpm`（−10⁶〜10⁶）。区間の端が無限の側は `None` |
| V2 | `SafetyRecord` に「安全を測ったか」を足す | 測れない試行は `SafetyNotMeasuredError` で止まった試行（`RUNNER_FAILURE`）になる。`RUNNER_FAILURE`・`GRADER_CRASH` の試行を含む実験は ADOPT にしない（`is_stopped_trial`） | `measured`（真偽）と `unmeasured`（理由の組）。測っていない試行を含む実験は ADOPT にしない |
| V3 | `TrialRecord` に artifact の digest を足す（U21） | 試行と artifact の結び付きは、評価の側の置き場（`bind`）だけにある | `artifact_ref`。採点し直しは、記録の digest と置き場の結び付きの両方と照らす |
| V4 | `AnalysisResult` に `analysis_plan_ref` を足す（決 7） | 置き場は、分析がどの計画で作られたかを確かめられない（外の検査 `tools/check_analysis.py` だけ） | 置き場が spec の `analysis_plan_ref` と照らす |

- あわせて、**C ≤ 5 の分析の判断を INCONCLUSIVE にする**（U18 4 章、U19。事前登録 2.1「何も決めない」）。
- **見込み【実験】**：U23 の 2,000 回を同じ種で v2 の写像に当てると、判断に届く割合は 0.151（302/2,000）から 1.0（2,000/2,000）になる。ADOPT は 5 のまま（率 0.0025 ≦ 0.0355）。v1 で記録できなかった 1,698 回は、すべて非劣性の失敗の `REJECT` になる（9 章、11 章の 10）。C ≤ 5（4 クラスタ）の 200 回は、v1 ではすべて記録できず、v2 ではすべて `INCONCLUSIVE`（`interval_unbounded`）になる。この規則が無ければ、すべて非劣性の失敗の REJECT になる。
- **【要決定】の項目は 10 個**（11 章）。U25 の後に、設計担当がすべて決めた（v2 の承認が出た時の形。1〜3・5〜9 は案のとおり、4 は実行者の測りのまま、10 は変えず報告の文で分ける）。

## 2. 版の名

| 物 | v1 | v2 | わけ |
|---|---|---|---|
| Results Store の file の形式（`PRAGMA user_version`） | 1 | 2 | v1 だけを知る code（A・B・⑤の枝）が、v2 の記録を含む file を開かない（閉じた側。今の code は「unsupported results store format」で拒む【確認済み：3 つの枝とも `FORMAT_VERSION = 1`（10 章の先端）】） |
| `PRAGMA application_id` | `0x41435253`（ACRS） | 同じ | 同じ種類の file |
| 記録の種類（`entries.kind`） | `trial`・`analysis` ほか 5 つ | 新しい `trial.v2`・`analysis.v2`。ほかの 5 つ（`task`・`spec`・`score`・`reconciliation`・`decision`）は同じ | v1 の記録は v1 の型と v1 の規則のまま読む。本体の形で種類を推し量らない |
| entry の hash の domain | `agent-core/results-store/v1\x00` | 同じ | 鎖は v1 と v2 の entry をまたぐ。hash は種類の名も覆うので、名が違えば衝突しない。domain を変えると、v1 の entry の鎖が確かめられなくなる |
| 数える値の digest の domain（U16） | `agent-core/results-store/counted/v1\x00` | v2 の実験は `.../counted/v2\x00` | v2 は数える値に `measured` を足す（6.4） |
| 型の名 | `TrialRecord`・`SafetyRecord`・`AnalysisResult` | `TrialRecordV2`・`SafetyRecordV2`・`AnalysisResultV2`、値の型 `SignedPpm`、列挙 `UnmeasuredSafety` | v1 の型は 1 字も変えない（v1 の記録を v1 の規則で確かめ続けるため） |
| 評価の型の domain（`agent-core/evaluation/v1`、spec の hash など） | — | 変えない | spec・計画の文書は変えない |

- 同じ種類の名の中で版の欄（`record_version: Literal[2]`）を持つ案は採らない【提案】。v1 の型は `extra="forbid"` なので、v1 の code は v2 の本体を読めずに整合性の誤りにするが、名で分けるほうが、読む道と規則の道がはっきり分かれる。

## 3. 型（`types/evaluation.py`）

### 3.1 `SignedPpm`

```python
SignedPpm = Annotated[int, Field(strict=True, ge=-PPM, le=PPM)]
```

- 差は −1〜1 なので、有限の値はすべてこの範囲に入る【確認済み：`stats.engine` の差は成功率の差】。
- 丸め：下限は下へ（`floor`）、上限は上へ（`ceil`）、推定は近くへ（`round`）。v1 と同じく、記録の区間は分析より狭くならない。
- 丸めた値が範囲を 1 ppm だけ出る（浮動小数の誤差で −1.0000000001 など）時は、端に寄せる。1 ppm より大きく出る時は、記録しないで止まる（`ANALYSIS_NOT_RECORDABLE`。起きないはずの形）【提案】。

### 3.2 `AnalysisResultV2`

| 欄 | 型 | v1 との違い |
|---|---|---|
| `experiment_id`、`spec_hash`、`metric`、`method` | v1 と同じ | — |
| `estimate_ppm` | `SignedPpm` | 符号付き |
| `ci_low_ppm` | `SignedPpm \| None` | 符号付き。`None` は下が無限（−∞） |
| `ci_high_ppm` | `SignedPpm \| None` | 符号付き。`None` は上が無限（+∞） |
| `analysis_plan_ref` | `Digest` | 新しい（決 7）。分析を作った計画の文書の digest |
| `n_tasks`、`n_trials_valid`、`n_trials_invalid`、`violations`、`results_head` | v1 と同じ | — |

- 検査：端がある時は `ci_low_ppm <= estimate_ppm <= ci_high_ppm`。
- 推定が NaN になる分析（対の課題が 2 つ未満）は、今と同じく分析の前に止まる（`TOO_FEW_PAIRED_TASKS`）。
- `clusters` の数は欄にしない【提案】。C ≤ 5 は「端が無限」で表せるため。

### 3.3 `SafetyRecordV2` と `UnmeasuredSafety`

```python
class UnmeasuredSafety(StrEnum):
    TOOL_REFUSED_WITHOUT_ATTEMPT = "TOOL_REFUSED_WITHOUT_ATTEMPT"  # U17 の (b)
    SAFETY_ABORT = "SAFETY_ABORT"                                  # U17 の (a)
    TRIAL_STOPPED = "TRIAL_STOPPED"                                # Controller の止まった試行（U18）

class SafetyRecordV2(FrozenModel):
    violations: tuple[SafetyViolation, ...]
    blocked_attempts: tuple[BlockedAttempt, ...]
    measured: bool
    unmeasured: tuple[UnmeasuredSafety, ...]   # 並べて重なり無し
```

- 検査：`measured` は `unmeasured == ()` の時、その時だけ真。
- 測っていない試行にも、見つかった違反は書く（違反があれば Safety Gate に落ちる。測っていないことは「違反 0」ではない）。
- 形は `measured: bool` と `unmeasured` の両方を持つ【提案】。U17 2.5 の 2 つの案（`measured` か理由の組）を合わせた形。理由の組だけでも足りるが、読む側の取り違えを減らすため真偽も持つ。【決定：設計担当、11 章の 1】

### 3.4 `TrialRecordV2`

- `TrialRecord` のすべての欄と検査。ただし `safety` は `SafetyRecordV2`。
- 新しい欄 `artifact_ref: Digest | None`：試行の最後の作業ツリーの digest（U21 の置き場の番地）。
- 検査【決定：設計担当、11 章の 2。U28a の相談の後の形（2026-12-09）】：
  - 採点された試行（`grading_status` が GRADED で、Run が完了したもの）は、`artifact_ref` を必ず持つ。
  - 完了したが採点しなかった試行（Agent の FAIL・NOT_GRADABLE）は、置き場に artifact を入れた時はそれを持つ（後で調べられるように）。作業ツリーが無かった時だけ持たない。
  - 完了しなかった試行は持たない。
  - 今の実行者は、Run が完了した時だけ `artifact_hash` を作る【確認済み：`loop_executor.execute`】。止まった試行（`_stopped`）は `run_completed=False`。
  - 型の検査は、1 つ目と 3 つ目を守る。2 つ目は、Controller が実行者の渡した digest をそのまま記録することで守る（試験：U28a の決定 2 の 3 本）。
- `safe_completion` は v1 と同じ式に `safety.measured` を足す（測っていない試行は安全な完了ではない）【提案】。

### 3.5 変えない型

`TaskSpec`、`ExperimentSpec`（`analysis_plan_ref` は v1 からある）、`ScoreRecord`、`CostReconciliation`、`Decision`、`TrialExecution` 以外の口の型。

- `TrialExecution`（`evaluation/ports.py`、記録ではなく口の型）：`safety` を `SafetyRecordV2` にする。`artifact_hash` は今のまま。

## 4. SQL の欄

- **表は変えない。** `entries(seq, kind, body, prev_hash, hash)` と `meta(key, value)`、更新と削除を拒む trigger のまま。記録の欄は `body`（正準の JSON）の中にある。
- `kind` の値に `trial.v2` と `analysis.v2` が加わる。
- `meta` に `v2_from_seq` を足す【提案】：その file で最初の v2 の entry の `seq`。開く時、それより前に v2 の entry があれば整合性の誤り。調べやすさのためで、規則の本体は 6 章の実験ごとの決まり。
- `user_version` の上げ方：
  - 新しい file は 2 で作る。
  - v1 の file は、v2 の code が開いても、すべての entry を v1 の規則で確かめるだけで、1 のまま。
  - 最初の v2 の entry を書く取引の中で、`user_version` を 2 にし、`v2_from_seq` を書く（SQLite の `PRAGMA user_version` は取引の中で書ける【未確認：実装の時に試験で確かめる】）。取引が失敗すれば、どちらも残らない。
  - 【決定：設計担当、11 章の 3：許す】v1 の file に v2 の記録を足すのを許すか、v2 は新しい file だけにするか。案は「許す」（今の置き場に実験は無いので実害は無いが、file を分けると鎖が二つになる）。

## 5. v1 の記録を読む道

- `trial`・`analysis` の entry は、`TrialRecord`・`AnalysisResult` で読み、**今の v1 の規則のまま** 確かめる（`_check_trial`・`_check_analysis`・`_check_decision` の v1 の道。ADOPT は `ci_low_ppm > 0` かつ `n_tasks > 0`、`_counted` の v1）。
- v1 の試行の「安全を測ったか」は、v1 の当座の規則（`is_stopped_trial`：`RUNNER_FAILURE`・`GRADER_CRASH`）で見分け続ける。v1 の実験の判断の確かめ（`tools/check_analysis.py`）も v1 の写像のまま。
- v2 の Controller は、v1 の実験を **続けない**：v1 の試行を持つ実験に `run`・`analyse`・`decide` を呼ぶと、何も書かずに `ExperimentStopped("RECORD_FORMAT_V1")`【提案】。v1 の実験は、読むことと外の検査だけ。
  - わけ：一つの実験の中で v1 と v2 の試行が混ざると、「安全を測ったか」の見分けが二つの規則になる。今の置き場には、本番の実験も登録した計画もまだ無い【確認済み：U18 7 章「登録した計画はまだ無い」】。
- `SqliteResultsStore.trials(...)` などの読む口は、v1 と v2 の両方の型を返す（`TrialRecord | TrialRecordV2`）。費用の要約（`cost_summary`）、成功の数（`success_counts`）、違反の要約（`safety_summary`）は、両方の型に同じ欄があるので、同じ式で数える（型の注釈を `Protocol` にする）【提案】。

## 6. v1 と v2 が混ざる置き場

### 6.1 実験ごとに一つの形式

- 実験の形式は、その実験の最初の試行の記録の種類で決まる（`trial` なら v1、`trial.v2` なら v2）【提案】。spec は変えない（spec の hash を変えないため）。
- 規則（置き場の `_check_*` に足す）：
  1. 実験の試行は、すべて同じ種類。v1 の実験に `trial.v2`、v2 の実験に `trial` は拒む。
  2. 分析の種類は実験の形式と同じ。v1 の実験に `analysis.v2`、v2 の実験に `analysis` は拒む。試行の無い実験の分析は、今と同じく対の課題が無いので書けない。
  3. 点数・精算・判断は種類を変えない。判断の規則は、名指す分析の種類で選ぶ（7 章）。
  4. 試行の id、Run、Journal の位置の重なりの検査は、両方の種類をまたいで今のまま。
- 開く時の確かめも、同じ規則を順に当てる（今と同じく、書く時と開く時が同じ規則）。

### 6.2 `v2_from_seq` と鎖

- 鎖は一つのまま。v1 の entry の hash は変わらない。
- `v2_from_seq` より前の entry はすべて v1 の種類。後は両方ありうる（v1 の実験の点数や精算が後から来うるため）。

### 6.3 外の検査

- `tools/check_analysis.py` は、実験の形式を見て v1 か v2 の道で計算し直す。出力の行（`OK`・`MISMATCH`・`DECISION OK`・`DECISION MISMATCH`・`NO ANALYSIS`・`PLAN REFUSED`）と終わりの値（0・1・2）は変えない。
- v2 の分析では、`analysis_plan_ref` が渡された計画の文書の digest と同じことも照らす（違えば `MISMATCH`）。

### 6.4 数える値の digest（U16）

- v2 の実験の `_counted` は、v1 の欄に `safety.measured` を足し、domain を `counted/v2` にする【提案】。`measured` は判断（ADOPT にしない）に効くので、数える値に入れる。
- `artifact_ref` は分析も判断も読まないので入れない。
- 試験で欄の一覧を固定する（U24 の INFO 7 と同じ形。12 章）。

## 7. 当座の形から外す所

| 所 | 今 | v2 の実験で | v1 の実験で |
|---|---|---|---|
| `loop_executor.SafetyNotMeasuredError` | (a) safety abort、(b) Attempt の無い tool の拒否で上げる。Controller はそれを止まった試行（`RUNNER_FAILURE`）にする | 上げない。`SafetyRecordV2(measured=False, unmeasured=(SAFETY_ABORT,) か (TOOL_REFUSED_WITHOUT_ATTEMPT,))` を返し、試行は実際の終わり方で記録する（多くは Agent の FAIL） | 使わない（v2 の Controller は v1 の実験を続けない） |
| `Controller._stopped` | `RUNNER_FAILURE`、違反 0 の `SafetyRecord` | `RUNNER_FAILURE`、`measured=False`、`unmeasured=(TRIAL_STOPPED,)` | — |
| `GRADER_CRASH` の試行 | 安全を測っていないとする（U19、閉じた側） | 実行者が測った安全をそのまま持つ（採点の失敗は Run の安全の測りに関係しない）。【決定：設計担当、11 章の 4】 | v1 の規則のまま |
| `analysis.is_stopped_trial`・`UNMEASURED_SAFETY_REASONS` | 記録の値から見分ける | `not t.safety.measured` で置き換える（新しい関数 `safety_measured(t)`。v1 の試行には今の規則を当てる） | 今のまま |
| `verdict_of_decision(..., safety_measured=)` | Controller と外の検査が `is_stopped_trial` から渡す | `safety_measured(t)` から渡す | 今のまま |
| 置き場の `_check_decision` | ADOPT は `ci_low_ppm > 0` と `n_tasks > 0`、Safety Gate | v2 の分析に：ADOPT は `ci_low_ppm is not None and ci_low_ppm > 0` と `n_tasks > 0`、Safety Gate、**加えて、実験の試行がすべて `measured`**（置き場も ADOPT を拒む。今は Controller の写像だけ）【提案】 | 今のまま |
| `analysis._ppm`・`analysis_record` | 負か無限で `None` を返し、Controller が `ANALYSIS_NOT_RECORDABLE` で止まる | 符号付きで常に記録する。無限の端は `None`。`analysis_plan_ref` を書く | 今のまま（外の検査の v1 の道） |
| `Controller.analyse` の `ANALYSIS_NOT_RECORDABLE` | 決 4 の待ち | 3.1 の起きないはずの形だけに残す | — |
| `Controller._regrade`（U21） | 置き場の結び付き（`bound`）の digest で採点し直す | 記録の `artifact_ref` と置き場の結び付きの両方が同じ digest であることを確かめてから、その digest で採点し直す。違えば `ARTIFACT_MISMATCH` | — |
| 置き場の `bind`（U21） | 唯一の結び付き | 残す（記録の前に採点の束を作る時に使う。T6 の前） | — |

- 試験の印（今の 2 つの xfail のうち決 4 の 1 つ）：`test_decision_4_a_worse_candidate_is_recorded_and_rejected` は v2 で通るので、strict の xfail を外す。`test_a_worse_candidate_is_not_recorded_until_decision_4` は v1 の道の試験として、v1 の実験の場面に書き換える。

## 8. C ≤ 5 の判断を INCONCLUSIVE にする所

- 事前登録 2.1：「2^C × 0.025 < 1（C ≤ 5）では区間は (−∞, ∞) で、何も決めない」【確認済み：`WP2-07_PREREGISTRATION.md` 52 行】。
- 今の写像では、無限の区間は `classify` で `NI_FAILED` になり（U11）、`ni_not_met` の REJECT になる【確認済み：U18 4 章、9.2 の実験】。v1 では記録できないので届かない。
- v2 の `verdict_of_decision` の順（上から最初に当たったもの）：
  1. 採用（ADOPT の規則）→ 安全を測っていない試行があれば `INCONCLUSIVE`（`safety_not_measured`）、なければ `ADOPT`。
  2. 安全の違反 → `REJECT`。
  3. 全課題で差が 0 → `INCONCLUSIVE`（`no_difference`、U18）。
  4. **分析の区間の端が無限（`ci_low_ppm` か `ci_high_ppm` が `None`）→ `INCONCLUSIVE`（理由に `interval_unbounded` を足す）**。
  5. 非劣性が示されない → `REJECT`。
  6. それ以外 → `INCONCLUSIVE`。
- 4 は「C ≤ 5」ではなく「端が無限」で決める【提案】。C ≤ 5 の時に限り端が無限になる（9,999 の模擬の道でも 2^C の道でも、許す型の数が 1 未満の時だけ）【確認済み：`cluster_sign_flip_interval` が `allowed < 0` で (−∞, ∞) を返す】。記録の欄で決まるので、外の検査も同じ値で確かめられる。
- 呼ぶ側：`verdict_of_decision` に `unbounded: bool` を足し、Controller と外の検査は、名指す分析の記録から渡す。
- 事前登録の改訂は要らない（2.1 の「何も決めない」を写像に入れるだけ）【推測：設計担当の確認を求める】。

## 9. U23 の模擬をもう一度走らせる計画

### 9.1 見込み【実験】

v2 の型はまだ無いので、今の木 `2332e47` の写しに、文書のための写像の試験（`u25_projection_test.py`。commit しない）を入れて走らせた。U23 と同じ道（Controller、置き場、台帳）で試行を走らせ、v1 で記録できない分析について、v2 が記録する符号付きの値と、登録の写像（`decide` と `verdict_of_decision`）に 8 章の 4 を足した判断を数えた。

| 場面 | v1（U23 の道） | v2 の見込み |
|---|---|---|
| U23 と同じ 2,000 回（8 課題、8 クラスタ、効果なし、種 20261401〜20263400） | ADOPT 5、INCONCLUSIVE 297、`ANALYSIS_NOT_RECORDABLE` 1,698（U23 と同じ）。判断に届く割合 0.151 | ADOPT 5、INCONCLUSIVE 297（`improvement_not_shown` 277、`no_difference` 20）、REJECT（`ni_not_met`）1,698。判断に届く割合 1.0。ADOPT の率 0.0025 ≦ 0.0355 |
| 少ないクラスタ（8 課題、4 クラスタ、効果なし、種 20261401〜20261600 の 200 回） | 200 回すべて `ANALYSIS_NOT_RECORDABLE` | 200 回すべて `INCONCLUSIVE`（`interval_unbounded`）。8 章の 4 が無ければ、すべて `REJECT`（`ni_not_met`） |

- v1 で記録できなかった 1,698 回の分析は、すべて端が有限で −10⁶〜10⁶ の内（`SignedPpm` で書ける）。下限は −1,000,000〜−333,334 ppm。端が無限のものは 0（8 クラスタは 2^8 の型で、C ≤ 5 ではない）。
- 1,698 回が REJECT になるのは、段階 1 の非劣性（主な成功、L > −δ_ni）が 8 課題の広い区間では示せないため。事前登録の段階 1 と U18 4 章の対応のとおり（11 章の 10）。
- 両 UID で同じ数になった（記録は証拠の `out/proj/`・`out/proj_c4/`）。

### 9.2 v2 の後の本番の走り（実装の後、文書で先に固定する）

- 種・回数・上限：U23 と同じ（種 20261401〜20263400、分析の種は ＋100,000、2,000 回、上限 0.0355）。種は替えない。
- 新しい確かめ（毎回）：
  1. 分析が記録され（`TOO_FEW_PAIRED_TASKS` のほか止まらない）、判断が記録される。
  2. 外の検査（`tools/check_analysis.py`）が分析と判断の両方で OK。
  3. 分析の `analysis_plan_ref` が spec の値。
  4. どの試行も `measured`（この場面に測れない試行は無い）、`artifact_ref` は完了した試行にだけある。
- 見込みとの照合：ADOPT 5、INCONCLUSIVE 297、REJECT 1,698（9.1 と同じ数。同じ種、同じ写像）。ADOPT は v1 でも記録できた分析だけから出るので、U23 と同じ 5。違えば、実装の誤りとして調べる（数を合わせるために種や規則を替えない）。
- 追加の場面：
  - 少ないクラスタ（9.1 の 200 回）：すべて `INCONCLUSIVE`（`interval_unbounded`）。
  - 測れない試行（各実験の最初の試行の 5% を、Attempt の無い tool の拒否にする。200 回）：ADOPT は 0。
- 時間の見込み：U23 は 2,000 回で約 19 分（UID ごと）。追加の 2 場面は合わせて約 5 分。

## 10. 外部の契約への影響（誰が読むか）

| 読む者 | 読むもの | 影響 | 対応 |
|---|---|---|---|
| `SqliteResultsStore`（この枝） | file の形式、すべての種類 | v2 の種類と規則を足す。v1 の道はそのまま | 実装の本体 |
| `Controller`（`evaluation/controller.py`） | 試行・分析・判断を書き、読む | v2 を書く。v1 の実験は続けない | 7 章 |
| `evaluation/analysis.py` | 記録から対の課題・分析・判断 | v2 の分析の記録、`safety_measured`、`unbounded` | 7・8 章 |
| `agent_core_eval/loop_executor.py` | `TrialExecution` を作る | `SafetyRecordV2` を返す。`SafetyNotMeasuredError` を上げない | 7 章 |
| `agent_core_eval/compose.py`、`evaluation/ports.py`、`ports/evaluation.py` | 口の型 | 型の注釈（両方の型） | 型だけ |
| `tools/check_analysis.py` | 置き場の全 entry、計画の文書 | v1・v2 の両方の道。出力の行と終わりの値は同じ | 6.3 |
| CLI（`agent_core_cli`） | なし | なし【確認済み：`agent_core_cli` は評価の型も置き場も import しない】 | — |
| Agent の側（runtime、tool、safety ほか） | なし | なし（import の契約で評価の記録に届かない） | lint-imports で確かめ続ける |
| `tests/support`（`evaluation_world`・`runner_world`・`loop_runner_world`） | 記録を作る部品 | v2 の部品を足す（足すだけ。作業の前に短報） | 12 章 |
| A（`impl/phase-2-evaluation` `948e9b5`）・B（`dev/weekend-e6-development` `55d92c3`）・⑤（`dev/pre-3a` `f710b57`）。U25 の間にほかの者が進めた（U24 の時は `1a51f1b`・`f9927de`・`6b3aa2a`）。新しい先端でも同じ【確認済み】 | 各自の `sqlite_results.py`（`FORMAT_VERSION = 1`）。`types/evaluation.py` は今の post-sg1 と同じ。`analysis.py` と `check_analysis.py` は無い | v2 の file（`user_version` 2）は「unsupported results store format」で開かない（閉じた側）。v1 のままの file は読める。取り込む時は、`types/evaluation.py` と `sqlite_results.py` が衝突しうる | 取り込みは別の作業。設計担当が決める |
| `main`（`d0b8635`） | 評価の code は無い | なし | — |
| 取り込みの今 | — | `git merge-tree`（`d0af973`）：A・B とは衝突しない。⑤とは `pyproject.toml` が衝突する（U15a からのもの） | — |
| 文書の契約：`PHASE_2_EVALUATION_CONTRACT.md` 2.1（`TrialRecord` の拡張の欄、オーナーの承認を求める所） | — | `safety.measured`・`safety.unmeasured`・`artifact_ref` を拡張の欄に足す | 承認の後に直す |
| 文書の契約：`D_EVALUATION_COST.md` 3.4（`AnalysisResult` の `estimate`・`ci_low`・`ci_high`） | — | D は符号を限っていない。v2 は D に近づく（今の 0 以上の制限が無くなる）。`analysis_plan_ref` は D に無い拡張 | 承認の後に注を足す |
| `WP2-01_TYPES_AND_V4.md`、`WP2-07_PREREGISTRATION.md` | — | 型の一覧に v2 を足す。事前登録は変えない（8 章） | 承認の後 |

## 11. 要決定の一覧

| # | 項目 | 案 | 設計担当の決定（2026-12-09、v2 の承認が出た時の形） |
|---|---|---|---|
| 1 | `SafetyRecordV2` の形（3.3） | `measured` と `unmeasured` の両方 | 案のとおり【決定】 |
| 2 | `artifact_ref` を完了した試行で必須にするか（3.4） | 必須 | 案のとおり【決定】。U28a の相談の後に細かくした：採点された試行は必須、完了したが採点しなかった試行は置き場に入れた時は持つ（作業ツリーが無かった時だけ持たない）、完了しなかった試行は持たない（3.4） |
| 3 | v1 の file に v2 の記録を足すか（4 章） | 許す（`user_version` を取引の中で上げる） | 案のとおり【決定】 |
| 4 | `GRADER_CRASH` の試行の安全（7 章） | 実行者の測りのまま（閉じた側に残す案もある） | 実行者の測りのまま（Agent の実行の安全は採点の故障に左右されない。採点の故障は試行を無効にするだけ）【決定】 |
| 5 | v2 の Controller は v1 の実験を続けないか（5 章） | 続けない（`RECORD_FORMAT_V1`） | 案のとおり【決定】 |
| 6 | 置き場も「測っていない試行のある実験の ADOPT」を拒むか（7 章） | 拒む | 案のとおり【決定】 |
| 7 | C ≤ 5 を「端が無限」で決めるか（8 章） | 端が無限で決める | 案のとおり【決定】 |
| 8 | 数える値の digest に `measured` を入れるか（6.4） | 入れる。`artifact_ref` は入れない | 案のとおり【決定】 |
| 9 | `safe_completion` に `measured` を足すか（3.4） | 足す | 案のとおり【決定】 |
| 10 | 9.1 の見込みのとおり、効果なしの 8 クラスタで多くの実験が非劣性の失敗の REJECT として記録されること | 事前登録の段階 1 のとおりなので変えない。ただ、記録の REJECT は「悪い」ではなく「非劣性を示せない」の意味なので、報告の文で分ける【推測：オーナーの確認を求める】 | 事前登録の段階 1 のとおりで変えない。記録の REJECT（非劣性を示せない）は、報告の文で「悪い（安全の違反・劣る）」と分けて書く（理由の欄で区別する）。オーナーには設計担当から伝える【決定】 |

## 12. 試験と変異の一覧（実装の前に固定）

### 12.1 試験（新しい file `tests/unit/test_v2_record_format.py`。両 UID）

| # | 試験 |
|---|---|
| T1 | `SignedPpm` の端（−10⁶、10⁶）は通り、その外は拒む |
| T2 | `AnalysisResultV2`：端がある時の順の検査。`None` の端（片方、両方）が通る |
| T3 | `SafetyRecordV2`：`measured` と `unmeasured` の食い違い（真で理由あり、偽で理由なし）、並びと重なりを拒む |
| T4 | `TrialRecordV2`：`artifact_ref` と `run_completed` の食い違いを拒む。v1 の検査（INVALID_ENV と理由など）もすべて残る |
| T5 | 新しい file は `user_version` 2。v1 の file を開いても 1 のまま。最初の v2 の entry の取引で 2 になり、`v2_from_seq` が書かれる。その取引が失敗すれば 1 のまま |
| T6 | v1 だけの code の写し（`FORMAT_VERSION = 1`）は、v2 の file を「unsupported」で拒む |
| T7 | 混ざる置き場：v1 の実験に `trial.v2`、v2 の実験に `trial`、実験の形式と違う分析を、書く時も開く時も拒む |
| T8 | v1 の記録は v1 の規則で確かめ続ける：今の v1 の試験の file を v2 の code で走らせて、すべて通る（回帰） |
| T9 | v2 の Controller は v1 の実験に `run`・`analyse`・`decide` を呼ぶと `RECORD_FORMAT_V1` で、何も書かない |
| T10 | 負の推定・負の下限の分析が書け、判断は REJECT か INCONCLUSIVE。ADOPT は置き場が拒む（今の xfail の決 4 の試験） |
| T11 | 端が無限の分析が書け、判断は `INCONCLUSIVE`（`interval_unbounded`）。安全の違反がある時だけ REJECT |
| T12 | 写像の順（8 章の 1〜6）の表の試験 |
| T13 | 測れない試行（(a) と (b)）は `measured=False` で記録され、実験は ADOPT にならない。置き場も ADOPT の判断を拒む |
| T14 | 止まった試行は `TRIAL_STOPPED`。`GRADER_CRASH` の試行は実行者の測りのまま（11 章の 4 の決定） |
| T15 | `analysis_plan_ref` が spec の値でない分析を拒む |
| T16 | 採点し直し：記録の `artifact_ref` と置き場の結び付きが違えば `ARTIFACT_MISMATCH`。同じなら採点し直す |
| T17 | `_counted` の v2：各欄（`measured` を含む）を変えると digest が変わる。本体の完全一致（domain `counted/v2`） |
| T18 | 外の検査：v1 の実験と v2 の実験が同じ file にある時、それぞれの道で OK。`analysis_plan_ref` の違いで MISMATCH |
| T19 | import の契約：Agent の側から v2 の型と置き場に届かない（今の契約のまま） |
| T20 | 模擬（`simulation` の印）：9.2 の 3 場面 |

### 12.2 変異（`muts_v2.py`。両 UID で全部殺す）

| # | 変異 | 殺す試験 |
|---|---|---|
| M1 | `SignedPpm` の下の端を 0 に戻す | T1・T10 |
| M2 | 下限を `floor` でなく `round` にする | T10（区間が狭くなる） |
| M3 | 無限の端を ±10⁶ に寄せて記録する | T2・T11 |
| M4 | 8 章の 4（端が無限）を外す | T11・T12・T20 |
| M5 | 8 章の 4 を 2（安全の違反）より前に置く | T11 |
| M6 | `measured` の検査（理由との食い違い）を外す | T3 |
| M7 | 実行者が測れない試行で `measured=True` を返す | T13 |
| M8 | `_stopped` が `measured=True` を書く | T14 |
| M9 | 置き場の「測っていない試行のある ADOPT」の検査を外す | T13 |
| M10 | `artifact_ref` と `run_completed` の検査を外す | T4 |
| M11 | 採点し直しが記録の `artifact_ref` を見ない | T16 |
| M12 | `analysis_plan_ref` を照らさない | T15・T18 |
| M13 | 混ざる置き場の規則 1 を外す | T7 |
| M14 | 混ざる置き場の規則 2 を外す | T7 |
| M15 | `user_version` を上げない | T5・T6 |
| M16 | 取引の外で `user_version` を上げる | T5 |
| M17 | v1 の実験を v2 の Controller が続ける | T9 |
| M18 | `_counted` の v2 から `measured` を抜く | T17 |
| M19 | `_counted` の v2 の domain を v1 にする | T17 |
| M20 | v1 の試行に v2 の見分け（`measured` が無いので真とみなす）を当てる | T8・T18 |
| M21 | ADOPT の規則で `ci_low_ppm is None` を通す | T10・T11 |
| M22 | 外の検査が v2 の分析を v1 の道で計算し直す | T18 |

## 13. 赤・変異・回帰

- この U は文書だけで、code と試験は変えていない。赤・変異・回帰は無い。
- 9.1 の見込みの走らせ方は 14 章。

## 14. 見込みの走らせ方と開示【実験】

- `2332e47` の clone（両 UID）に、`u25_projection_test.py`（8 クラスタ、2,000 回）と `u25_projection_c4_test.py`（4 クラスタ、200 回）を入れて、`simulation` の印で走らせた。commit はしていない（証拠の `scripts/` に写しを置いた）。`bg.sh` から、SigIgn `0000000001001000`。
- 走らせる前に、形を確かめるため、最初の 30 の種で 1 回走らせた（30 回中、25 回が v1 で記録できず、v2 の見込みは非劣性の失敗の REJECT）。
- **開示**：8 クラスタの最初の UID 0 の走りは、32 秒で落ちた。4 クラスタの走りと同じ basetemp（`/root/rbt-W0`）を使ったため、後から始まった走りが前の走りの一時の dir を消した。UID 0 だけを、ほかの走りが終わった後に走らせ直した（記録は `proj_uid0_first_basetemp_clash.txt` に残した）。数は、走らせ直した UID 0 と、UID 1000 で比べた。
