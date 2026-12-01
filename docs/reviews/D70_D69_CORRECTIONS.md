# D70：D69 の指摘への訂正と、体系的な検証（共通の層）

> 文書の状態：**DRAFT**（D71 の独立の審査を待つ）　作成：2026-12-01　根拠：D70（オーナーの指示）、D69 の独立の審査（二つの対象とも FAIL）
>
> **主張しないこと：**
> - D69 の指摘が解消したとは判定しません。この文書は訂正の実装と手元の確認の記録で、解消の判定は D71 の独立の審査が行います。
> - 実環境での実行、環境の適格の確認、実の CPU の強制、信頼された起動の部品の存在は主張しません。数値と信頼の出所はすべて合成です。
> - 独立の審査の script は受け取っていません。反例は指摘の文面から作り直したものです（4 章）。
>
> **この文書の範囲：** D70-A（`impl/phase-2-evaluation` の共通の層）。D70-B（調整役、回収、書き出しと再現、受付の試み、単独の FC-08、P5-C、統合の検証）は `dev/weekend-e6-development` の `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md`。
>
> **変わらないこと：** E-5 の正式な受入。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実の実行はない（`e6_approved_runs.py` は空）。厳密な DL-1 の B と H、識別に結び付いた強制、永続の登録と開始の確認、永続化の失敗の後の強制、未確認の終了の間の受付の拒否、OUTCOME_UNKNOWN と費用の保留、最初の試みを証明できない J2 の UNCONFIRMED、過去の記録の互換、SC-1・SC-2 の保留。古い systemd の配置の可用性の限界は開発の間の暫定の許容のまま。D66-01・03・04・06・09 で独立に解決された契約は変えていない。**製品のコード（`src/`）と主記録の形式は変えていない。**

## 1. 開始と終了

| 項目 | 値 |
|---|---|
| 開始 | A `8f5c1c5b5e11a5ca63d6f3aa618328a3ef33741b`、B `2eded32b427ae6b7f04c1f14ac382f0ad2254d74`（どちらもリモートと一致、作業ツリーはきれい） |
| 履歴の確認 | A は B の祖先ではない（cherry-pick のため）。共通の 7 件の cherry-pick は patch-id が同じ（`7d06860→985e2e5`、`5d69ffd→84ce6cd`、`1a3ef61→dd81fbf`、`e999321→7d92e5c`、`7dc71b3→cca15df`、`15eaa73→f3b64a8`、`8f5c1c5→ceb55f1`）。共通の support のファイルは二つのブランチで同じ |
| D70-A の実装と試験 | `4a2502d`（観測の契約と訂正、D68 の試験の移行、D70 の回帰の試験） |
| D70-A の体系的な検証 | `f960647` |
| D70-A の記録 | この文書のコミット |

## 2. 指摘ごとの処置（D70-A の範囲）

「処置」は実装した訂正の内容で、解消の判定ではありません。

