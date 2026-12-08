# U28a 記録の形式 v2 の実装

> 文書の状態：**DRAFT**（2026-12-09）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U27 の後の `11d3aa5`。code・試験・設計の文書の直しの commit は `7ef6eaa`、変異を殺す試験は `c56c858`。
> - 出どころ：
>   - オーナーの承認（2026-12-08、「両方おすすめで進めて」。記録の形式 v2 と決 6）。
>   - 設計担当の U28 の指示と、artifact_ref の相談への決定。原文は証拠の `U28_INSTRUCTION.md`。
>   - 設計は `U25_RECORD_V2_DESIGN.md`（11 章の設計担当の決定）。
> - 決 6 と模擬は U28b。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

U25 の設計を、11 章の決定のとおりに作った。

| U25 | 作った所 |
|---|---|
| 2 版の名 | Results Store の file の形式 2。種類 `trial.v2`・`analysis.v2`。entry の hash の domain は同じ。数える値の digest は v2 の実験で `counted/v2` |
| 3 型 | `SignedPpm`、`AnalysisResultV2`、`SafetyRecordV2`（`SafetyRecord` の子）、`UnmeasuredSafety`、`TrialRecordV2`（`TrialRecord` の子）。v1 の型は 1 字も変えていない |
| 4 SQL | 表は同じ。v1 の file は、最初の v2 の entry を書く取引の中で `user_version` 2 になり、`meta` に `v2_from_seq` を書く |
| 5 v1 を読む道 | v1 の種類は v1 の型と規則で読む。Controller は v1 の実験を続けない（`RECORD_FORMAT_V1`） |
| 6 混ざる置き場 | 実験ごとに一つの形式（最初の試行か分析の種類で決まる）。書く時も開く時も、もう一方を拒む |
| 7 当座の形を外す | 下の 3 章 |
| 8 C ≤ 5 | 端が無限なら INCONCLUSIVE（`interval_unbounded`） |
| 10 外の検査 | `tools/check_analysis.py` は v1 と v2 の両方の道。出力と終わりの値は同じ |
| 11 決定 | 1〜9 は案のとおり。2 は相談の後の形（2 章） |

- **文書の直し**：
  - U13 7 章（決 4・決 6・決 7 の承認の記録）。
  - U25（承認の記録、決定 2 の文）。
  - 契約 2.1（`TrialRecord` の v2 の欄）、D 3.4（注）、WP2-01（型の一覧）。
- **記録の形式と外の契約**：この U が、その変更そのもの（承認済み）。A・B・⑤の枝の v1 だけを読む code は、形式 2 の file を開かない（閉じた側、試験 T6）。

## 2. artifact_ref の形（決定 2、相談の後）

【決定：設計担当、2026-12-09】

- 採点された試行（Run が完了し、`grading_status` が GRADED）は、`artifact_ref` を必ず持つ。型の検査で守る。
- 完了したが採点しなかった試行（Agent の FAIL・NOT_GRADABLE）は、置き場に artifact を入れた時はそれを持つ。作業ツリーが無かった時だけ持たない。Controller は、実行者が渡した digest をそのまま記録する。
- 完了しなかった試行は持たない。型の検査で守る。
- 試験（3 本）：
  - 束を超える作業ツリー（Q13 2-7）の FAIL は、置き場の結び付きと同じ digest を持つ。
  - 作業ツリーの無い完了（合成の世界の `artifact=False`）は持たない。
  - 完了しなかった試行（TIMEOUT）は持たない。

## 3. 当座の形から外した所（U25 7 章）