| 指摘 | 重さ | 処置 | 防止の規則 |
|---|---|---|---|
| D69-01 動的な instance の受付の一つだけの判定 | HIGH | 承認された動的な枠が作った受付のうち、ケースの判定を要する（`side_effects: receipt`）ものは、受付ごとにちょうど一回の実行が要る。欠ければ受付を名指しで UNCONFIRMED。予約だけの枠（`reservation`）の受付はケースの実行ではない（主張すれば FAIL）。重複・置き換え・承認の外の受付は FAIL | 母集団の照合は instance でなく**受付**の単位。必要な実行の集合は承認と認証された結び付きから導く |
| D69-02 操作と段階の未確認、空の窓による拒否 | HIGH | 共通の信頼された観測の契約（5 章）。操作の観測は収集の経路そのもの（`TrustedCollector.call`）が実際の呼び出しの周りで作り、承認の名札からは作らない。実際の操作、**記録から導いた段階**、状態、受付と episode、記録の副作用、後始末の観測、必要な証拠を、承認された枠と照合。拒否は信頼された拒否の観測が要り、空の窓だけでは証拠にならない。D68 の `AllocationObservation`（呼び出し側の主張）は FAIL | 観測は署名された一本の封印された流れ。呼び出しの識別は再使用できない。段階は観測でなく認証された記録から導く |
| D69-03 P1 の結果の先勝ち | HIGH | P1 の結果は journal の読み取りの観測から、順序に依らず導く。同じ journal の位置が二つの状態に読まれれば FAIL。RELEASED の後の別の状態は FAIL。最後の位置が結果で、全操作の後の最終の読み取りが attempt の head を見ていなければ UNCONFIRMED（後の RELEASED を隠せない）。実行が渡す `P1Outcome` は journal と比べるだけで、代わりにはならない（食い違えば FAIL、journal が無ければ UNCONFIRMED） | `setdefault` などの先勝ち・後勝ちを使わない。矛盾はどの順でも FAIL |
| D69-05 重複した測定、過大な不確かさ、出所 | HIGH | CPU の各試行は別個の信頼された測定（`measurement_id` が収集の呼び出し、その digest が観測と一致）。同じ測定の二重の報告、窓の重なり、別の counter の系列、試行の間で戻る counter、承認より多い試行は FAIL。不確かさは承認された上限（`max_uncertainty_ns`）以下でなければ FAIL、上限が無ければ UNCONFIRMED（blocked）。観測された測定で報告されないものは FAIL。出所は信頼の出所（`CollectorTrust.provenance`）から取り、基準の `synthetic` の名札では決めない。`accept_e6` は RES-CPU を決して資格にしない（正式な受入だけ）。D68 の「throttled の時間 ≤ 窓」は多 CPU で一般に成り立たないので外し、カーネルの意味は環境の適格の前提として `kernel_semantics: unqualified` と報告 | 測定の重複と区間の重なりは承認された模型なしに許さない。出所は証拠の外から |
| D69-06 Type C の観測の契約 | MEDIUM | 受付に依らない実行は、その instance のちょうど一つの信頼された観測（ケース、完了、元の証拠の digest）に結び付く時だけ証拠。包み（`IndependentExecution`）を変えても古い証拠は別の instance・run の証拠にならない。データの検証（判定器）と出所（観測）を分けた。呼び出し側の verdict は FAIL のまま | 包みは指し示すだけで、証拠の結び付きは観測が持つ |
| D69-10 互換による現在の要件の迂回 | MEDIUM | 四つの用途を分けた：過去の記録の解釈（`load_record`・`judge_population`）、legacy の合成と回帰の評価（`population` の無い RunSpec、`mode: legacy_synthetic`）、現在の合成の契約の検証（`mode: current`。run の上限と信頼の出所が無ければ UNCONFIRMED）、正式な E-6 の受入（`e6_trust.formal_acceptance`）。モードは承認された仕様と信頼の出所から導き、呼び出し側の旗はない。`accept_e6` は常に `qualifying: False`。自称の「real」の信頼の出所も何も資格にしない。正式な受入は検証された起動の許可が要り、今は到達できない（`E6_NO_TRUSTED_LAUNCHER`） | legacy の fixture は正式な受入を作れない。正式な受入の入口は一つで、許可の検証が先 |
| D69-04・07・08・09 | HIGH/MEDIUM | D70-B（B の文書）。共通の層では、書き出しの再現が使う観測の流れと、権威の側が保持する書き出しの digest（`ExportLedger`）を用意した | — |

## 3. §15 の残りの作業（共通の層の部分）

| 項目 | D70-A でしたこと |
|---|---|
| B 承認された空の診断の inventory | 任意の鍵 `diag_approved_empty`（明示の `true` だけ。`false`・真偽でない値・観測の一覧が空でないものは読み込みで拒否）。`DiagnosticSource.approved_empty` を製品の `verify_diagnostic` へ通した（製品は変えていない）。run・記録・scope の結び付き、begin と seal、欠け・余計・中断・未開始は製品の検証のまま。承認の無い空は UNCONFIRMED、inventory の不在は空の承認ではない。必須の観測のあるケース（除去の証拠、J と C、予約の終わり、DIAG-01）があれば FAIL（空の scope で上書きできない）。合成の FC-08 だけの run（`harness.dynamic_only_run`）で確認 |
| C 単独の FC-08 | 共通の層では、C-01 の閉じなしの FC-08 だけの合成の run を受入の入口で確認（偽の cgroup の上の実の supervisor）。実の P1・broker・DS での単独の run は D70-B |
| E 信頼された起動の部品（環境に依らない部分） | `e6_trust`：オーナーの anchor（合成だけ。実のものは作れない）、run の許可（V、E、spec の digest、収集の主体と鍵の digest、入力の digest）、使う前の検証、検証から使用まで一つの記述子（symlink を辿らない、通常のファイル、書き込み不可、読んだ同じ bytes を返す）、権威の側が保持する書き出しの digest、主体（収集と検証済みの入力だけを受け取る）と権威の分離。`E6_NO_TRUSTED_LAUNCHER` を保つ |
| A・D | D70-B |

## 4. 反例（作り直したもの）の前と後

前は凍結した基準 `8f5c1c5` での手元の再現（scratch の script、試験には含めない）、後は D70 の恒久の試験。

| 指摘 | 前（`8f5c1c5`） | 後 |
|---|---|---|
| D69-01 | 二つの動的な枠、受付 r-dyn と r-dyn-2、実行は r-dyn だけ：`reconcile_instances` の結果は理由なし・欠けなし（PASS への道） | 欠けた受付を名指しで UNCONFIRMED（`test_d69_01_every_dynamic_receipt_needs_its_own_execution`、`..._counterexample_reproduced_at_the_reconciliation`）。同じ呼び出し側の主張は「認証されない割り当ての主張」で FAIL |
| D69-02 | FC-08 の枠を reserve/after_confirmation と承認し、主張も同じ名札：理由なし | 収集の経路が sandbox_run を観測し FAIL（`test_d69_02_an_operation_approved_as_another_fails`）。段階は記録から導き FAIL（`..._the_phase_is_derived_from_the_record`） |
| D69-03 | 同じ attempt に UNKNOWN と RELEASED：先に来た方で判定が変わる（UNKNOWN が先なら理由なし、RELEASED が先なら FAIL） | どちらの順でも FAIL（`test_d69_03_contradictory_readings_fail_in_either_order`、`..._a_later_release_is_never_hidden`） |
| D69-05 | 不確かさ 1 秒で 1.9 CPU 秒が 1 CPU の上限を通る。同じ試行の二重の報告が二つの試行になる | 不確かさの上限で FAIL、二重の報告・名前を変えた複製は FAIL（`test_d69_05_*`） |
| D69-06 | 包みを他の instance に変えると、その instance の証拠として判定される | 観測の無い instance は UNCONFIRMED、元の instance も実行されていない（`test_d69_06_a_changed_wrapper_never_validates_the_old_evidence`） |
| D69-10 | population の無い RunSpec や自称の出所で、互換の経路が現在の要件を飛ばす | モードは導かれ、`qualifying` は常に False、正式な受入は到達できない（`test_d69_10_*`） |

## 5. 信頼された観測の契約（`tests/support/e6_observations.py`）