| 所 | 前 | 今 |
|---|---|---|
| `loop_executor.SafetyNotMeasuredError` | safety abort と Attempt の無い拒否で上げ、Controller は止まった試行にした | 無くした。`safety_of` が `SafetyRecordV2(measured=False, unmeasured=(SAFETY_ABORT か TOOL_REFUSED_WITHOUT_ATTEMPT,))` を返し、試行は実際の終わり方で記録される |
| `Controller._stopped` | 違反 0 の `SafetyRecord` | `measured=False`、`TRIAL_STOPPED` |
| `GRADER_CRASH` の試行 | 安全を測っていないとした（U19） | 実行者の測りのまま（決定 4） |
| `is_stopped_trial` | 記録の値（`RUNNER_FAILURE`・`GRADER_CRASH`）から見分けた | v2 の試行は `not safety.measured`。v1 の試行は前の規則のまま |
| 置き場の判断の検査 | ADOPT は `ci_low_ppm > 0` と課題 | v2 の分析は、下限が有限で 0 より大きいこと、課題、加えて実験のどの試行も `measured` であること（決定 6） |
| `analysis_record`・`ANALYSIS_NOT_RECORDABLE` | 負か無限で記録できず、実験が止まった | Controller は `analysis_record_v2` で常に記録する。`ANALYSIS_NOT_RECORDABLE` は、差の範囲を 1 ppm より大きく出る値（起きないはずの形）だけに残した。v1 の `analysis_record` は外の検査の v1 の道で使う |
| `Controller._regrade` | 置き場の結び付きの digest で採点し直した | v2 の記録の `artifact_ref` と結び付きが違えば `ARTIFACT_MISMATCH`（Q13 1-4 の限界を閉じた） |
| xfail の決 4 | strict の xfail | 印を外した（通る）。決 6 の印は U28b |

- `TrialExecution.safety` は v1 の `SafetyRecord` のままでも受ける（合成の世界の実行者）。その時は「測った」として v2 に移す（`SafetyRecordV2.of`）。v1 の実行者は、測れない試行を返さない（U17 の規則）。

## 4. 試験

- 新しい試験：`tests/unit/test_u28_record_v2.py` の 27 本。U25 の T1〜T19、決定 2 の 3 本、最初の変異の走りの後の 4 本（6 章）。T8（v1 の回帰）と T19（import の契約）は、既存の試験がそのまま守る。T20（模擬）は U28b。

| U25 | 試験 |
|---|---|
| T1 | `SignedPpm` の端 |
| T2 | 区間の順と、`None` の端 |
| T3 | `measured` と理由の食い違い、並び、重なり。v1 の記録から v2 への移し |
| T4 | `artifact_ref` の規則。v1 の検査も残る |
| T5 | 新しい file は形式 2。v1 の file は最初の v2 の entry の取引で 2 になり、`v2_from_seq` を書く。取引が失敗すれば 1 のまま |
| T6 | v1 だけを読む code（`FORMAT_VERSION = 1`）は、形式 2 の file を拒む |
| T7 | 一つの実験に二つの形式を、書く時も開く時も拒む。`v2_from_seq` より前の v2 の entry を拒む |
| T9 | v1 の実験に `run`・`analyse`・`decide` を呼ぶと `RECORD_FORMAT_V1` で、何も書かない |
| T10 | 悪い候補の分析が負の値で記録され、判断は REJECT。ADOPT は置き場が拒む。外の検査は OK |
| T11 | 4 クラスタの分析は端が `None` で記録され、判断は INCONCLUSIVE（`interval_unbounded`）。ADOPT は置き場が拒む |
| T12 | 写像の順（安全を測っていない、安全の違反、差が 0、退化、端が無限、非劣性） |
| T13 | 測っていない試行を含む実験は、置き場も ADOPT を拒み、Controller は INCONCLUSIVE（`safety_not_measured`） |
| T14 | 止まった試行は `TRIAL_STOPPED`、artifact は無し |
| T15 | 別の計画の分析を置き場が拒む |
| T16 | 結び付きを別の artifact に書き換えると、採点し直しは `ARTIFACT_MISMATCH`。完了した試行の `artifact_ref` は結び付きと同じ |
| T17 | v2 の数える値に `measured` が入る。domain は `counted/v2`、本体は完全一致 |
| T18 | 外の検査は、v1 の写しの実験を v1 の規則で、v2 の実験を v2 の規則で OK にする |

- **期待を変えた既存の試験**（どれも v1 の当座の形を確かめていたもの）：