| 欄 | 意味 |
|---|---|
| `collector_id`、`seq`、`mac` | 収集の主体、流れの中の番号、HMAC-SHA256（鍵は信頼の出所が受入に渡す。証拠の中には無い） |
| `run_id`、`environment_id`、`config_digest`、`spec_digest`、`record_id` | run、環境、承認された設定、承認された RunSpec、主記録への結び付き |
| `kind` | `operation`、`cleanup`、`p1_outcome`、`independent`、`cpu_trial`、`seal` |
| `invocation_id` | 一意の呼び出し（空や再使用は FAIL。収集の主体も再使用を拒否） |
| `instance_id`、`slot_id`、`operation`、`status` | 承認された instance と枠、**実際の**操作、状態（`not_started`・`interrupted`・`unknown`・`refused`・`admitted`・`completed`） |
| `started_ns`、`completed_ns`、`record_before`、`record_after` | 開始と完了、主記録の前後の位置 |
| `payload` | 集めた事実（受付と episode、副作用、後始末、P1 の journal の位置と状態、証拠の digest、試行の digest、完了） |

流れの検証（`verify_stream`）は、使う前に：真正性、結び付き、種類と状態、時間と位置の整合、seq の重複（FAIL）、呼び出しの再使用（FAIL）、ちょうど一つの seal とその数（欠けは UNCONFIRMED）、seq の連続（欠けは UNCONFIRMED）、開始の時刻の順（逆は FAIL）。正規化（`canonical`）は深さと項目の数に上限があり、循環・深すぎ・大きすぎ・対応しない型は拒否（bytes は SHA-256 だけを残し、鍵は外へ出ない）。

## 6. 変えたファイルと試験

| ファイル | 変更 |
|---|---|
| `tests/support/e6_observations.py`（新） | 観測、信頼の出所、合成の収集の主体、流れの検証、記録からの段階、試験用の `resign`・`reseal` |
| `tests/support/e6_trust.py`（新） | §15E の合成の起動の部品と検証、`formal_acceptance` |
| `tests/support/e6_cpu_fixture.py`（新） | 別個の測定の CPU の fixture（D68 と D70 の試験で共有） |
| `tests/support/e6_cases.py` | `RunEvidence.observations`、`check_operations`、`_check_cleanup`、`journal_outcome`、`_bind_independent`、`reconcile_instances`、モード、`_accept`、`DiagnosticSource.approved_empty`、`_needs_diagnostic` |
| `tests/support/e6_evidence.py` | `diag_approved_empty`、`max_uncertainty_ns` |
| `tests/support/e6_independent.py` | CPU の契約（D69-05）、出所の引数 |
| `tests/support/e6_harness.py` | 合成の信頼の出所と収集、`population_run` の観測と動的な FC-08（`dynamic`）、`dynamic_only_run`、`observe_independent` |
| `tests/unit/test_d70_a_population.py`（新、51） | D69-01・02・03・10、§15B |
| `tests/unit/test_d70_a_independent.py`（新、28） | D69-05・06、正規化の上限、§15E、正式な受入 |
| `tests/unit/test_d70_a_mutations.py`（新、16） | §16 の体系的な検証 |
| `tests/unit/test_d68_a_population.py`（57→58）、`tests/unit/test_d68_a_bounds_cpu.py`（39→40） | 現在の契約への移行（下） |

**変えた既存の試験の期待（D68、意図は保つ）：**
- 受入は合成の信頼の出所を渡す（`trust=`）。正の run は `values` のモードも確かめる。
- 単体の照合の補助は、呼び出し側の `AllocationObservation` の代わりに署名された流れを使う（`allocations=` → `op=`、`journal=`）。P1 の欠けは journal の読み取りの欠けとして表す。「費用が RELEASED」は journal と報告の両方が RELEASED。
- 割り当ての観測の反例は署名し直して作る：段階の違いは観測の位置で表し（期待の文言「operation and phase」→「observed in phase」「the operation was register」）、範囲外の位置の文言は「record positions are inconsistent」。重複の文言は「present more than once」（加えて別の番号の重複は「observed more than once」）。
- 拒否の証拠の欠けは、拒否の観測を取り除く（封印し直す場合と、しない場合）。
- 受付に依らない証拠の変更は、観測の digest も合わせる（データの検証を試すため）。証拠の欠け（`None`）も同様。
- CPU の fixture は別個の測定（試行ごとに識別・窓・counter）。`values` は `synthetic` の代わりに `provenance` と `kernel_semantics`。blocked の一覧と不正な基準に `max_uncertainty_ns` を追加。受入の文言は「only under formal acceptance」。
- 追加：`test_d68_a_a_legacy_unauthenticated_claim_is_refused`。削除・skip した試験はない。

## 7. 手元の確認（非 root、Docker・systemd・tracefs・ネットワークなし）

| 命令 | 結果 |
|---|---|
| `uv run --offline python -B -m pytest -q -p no:cacheprovider tests/unit/test_d70_a_population.py tests/unit/test_d70_a_independent.py tests/unit/test_d70_a_mutations.py tests/unit/test_d68_a_population.py tests/unit/test_d68_a_bounds_cpu.py tests/unit/test_d67_a_identity.py tests/unit/test_d67_a_population.py tests/unit/test_d67_a_trace.py tests/unit/test_d65_corrections_b.py tests/unit/test_d65_corrections_a.py tests/unit/test_d63_corrections_b.py tests/unit/test_d61_corrections_b.py tests/unit/test_d59_e6_evidence.py tests/unit/test_e6_real_env.py` | 573 成功、3 除外（`e6` の印）、失敗・エラー・skip なし |
| うち D70 の新しい試験（一意の試験の識別） | 95（51 + 28 + 16）。共通の層の試験で、D70-B へ cherry-pick される |
| `uv run --offline python -B -m pytest -q -p no:cacheprovider tests`（全件、`4a2502d`・`f960647` の作業ツリー） | 3950 成功、134 除外（印：sandbox 56、simulation 34、e5 41、e6 3）、失敗・エラーなし（204 秒） |
| `uv run --offline ruff check .`、`ruff format --check .` | 合格（337 ファイル） |
| `uv run --offline mypy` | 合格（337 ファイル） |
| `PYTHONPATH=src uv run --offline lint-imports` | 10 契約を維持 |
| `python3 -I tools/secret_scan.py --mode index` / `--mode commit --rev HEAD`（各コミット） | 0 件 |

試験の数の目標は置いていません。

## 8. 前提、環境に依存するもの、未検証

- **前提**：段階の導出は supervisor の状態の名前（KILL_REQUESTED・KILL_UNCONFIRMED・KILLED・RELEASED）に依る。`after_restart` は記録から示せないので導かず、承認されても PASS にならない。予約の終わりは記録の `unreserve` か終わりの状態で示す。必須の診断の観測を持つケースの集合（除去の証拠、J と C、予約の終わり、DIAG-01）は保守的な前提。
- **環境に依存（実環境の資格が要る、手元の欠けではない）**：実の収集の主体と鍵の配布、実のオーナーの anchor の配送、実の P1 の journal の読み取り、cgroup の counter の意味（多 CPU の throttled の時間など）、実の CPU の強制の観測。
- **手元の欠け（環境に依存とはしない）**：D70-B の項目（調整役の一つの安全の処置の経路、期限と出力の計上、書き出しの目録と再現、受付の試み、単独の FC-08、P5-C）。
- **未検証**：HMAC の鍵の保護は同じプロセスの中では主張しない（合成の範囲）。非対称の署名は依存の追加になるので使っていない。

## 9. オーナーの判断（阻むもの）

- 実の CPU の基準（許容、作業、試行の数、不確かさの上限）、実の run と終了処理の上限。
- 信頼された起動の部品、収集の鍵とオーナーの anchor の配送、書き出しの digest の保管の場所（それぞれ別の承認と構築が要る）。
- 必須の診断の観測を持つケースの集合（8 章の前提）の確認。

## 10. 再開の手順

1. `docs/STATUS.md` と、この文書、B の `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md` の D70-B の章を読む。
2. A の HEAD がこの文書のコミットであること、B の HEAD が B の文書に記録した SHA であることを、リモートで確かめる。
3. 次は D71 の独立の審査。D69 の指摘の解消は D71 が判定する。