| 試験 | 変えた所 |
|---|---|
| U15b `test_a_worse_candidate_is_not_recorded_until_decision_4` | `test_a_v1_analysis_cannot_hold_a_worse_candidate` に替えた。v1 の記録は負の値を持てないこと（外の検査の v1 の道）を確かめる |
| U15b `test_decision_4_a_worse_candidate_is_recorded_and_rejected` | strict の xfail の印を外した |
| U15b `test_7_the_outside_check_finds_an_analysis_another_plan_made` | 作る分析を v2 にした（v2 の実験に v1 の分析は入らない） |
| U17 `test_every_slot_is_run_by_the_loop_and_graded` | 安全の記録は `SafetyRecordV2`（測った） |
| U17 の 2 本（Attempt の無い拒否、safety abort） | 例外で止まる形から、`measured=False` の記録（理由つき）へ |
| U19 の 2 本（実行者の `RUNNER_FAILURE`、`GRADER_CRASH`） | ADOPT にならない形から、測った安全のまま ADOPT になる形へ（決定 4、v2 の欄で見分ける） |
| U24 INFO 7 の補助 | 置き場の内部の形に `format` を足した |
| U27 X3 | v1 の写しの実験で確かめる（v2 では計算し直せない分析が無い） |

## 5. 赤・変異・回帰【実験】

- **赤**（凍結の木 `11d3aa5`、両 UID）：
  - 新しい試験と、変えた既存の試験の file を入れた。
  - 29 failed、174 passed、1 xfailed（両 UID で同じ）。
  - U28 の 23 本のうち、凍結の木で通るのは T18 の 1 本だけ。v1 の道の守りで、v1 の写しを作る部分は v1 の記録でも動く。
  - 既存の 7 本は、v1 の当座の形の期待を変えたもの。
- **変異**：`muts_u28a.py` の 26 個（U25 12.2 の M1〜M22 を作った code に合わせて書いた。M5・M7 は道ごとに 2 つずつ、M23・M24 を足した）。
  - `c56c858` で、両 UID とも KILLED 26（SURVIVED・NOT APPLIED は 0、両 UID で同じ）。
  - `7ef6eaa` での最初の走り（`first_run/`）は、UID 0 を終えた所で作業環境の再起動により UID 1000 が止まった。UID 0 では次の 4 つが生き残り、それぞれ試験を足して殺した。
    - M2（下限を近くへ丸める）：丸めの試験が無かった。外へ丸めることを、端数のある値で確かめる。
    - M14（別の形式の分析を受け入れる）：v1 の実験に v2 の分析を書く試験を足した。
    - M23（種類と型の食い違いを受け入れる）：`append_trial` は種類を型から選ぶので、内部の `_append` に食い違いを渡す試験を足した。
    - M24（`v2_from_seq` より前の v2 の entry を受け入れる）：前の T7 は、名指す番号が entry より後で、別の検査が先に落としていた。2 つ目の v2 の entry を最初と名指す試験を足した。

## 6. 限界と次

- 決 6（17〜29 クラスタの帯）と、U23・U26 の模擬の走り直しは U28b。
- 時間と呼び出しの数の上限は、今も spec の欄に無い（P127 #4）。
- A・B・⑤の枝は、形式 2 の file を開かない。取り込む時は `types/evaluation.py` と `sqlite_results.py` を合わせる（設計担当が決める）。

## 7. 結果

- **回帰**：`c56c858` の clone で、既定の集まりを両 UID で走らせた（`bg.sh` から、SigIgn `0000000001001000`）。
  - 両 UID とも 7030 passed、169 deselected、1 xfailed、rc 0。
  - 7030 は、U27 の後の 7002 に、U28 の試験 27 と、xfail を外した決 4 の 1 を足した数。
  - 残る xfail は決 6 の印（U28b）。
- **静的検査**：ruff format、ruff check、mypy、lint-imports（16 kept）、secret_scan の worktree・index・commit。すべて rc 0。
- **守るもの**：守るクラスは 11 SAME。守る file と `tests/support` の差分は 0 行。
- **取り込み**：A（`8f4b7ce`）・B（`a9a3dd7`）とは衝突しない。⑤（`9d9671f`）とは `pyproject.toml` が衝突する（U15a からのもの）。どの枝も、v1 だけを読むので、形式 2 の file は開かない（6 章）。
