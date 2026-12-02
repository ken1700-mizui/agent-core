# 週末の開発の記録（仮。`dev/weekend-e6-development`）

> 文書の状態：**DRAFT**（仮の開発。独立の審査なし）　開始：2026-12-01　根拠：D65 14〜16 章
>
> - ブランチ：`dev/weekend-e6-development`。起点は D65 の最終のコミット `0bf3778c871eeb2bb14398899649a6b7459d006d`（独立の審査の対象）。
> - **実装のブランチ `impl/phase-2-evaluation` にマージしない。** すべて仮。
> - 製品の安全の意味（DL-1、確認の規則、受付の拒否など）は変えない。新しい依存関係、OS の権限、実環境の操作、費用はない。
> - 各パッケージのコミットの識別は、コミットはそれ自身の SHA を含めないため、**次の**記録の更新で書く（最後のものは最終の報告に書く）。

## 再開の手順（別の session のために）

1. `git fetch origin dev/weekend-e6-development` の後、`git checkout dev/weekend-e6-development`（なければ手元のブランチ）。
2. この文書の「パッケージ」の表で、状態が「未完了」のもの、または最後の「次の作業」から続ける。
3. 試験：`uv run --locked --offline pytest -q -p no:cacheprovider tests/unit/test_weekend_*.py`。品質：ruff、`ruff format --check`、mypy、`PYTHONPATH=src lint-imports`、`python3 -I tools/secret_scan.py --mode index`。
4. 禁止事項は `AGENTS.md`、`docs/decisions/OWNER_DECISIONS.md` の D65 の行。

## パッケージ

| # | 要件 | 状態 | コミット |
|---|---|---|---|
| W1 | 再開の記録と、環境の要件（提案） | 完了 | `33f3cd5` |
| W2 | E-6 の adapter の interface と、明示の blocker | 完了 | `ef37077` |
| W3 | tracefs の文字の解析（TraceCollector へ） | 完了 | `a823b97` |
| W4 | 能力の発見の解析器（事前の確認の事実へ） | 完了 | `76a9a0b` |
| W5 | 証拠の書き出しの manifest | 完了 | `dbef804` |
| W6 | 実行しない環境の準備の script と設定の雛形 | 完了 | `54573c0` |
| W7 | 最終の確認と、ブランチの通常の push 1 回 | 完了 | `0852563`（push 済み） |
| W8 | E-6 の要件の対応表（完全な一覧） | 完了 | `6391af0` |
| W9 | adapter から CaseExecution を組み立てる harness | 完了 | `77810a9` |
| W10 | run 全体の調整役（coordinator） | 完了 | `62d5078` |
| W11 | 証拠の書き出しの統合 | 完了 | `4f01bb4` |
| W12 | 統合した合成の検証と、push | 完了 | この batch の最後のコミット（最終の報告に記入） |

## W1：再開の記録と、環境の要件

- **要件：** D65 15・16 章。再開できる記録、環境の要件の整理（用意しない、費用と能力を推測しない）。
- **実装：** この文書。`docs/e6/ENVIRONMENT_REQUIREMENTS.md`（要件ごとの確認の方法、対応する事前の確認、環境の情報が要る adapter、未確認の項目）。
- **変更したファイル：** `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md`、`docs/e6/ENVIRONMENT_REQUIREMENTS.md`。
- **試験：** なし（文書）。
- **限界：** すべての要件は未確認。費用の見積もりはない。
- **依存：** なし。
- **次の作業：** W2。

## W2：E-6 の adapter の interface と、明示の blocker

- **要件：** D65 14 章（残りの E-6 adapter の interface）。D64-07（使えない adapter は明示の blocker）。
- **実装：** `tests/support/e6_adapters.py`。`TraceSource`（生の trace を渡す。解析は W3）、`UnitInspector`（systemd の InvocationID と Result）、`AdmissionProber`（主記録の位置つきの受付の試み）、`P1JournalReader`、`KillObserver` の Protocol。すべての adapter に `Unavailable*` の実装（呼ぶと `AdapterMissingError`、`E6_ADAPTER_MISSING: <名前>: needs <要る環境>`）。`AdapterSet` は既定ですべて使えない（今のリポジトリの状態）で、`missing()` と `require()` で blocker を名前で示す。既存の `RunAdapter`・`FaultAdapter` は繰り返さず、使えない実装だけを足した。
- **変更したファイル：** `tests/support/e6_adapters.py`、`tests/unit/test_weekend_adapters.py`。
- **試験：** `pytest tests/unit/test_weekend_adapters.py` → 10 成功。ruff、mypy 合格。
- **限界：** interface は E-6 の計画と D65 の評価器から導いたもので、実環境の adapter で確かめていない。
- **依存：** D65 の `e6_cases`（`Probe`、`P1Outcome`）。
- **次の作業：** W3（tracefs の文字の解析。`RawTrace` を `TraceCollector` に）。

## W3：tracefs の文字の解析

- **要件：** D65 14 章（trace の解析と検査）。D64-07（trace の窓と寿命の結び付き）。
- **実装：** `tests/support/e6_tracefs.py` の `parse_raw`。`TraceSource` の `RawTrace`（行、CPU ごとの統計、online の CPU、窓）を `TraceCollector` に。`record-tgid` の `(tgid)` を TID→TGID の対応に。時刻は浮動小数点を使わず ns の整数に。読めないもの（lost の印、事象でない行、欄のない事象、予定にない事象、統計のない CPU、読めない CPU の一覧）は、収集器の `overflow`・`unknown`・統計の欠けとして、必ず窓を不完全にする。CPU ごとの統計の読み取りと CPU の一覧の形式は E-5 の `e5_signal_trace` を再利用した。
- **変更したファイル：** `tests/support/e6_tracefs.py`、`tests/unit/test_weekend_tracefs.py`。
- **試験：** `pytest tests/unit/test_weekend_tracefs.py` → 12 成功（合成の trace の文字から、SV-02 の送り手の判定と、生きたまま移ったメンバーによる未終了まで）。ruff、mypy 合格。
- **限界（未確認）：** E-6 のカーネルでの各 tracepoint の欄の名前（既定値は公開の形式から。`fields` で差し替える）。`read events` の意味（消費した数か）と `entries` との関係は、E-6 のカーネルで確認が要る。tracefs そのものは読んでいない。
- **依存：** W2（`RawTrace`）、`e6_trace`、`e5_signal_trace`。
- **次の作業：** W4（能力の発見の解析器）。

## W4：能力の発見の解析器

- **要件：** D65 14 章（能力の発見の interface）。16 章（環境の要件のうち、ファイルから読めるもの）。
- **実装：** `tests/support/e6_capabilities.py`。明示の `root` の下の普通のファイル（symlink は読まない）と、adapter が返す文字（`systemctl show`、`docker info` の JSON）から、PF-01〜05 の事実と、OS・PID 1 の事実を作る。読めない項目は事実に入れない（`judge_preflight` で UNCONFIRMED、推測しない）。PF-06〜15 は測定か adapter が要り、ファイルからは発見できないと明示（`NOT_DISCOVERABLE`）。命令は実行しない。
- **変更したファイル：** `tests/support/e6_capabilities.py`、`tests/unit/test_weekend_capabilities.py`。
- **試験：** 偽の root の木だけで 7 成功（正しい事実は PF-01〜05 が PASS、cgroup v1・AppArmor の無効や complain・tracepoint の欠け・userns なし・RestartUSec の違いは FAIL、欠けたファイルと symlink は UNCONFIRMED）。この機械の `/` は読んでいない。ruff、mypy 合格。
- **限界：** 発見は適格の確認ではない（承認された仕様の下で `judge_qualification` に出所とともに渡す）。`cgroup.kill` の有無は委任された cgroup の下のファイルの存在で見ている。実の Ubuntu 24.04 での各ファイルの形は確認していない。
- **依存：** `e6_evidence`（`REQUIRED_UNIT_SETTINGS`、`judge_preflight`）。
- **次の作業：** W5（証拠の書き出しの manifest）。

## W5：証拠の書き出しの manifest

- **要件：** D65 14 章（証拠の収集と書き出しの interface）。16 章（証拠の保管と書き出し）。PF-10（書き出しの manifest の digest）。
- **実装：** `tests/support/e6_export.py`。`build_manifest`：各ファイルの相対の path、大きさ、SHA-256 を、run・承認した仕様の digest・実行のコード・収集の識別に結び付け、manifest 自身の digest（`manifest_sha256`、PF-10 が名指すもの）を付ける。`verify_manifest`：manifest の digest、各ファイル、`exact` なら manifest の外のファイルを検査。拒否：絶対の path・外に出る path、symlink（途中の directory を含む）と普通のファイルでないもの、上限を超える大きさ、リポジトリが禁じる名前と鍵の名前、秘密情報の検査（`tools/secret_scan.py` を再利用）に当たる内容。一部だけの manifest は作らない。upload はしない。
- **変更したファイル：** `tests/support/e6_export.py`、`tests/unit/test_weekend_export.py`。
- **試験：** 一時ディレクトリだけで 13 成功。秘密情報の目印は試験の中で組み立て、リポジトリに置かない。ruff、mypy 合格。
- **限界：** 保管先と保管の承認（PF-10 の `storage_approval_ref`）は環境と承認が要る。鍵の受け渡しは別の承認。
- **依存：** `tools/secret_scan.py`。
- **次の作業：** W6（実行しない環境の準備の script と設定の雛形）。

## W6：実行しない環境の準備の script と設定の雛形

- **要件：** D65 14 章（環境の設定の雛形、実行しない環境の準備の script）。16 章（要件の整理、用意しない）。
- **実装：**
  - `deploy/e6/environment.example.json`：雛形（`<...>` と 0 の上限はすべて仮の値）。
  - `tests/support/e6_environment.py`：`load_environment`（形と、固定の要件：Ubuntu 24.04、cgroup v1 なし、AppArmor enforce、cgroupfs、egress の拒否、record-tgid、VM の破棄、P1・P2・DS が別の利用者）、`require_real`（仮の値が一つでもあれば拒否）、`config_digest`（RunSpec の `qualification.environment.config_digest` に結び付ける値）。
  - `tools/e6/prepare_vm.sh`：既定は計画の表示だけ（dry run）。`--apply` でも、root・Ubuntu 24.04・オーナーの承認の参照・仮の値のない設定のどれかが欠ければ拒否し、すべてそろっても「実装していない」で終わる（各段階は承認された環境の事実が要るため、検証できない命令を書いていない）。
- **変更したファイル：** `deploy/e6/environment.example.json`、`tests/support/e6_environment.py`、`tests/unit/test_weekend_environment.py`、`tools/e6/prepare_vm.sh`。
- **試験：** 12 成功（雛形は読めるが実の環境にならない、固定の要件の違反、digest の安定、script は `bash -n` の構文の確認と静的な検査だけ）。**script は一度も実行していない。** ruff、mypy 合格。
- **限界：** 準備の各段階の実の命令は未実装（環境の承認と事実が要る）。費用と能力は未確認。
- **依存：** なし（`e6_evidence` の RunSpec が `config_digest` を使う）。
- **次の作業：** W7（最終の確認と、ブランチの push）。

## W7：最終の確認

- **品質：** `ruff check src tests tools`：合格。`ruff format --check`：335 ファイル。`mypy`：335 ファイルで問題なし。`lint-imports`：10 契約を維持。各コミットの秘密情報の検査（index とコミット）：0 件。
- **試験：** 週末の試験 5 ファイル：W2 10、W3 12、W4 7、W5 13、W6 12 成功。D65 の影響のある試験の集合と週末の試験（81 ファイル）：1798 成功、100 除外（sandbox 56、e5 41、e6 3）。全件の pytest は実行していない。
- **既存のコードの変更：** なし。週末の作業は新しいファイルだけ（`tests/support/e6_adapters.py`、`e6_tracefs.py`、`e6_capabilities.py`、`e6_export.py`、`e6_environment.py`、試験 5 ファイル、`deploy/e6/`、`tools/e6/`、文書）。

## 完了したもの、止まっているもの

| 区分 | 内容 |
|---|---|
| 完了 | W1〜W6（上の表） |
| 止まっている（環境） | 実の adapter（tracefs、systemd、受付の試み、P1 の journal の読み取り、kill の観測、外部の保護と実行、故障の注入）。すべて `AdapterSet().missing()` が名前で示す |
| 止まっている（承認） | 環境の準備、RunSpec の承認（一覧は空）、証拠の保管先、鍵の受け渡し |
| 残る仮の作業（環境に依存しない） | adapter からケースの実行の証拠（`CaseExecution`）を組み立てる harness の部品（W2 の interface と W3 の解析器をつなぐ）。E-6 の時間のケースの一覧を承認された計画と照合すること |

## 最終の確認（第 2 の batch）

- `ruff check src tests tools`：合格。`ruff format --check`：345 ファイル。`mypy`：345 ファイルで問題なし。`lint-imports`：10 契約を維持。各コミットの秘密情報の検査：0 件。
- 週末の試験（`tests/unit/test_weekend_*.py`、10 ファイル）：125 成功。
- 影響のある試験の集合（86 ファイル。Supervisor、broker、E-5・E-6、診断、移行、NV-1、週末）：1869 成功、100 除外（sandbox 56、e5 41、e6 3）。失敗なし。skip なし。全件の pytest は実行していない。

## 次の作業（正確に）

1. オーナー：D65（`0bf3778`）の独立の審査。週末のブランチは審査の対象ではない（仮）。
2. オーナー：環境の準備の承認の判断（`docs/e6/ENVIRONMENT_REQUIREMENTS.md`）。
3. 次の session（許可があれば）：`AdapterSet` から `CaseExecution` を組み立てる harness の部品を、偽の adapter で作る（`tests/support/e6_harness.py` の偽の観測を adapter の形に移す）。
4. 環境の承認の後：E-6 のカーネルの tracepoint の format ファイルから `e6_tracefs.FIELDS` を確かめ、`e6_capabilities` を実の VM の `/` で読む（それでも適格の確認は別の承認）。

---

# 第 2 の batch（W8〜W12、2026-12-01 の指示）

起点：`0852563ec862c345a7821016782b00adb2c8b0fb`（手元とリモートが一致）。D65 の審査の対象 `0bf3778` は変えない。

## W8：E-6 の要件の対応表

- **要件：** 指示の 4 章。出典は D55 7・9・11.1 章、D57 3・6・7 章、D53 4・7 章。
- **実装：** `tests/support/e6_requirements.py`（機械で読める一覧。101 行、14 群：P-5 18、自己診断 10（HC を 1 行と DQ-1〜9）、隔離 6、DS の受入 6、S-R04 6、回帰 9、確認と閉鎖 5、FC 9、SV 4、予約 1、資源 4、出力の上限 5、事前の確認 15、時間 3）。各行に出典、ケース、環境（L・V・V+root・I）、既存の試験、開発の実装、欠け、証拠、前提、阻害。`docs/e6/REQUIREMENT_TRACEABILITY.md` はそこから生成（手で編集しない）。
- **試験：** `tests/unit/test_weekend_requirements.py` → 6 成功（出典の表ごとの行の数、ID の重複なし、名指したケースの存在、定義したケースがどれかの要件に結び付く、各行の必須の欄、文書が生成の結果と同じ）。
- **あいまいな点（阻害として記録。推測で決めない）：** J-01・C-01 は D65 の最小の合成の定義で、承認された計画は J1・J2 を T-01・T-02 の停止の試験に、C1・C3 を閉鎖に当てる（名前の付いたケースの一覧はない）。最終の試験の数は固定しない。RES-3（CPU 1）は観測できる証拠が計画にない。P5-C・P5-D・P5-G・OL-2 は既存の試験の識別が未確定。ISO-X の手順は作成者がいない。
- **見つけたこと（D65 の基準は変えない）：** `e6_cases.FakeFaultAdapter` は FC-06（`release_while_stopping`）、FC-07・SV-01（`restart_unit`）、SV-02（`kill_main`）、SV-03（`kill_unit`）、SV-04（`stop_watchdog`）の故障の操作を持たない（`ValueError`）。D65 の試験はそれらを故障の adapter を通さずに直接作っていた。W9 で、故障の操作の抽象を足して扱う。
- **依存：** `e6_cases`。
- **次の作業：** W9。

## W9：adapter から CaseExecution を組み立てる harness

- **要件：** 指示の 5 章。D64-07（元の証拠だけ、受付の試みの記録の位置への結び付き）。
- **実装：**
  - `tests/support/e6_collect.py` の `collect_case_execution`（環境に依存しない調整）。順に：ケースが要る adapter を**最初に**確かめる（欠ければ名前の blocker、何も触らず何も作らない）→ 要求の検査（ケース、段階、trace の窓・cgroup・CPU、attempt）→ trace の窓を開く・unit の invocation を読む → 故障の操作 → `drive(probe)`（受付の試みは、試す停止の最中に `probe()` で行う。記録の位置に結び付くため、時点が意味を持つ。一度も試みなければ問題）→ trace を閉じて W3 で解析し、run・受付・boot・cgroup に結び付けた窓にする → unit の結果 → P1 の journal（要求した attempt 以外の結果は拒否）→ 観測した kill。**必ず**（失敗の後も）故障を戻し、開いた窓を閉じる。戻せない・閉じられないことは問題として残す。問題か blocker がある結果は実行の証拠を持たない（部分の PASS にしない）。
  - `tests/support/e6_fakes.py`：本物の Supervisor の論理と偽の cgroup の上の偽の adapter。W8 で欠けていた故障の操作（`release_while_stopping`、`restart_unit`、`kill_main`、`kill_unit`、`stop_watchdog`）を足した。unit の故障は KillMode=control-group の停止（委任したコンテナの停止と部分木の削除。D55 7.3、D34、D38）を真似てから、新しい invocation で開き直す。trace は合成の文字（W3 の形式）。
- **変更したファイル：** `tests/support/e6_collect.py`、`tests/support/e6_fakes.py`、`tests/unit/test_weekend_collect.py`。
- **試験：** `pytest tests/unit/test_weekend_collect.py` → 21 成功。FC-02〜05・09、FC-06、FC-07、SV-01〜04、RS-01 を harness の端から端まで集めて `evaluate_case` が PASS。FC-01 は診断の出所がなければ UNCONFIRMED（正直な結果）。blocker（何も触らない）、中断（故障を戻し、窓を閉じる）、戻しの失敗、別の attempt の P1 の結果、段階の違い、trace の消失、受付の試みのない実行。ruff、mypy 合格。
- **限界・あいまいな点：**
  - 偽の trace は合成の文字で、実の tracefs ではない。偽の unit の故障は systemd の動作の**模倣**で、その正しさは VM の上でしか確かめられない。
  - **あいまい（D65 の定義、変えていない）：** `e6_cases.STOP_SENDER` は SV-02 の停止の送り手を `harness` とする。主プロセスの異常終了の後、作業を止めるのは unit の停止（systemd）かもしれない（D55 7.3、E-5 の A）。合成の偽物は今の定義に合わせた。E-5 の A の証拠との照合が要る。後の統合の審査の対象。
  - FC-08 は W9 の偽物では P1 の journal を作らない（D65 の一つの実行の FC-08 は `test_d65_corrections_b.py` にある）。
- **依存：** W2、W3、`e6_cases`、`supervisor_world`。
- **次の作業：** W10（run 全体の調整役）。

## W10：run 全体の調整役

- **要件：** 指示の 6 章。
- **実装：** `tests/support/e6_coordinator.py` の `run_e6`。
  1. 仕様が承認の文書のままか（`verify_unchanged`。違えば何も動かさない）。
  2. 計画と manifest の照合を**受付の単位**で：manifest の各受付をちょうど 1 回、manifest の外はなし、同じケースと受付の重複なし、同じ trace の窓の識別の重複なし。重複と外のものは実行しない。計画にない受付は `missing`。
  3. 計画のケースとライフサイクルが要る adapter をすべて確かめる（欠ければ run 全体が BLOCKED、何も実行しない）。
  4. 各ケースを既存の上限のあるライフサイクル（`bounded_run`：保護が先、検証した後始末）の中で、`prepare` → 証拠の収集（W9）。時間の予算の使い切り、腕・上限・後始末・解除の失敗、外部の緊急の停止の発動を、ケースごとの結果にする。緊急の停止が発動したケースは `emergency`（`emergency_stop_is_not_evidence` により FAIL。Supervisor が期限を守った証拠にならない）。緊急の停止の状態を adapter が言えなければ問題。
  5. `finish`（run を終える：収集の封、Supervisor が記録を手放す）。生きた記録は判定しない。
  6. `RunEvidence` を作り `accept_e6` を呼ぶ。
  7. 報告：すべての結果（collected・blocked・failed・duplicate・unexpected・missing・emergency）を行に残す。一つでも成功以外があれば PASS にしない（失敗・重複・外・緊急は FAIL、欠け・blocker は UNCONFIRMED）。
- **偽の合成の run：** `tests/support/e6_fakes.py` の `coordinated_run`（FC-05・J-01・C-01 を一つの偽の世界で順に。受付は承認の前に割り当て、各ケースの `prepare` で登録するので重ならない。診断の収集を付け、承認する必要な一覧に、製品が出す削除の観測の数を書く：FC-05 の親は閉じた後の削除と、次の tick の不在の観測の 2 回）。`FakeRun`（ライフサイクルの adapter の偽物。緊急の停止を観測できる）。偽の kill の観測は時刻の窓つき（このケースの間の kill だけ）。
- **変更したファイル：** `tests/support/e6_coordinator.py`、`tests/support/e6_fakes.py`、`tests/support/e6_collect.py`（kill の観測をこのケースの時間の窓に限る）、`tests/unit/test_weekend_coordinator.py`。
- **試験：** `pytest tests/unit/test_weekend_coordinator.py` → 18 成功（全体の PASS、adapter の欠けで何も動かない、変えた仕様、計画にないケース、重複、manifest の外、ライフサイクルの 6 つの失敗、緊急の停止、一つの失敗が他に隠れない、報告がすべての結果を持つ、D65 の 2 つの隙の再現）。
- **見つけた D65 の隙（凍結した基準 `0bf3778` は変えない。後の統合の審査の対象）：**
  1. **受付の単位の照合がない**（`tests/support/e6_cases.py:793`、`accept_e6` の `executed = {x.case_id for x in evidence.executions}`）。ケースの識別でだけ照合するため、同じケースの別の受付が評価されずに残る。fault_case の母集団の判定は再生だけで PASS になる。**反例：** FC-05 の 2 つ目の受付が停止を確かめられないまま（KILL_REQUESTED）で、実行の証拠がない → `accept_e6` は PASS。再現：`test_weekend_coordinator.py::test_d65_gap_an_unevaluated_receipt_of_an_executed_case`。調整役は `missing` を報告し、UNCONFIRMED にする。
  2. **trace の窓の識別の重複**（同 `:781`、`windows = {w.window_id: w for w in evidence.traces}`）。同じ識別の窓は後のものだけが判定される。**反例：** 不完全な窓のあとに完全な窓（同じ識別）→ `accept_e6` は PASS、順を逆にすると PASS にならない。再現：`::test_d65_gap_a_duplicate_trace_window_id_hides_an_incomplete_one`。調整役は同じ窓の識別を持つ計画を `duplicate` にする。
  3. **（保守的、安全の側）** `evaluate_case` の「別の cgroup の kill」（同 `:598`）は、受付の target 以外のすべての kill を不合格にする。複数の受付が同じ時間に止まる run では、正当な別の受付の kill でも FAIL になる（偽の不合格）。調整役のケースは重ならないように順に行うことで避けた。安全の欠陥ではないが、統合の審査で範囲を決める必要がある。
  - 行番号は `0bf3778` と同じ（上の命令で確認）。
- **限界：** 合成の `drive` は偽の世界を直接動かし、`BoundedRun.call`（実の adapter の実行）を通らない。受付の試みは本物の操作で、受け入れられた試みは本物の予約を作る（承認されていない受付が記録に入る）。そのため、母集団のケース（J・C）では試みを行わない。実の E-6 では、試みの受付も承認の一覧に入れる設計が要る（未決定、阻害として記録）。
- **依存：** W9、D65 の `bounded_run`・`accept_e6`。
- **次の作業：** W11（証拠の書き出しの統合）。

## W11：証拠の書き出しの統合

- **要件：** 指示の 7 章。PF-10。W5（manifest）を W10（調整役の報告）につなぐ。
- **実装：** `tests/support/e6_artifacts.py`。
  - `inventory(spec)`：承認する成果物を仕様から決める（主記録とその head、診断の記録とその head（仕様が診断の一覧を要るとき）、必須の trace の窓ごとの生の trace の文字、適格の事実、run の報告）。
  - `export_run`：まだない新しいディレクトリへ、普通のファイルだけを link を通らずに（`O_NOFOLLOW`）、新しいファイルとして（`O_EXCL`）写す。ファイルごとと合計の大きさの上限。報告と事実を書き、manifest（W5）を run・仕様の digest・実行のコード E・収集の識別に結び付け、承認のコミット V を外の封筒（`export.json`）に書く。欠け・拒否・上限の超過が一つでもあれば `incomplete`（完全とは言わない）。鍵と秘密情報を含むファイルは W5 が拒否する。upload はしない。
  - `verify_export`：manifest の digest、各ファイル、manifest の外のファイル、承認する成果物の欠けと余分、run・仕様・E・収集・V の結び付き、報告の run と仕様。
  - 生の trace の文字を書き出せるように、W9 の `CollectionResult` に `raw_traces`（窓の識別 → `RawTrace`）を足した。
- **変更したファイル：** `tests/support/e6_artifacts.py`、`tests/support/e6_collect.py`、`tests/unit/test_weekend_artifacts.py`。
- **試験：** `pytest tests/unit/test_weekend_artifacts.py` → 8 成功（完全な書き出しと結び付き、既存のディレクトリ、診断の記録の欠け、合計の上限、link の成果物、書き出しの後の改ざんと余分、承認のコミットと実行のコードの違い・封筒の偽造、trace の成果物の結び付き（欠けと存在））。一時ディレクトリだけ。
- **限界：** 保管先と保管の承認は環境と承認が要る。書き出しは手元のディレクトリだけ。主記録の MAC の鍵は書き出さない（検証する人は別の承認で受け取る）。
- **依存：** W5、W9、W10。
- **次の作業：** W12（統合した合成の検証）。

## W12：統合した合成の検証

- **要件：** 指示の 8 章。
- **実装：** `tests/unit/test_weekend_integrated.py`。調整役（W10）→ 偽の adapter（W9）→ 元の証拠 → trace の処理（W3、SV-03 の停止の送り手）→ 書き出し（W11）→ 最終の受入（`accept_e6`）を端から端まで。統合の合格は「run が PASS、書き出しが完全、検証の問題なし」のすべて。`coordinated_run` に SV-03（unit の kill、合成の trace の窓）を任意の 4 番目のケースとして足した（unit の再起動で Supervisor の実行体が替わるので最後に行う）。
- **試験：** 18 成功。正：4 ケースの run が受け入れられ、trace の成果物が書き出される。負：adapter の欠け（BLOCKED）、承認されていない仕様（読み込めない。リポジトリの承認の一覧は空）、変えた仕様（何も動かさない）、必須のケースの欠け、受付の欠け（登録されない）、ケースと証拠の識別の重複、矛盾する証拠（このケースの間の別の cgroup の kill）、失敗したケース（停止の前の受付の試みが受け入れられる）、確かめられない終了、収集の中断（他の成功が失敗を隠さない）、trace の消失（書き出しも不完全）、準備の途中の失敗、時間の予算の使い切り、後始末の失敗、緊急の停止（Supervisor の期限の証拠にならない）、書き出しの不完全（run は PASS でも統合は不合格）、実の E-6 の入口は fail closed のまま（承認の一覧は空、すべての実の adapter が blocker、`pytest.skip` を使わない）。
- **合成の契約の確認と OS の実の強制の区別：** ここで確かめたのは、調整役・harness・判定器が、偽の観測に対して正しく振る舞うこと（契約の呼び出し側）。cgroup の kill、systemd の停止、tracefs、時間・プロセス・メモリーの強制、外部の緊急の停止が実際に効くことは、実の adapter と環境の適格の確認（別の承認）の後でしか確かめられない。

## 第 2 の batch のまとめ

| 区分 | 内容 |
|---|---|
| 完了 | W8〜W12 |
| 見つけた D65 の隙（記録のみ、基準は変えない） | (1) 受付の単位の照合がない（`e6_cases.py:793`）、(2) trace の窓の識別の重複（`:781`）、(3) 重なる run での「別の cgroup の kill」の偽の不合格（`:598`、保守的）。再現の試験は W10 の節 |
| あいまい（阻害として記録） | SV-02 の停止の送り手（`STOP_SENDER`）、時間のケースの一覧（J-01・C-01 は最小の合成の定義）、RES-3 の証拠、既存の試験の識別の未確定（P5-C・P5-D・P5-G・OL-2）、ISO-X の手順、受け入れられた受付の試みの扱い |
| 残る環境に依存しない作業 | 受付の試みの受付を承認の一覧に入れる設計（判断が要る）。DQ・ISO・RES の判定（`judge_isolation`・`judge_inbox`）を調整役のケースにつなぐこと（今は判定器だけ）。J・C 以外の時間の試験（T-01・T-02 の fork の繰り返し）の偽の run |
| 止まっている（環境・承認） | 実の adapter のすべて、環境の準備、RunSpec の承認、証拠の保管 |

## 次の作業（正確に）

1. オーナー：D65（`0bf3778`）の独立の審査に、この記録の D65 の隙 (1)(2)(3) と、SV-02 の送り手のあいまいさを含めるか判断する。
2. 統合の審査：W8〜W12（このブランチ）を、調整役の照合（受付の単位、重複、緊急の停止）と書き出しの完全さを中心に。
3. 次の session（許可があれば）：`judge_isolation`・`judge_inbox` の判定を調整役のケースとして組み込む（偽の adapter で）。受付の試みの設計の判断を待つ。

# 第 3 の batch：D67-B（D66 の指摘の訂正、2026-12-01 の D67 の指示）

> 文書の状態：**DRAFT**（仮。独立の再審査を待つ）。D66 の判定（W1〜W12 は FAIL、仮の実装）を受けた訂正。**D66 の指摘が解消したとは、ここでは判定しない。**
>
> - 起点：`d3bfe1e83968941a14810851284d4a007ca9cd3b`（手元とリモートが一致、作業ツリーはきれい、`0bf3778` を祖先に持つ）。
> - D67-A（`impl/phase-2-evaluation`、`e999321` まで push 済み）の記録は `docs/reviews/D67_D66_CORRECTIONS.md`。
> - 実環境の操作、故障の注入、setup script の実行、CI、費用、新しい依存関係はない。製品のコード（`src/`）は変えていない。

## B1：D67-A の cherry-pick

通常の `git cherry-pick -x`（衝突なし）。`git patch-id --stable` で内容が同じことを確かめた。

| D67-A（元） | このブランチ（結果） | patch-id |
|---|---|---|
| `7d06860`（D66-01） | `985e2e5` | 同じ |
| `5d69ffd`（D66-02・03） | `84ce6cd` | 同じ |
| `1a3ef61`（D66-04 共通） | `dd81fbf` | 同じ |
| `e999321`（D67-A の文書） | `7d92e5c` | 同じ |

同じ振る舞いの確認：D67-A の対象の組（`test_d67_a_*`、`test_d65_corrections_b`、`test_d63_corrections_b`、`test_d61_corrections_b`、`test_d59_e6_evidence`、`test_e6_real_env`）は、両方のブランチで 352 成功、3 除外。

## 修正の前の反例の再現（`d3bfe1e` の一時的な worktree）

| 指摘 | 出力 |
|---|---|
| D66-05 | 後始末の失敗・arm の不明・disarm の失敗・緊急の停止のどれでも、後のケースがすべて実行された（`statuses=['failed','failed','failed'] arms=3`、緊急は `['emergency','emergency','emergency']`） |
| D66-06 | 効果の後に `apply` が例外 → `restore` が呼ばれず、故障が残った（`still active = True`） |
| D66-07 | trace の窓の id `../../escaped` で、書き出しの外に `exp/escaped.txt` が作られた |
| D66-08 | 報告を書き換え、hash を計算し直し、manifest の行を重複させても `verify_export` は問題なし（`[]`） |
| D66-09 | `root/etc` を外へのリンクにすると外の `os-release` を読んだ（`{'ID': 'evil', ...}`）。`vm_cpus=True`、`vm_memory_bytes=-1.5`、`max_run_s=inf` が受け入れられた |
| D65 の隙 (1)(2) | W10 の「隙」の試験そのもの。D67-A の後は `accept_e6` 自身が拒否する（下の B2） |

## B2〜B6：コミットと対処

| コミット | 指摘 | 対処 | 回帰試験 |
|---|---|---|---|
| `9fb4560` B2 | D66-04（tracefs） | `signal_generate` の `code`・`grp`・`res` を保つ。TID→TGID は `note_tgid`（矛盾で不完全）。結果の対応は与えられたものだけ。入力の上限（本文、行、統計の塊、TGID の数）。偽の部品は SV-02＝ハーネスが主を kill → 主の終了 → systemd が作業を停止 → 作業の終了、SV-03＝systemd が unit 全体を停止。W10 の D65 の隙の 2 つの試験を、敵対的な条件のまま恒久の拒否の回帰試験に変えた | `test_weekend_tracefs.py`、`test_weekend_coordinator.py` |
| `ae828c7` B3 | D66-05・06 | run 全体の安全の処分（clean・ordinary_failure・unsafe・emergency・incomplete_recovery）。後の 3 つの後は、次のケースを準備・arm・開始しない（残りは `unexecuted`）。緊急の停止は保護の token ごと。prepare・drive・各 probe は事前の検査の門を通る（遅れた戻りは事後に検出した契約違反で、強制は外部の保護）。run の期限＝承認された各ケースの時間と終了処理の上限の和。終了処理（封印）は与えられた上限の保護の中（承認された値はまだない）。後始末の失敗は PASS にならない。収集の副作用は呼ぶ**前**に回復の責任を取り、上限のある冪等の回復を adapter の `is_active` で確かめる。確かめられなければ unsafe で停止 | `test_d67_b_harness.py`（14 件）、`test_weekend_coordinator.py`、`test_weekend_integrated.py` |
| `10df730` B4 | D66-07・08 | 書き出しの前にすべての id と名前を検査。ディレクトリの fd に結び付けた入出力（`/` から一つずつ `O_NOFOLLOW`）。祖先のリンク、特殊なファイル（非ブロックで開き読まない）、複数のリンク、ファイルと合計の上限、読む間の変更を拒否。一時的な名前に全部書き、同期して移す。完全さ・完全性・真正性・実行の判定を分ける（`assess_export`）。真正性は別に信頼された期待の digest が要る。再検証の元の入力（窓の統計・online CPU・窓・識別の入力、時計の関係、結び付き）を書き出す。manifest の重複の行は拒否 | `test_d67_b_export.py`（23 件） |
| `7155af7` B5 | D66-09 | 事実は root の中の通常のファイルからだけ（下の各要素をリンクを辿らずに開く）、上限と厳密な UTF-8。委任のパスは単純な相対のパス。adapter の文字列の重複の鍵は事実なし。設定は欄ごとの型（bool は数でない、有限・負でない、整数、空でない、制御文字なし、名前とパスの形）。上限は表現の限界で、承認された値ではない | `test_d67_b_config.py`（36 件） |
| `4fc5563` B6a | D66-10 A | 受付の試みの事前の承認（承認された manifest の受付の項目の `probes`：id、段階、操作、期待（拒否・受付）、最大回数、対象の停止の episode、許す副作用、承認された有限の割り当ての枠）。承認されない試み・回数の超過は行わない。受付は承認された未使用の枠だけ。前後の記録の位置を保つ。`judge_probes` が認証された記録と照合（予期しない受付、枠の外、枠の二重の使用、別の attempt は FAIL） | `test_d67_b_probes.py`（23 件） |
| `e24169d` B6b | D66-10 C〜E | C：判定のケース（IB-01、ISO-*、RES-PIDS・RES-MEM、RES-CPU、DIAG-01）を調整役で実行。RES-3 は証拠の契約だけ（観測の比較は承認された許容・作業・試行の数が要る：UNCONFIRMED のまま）。D：T-01・T-02 の偽の時間の場面（B より前に止めない・厳密な B、P1・P2 なしの停止、子の繰り返しの作成、H の後の確認は J1 FAIL、緊急の停止は証拠でない、B の前の回復は B で強制し J2 は UNCONFIRMED（受け入れた限界）、B の後の回復は FAIL）。E：OL-2 の直接の試験、P5-D・P5-G の対応、P5-C は未検証の提案、101 行の状態の分類と対応表の再生成 | `test_d67_b_i2.py`（31 件）、`test_d67_b_ol2.py`（2 件） |
| この記録のコミット B7 | — | この節、`test_weekend_adapters.py` の偽の試みを新しい protocol に合わせた | — |

## 阻害と、オーナーの判断が要る事項

| 事項 | 内容 |
|---|---|
| FC-08 の収集と調整役への接続（D66-10 B） | P1 は受付を実行の時に作る。承認された manifest は前もってそれを名付けられない。承認された attempt で結び付け、受付を P1 の journal から知る設計は RunSpec・manifest・CaseRequest の変更（設計の判断）。既存の一つの実行の FC-08（D65）は残る |
| 割り当ての枠と判定のケース（共通の層） | D67-A の `accept_e6` は、承認された受付ごとに実行を、承認されたケースごとに受付を求める。枠の受付と判定のケースはそれに当たらないため、使うと UNCONFIRMED のまま（安全側）。共通の層の訂正（次の D67-A 相当）が要る |
| RES-3 の比較 | 許容・作業・試行の数の承認 |
| 終了処理の上限 | RunSpec に終了処理（封印）の上限がない。合成の試験は合成の値 |
| signal の結果の対応 | E-6 のカーネルで未検証。環境の適格の確認で確かめる |
| 信頼された起動の部品 | 未実装。実の入口は `E6_NO_TRUSTED_LAUNCHER` で拒否 |
| P5-C | 古い DB の互換の対応は提案（未検証）。審査者の確認 |
| ISO-X | 独立の審査者の手順（脱出の探索はしない） |

## 手元の確認（D67-B、非 root。Docker・systemd・ネットワークなし）

| 命令 | 結果 |
|---|---|
| D67-A の対象の組（6 ファイル） | 352 成功、3 除外（`e6`） |
| `pytest -q -p no:cacheprovider` 対象の 25 ファイル（`test_d67_a_*`×3、`test_d67_b_*`×6、`test_d65_corrections_a/b`、`test_d63_corrections_b`、`test_d61_corrections_b`、`test_d59_e6_evidence`、`test_e6_real_env`、`test_weekend_*`×10） | 640 成功、3 除外 |
| `AGENTCORE_E6=1 AGENTCORE_E6_RUN_SPEC=/dev/null pytest -m e6 tests/unit/test_e6_real_env.py` | 3 件とも `E6_NO_TRUSTED_LAUNCHER` で失敗（skip なし） |
| `uv run --offline ruff check .`、`ruff format --check .` | 合格（356 ファイル） |
| `uv run --offline mypy` | 合格（356 ファイル） |
| `PYTHONPATH=src uv run --offline lint-imports` | 10 契約を維持 |
| `python3 -I tools/secret_scan.py --mode index` / `--mode commit --rev HEAD`（各コミット） | 0 件 |

件数は実行した試験の数。要件の 101 行は試験の数ではない。**全件の pytest は実行していない。** 最終の正式な試験の数は決めていない。

## 次の作業（正確に）

1. D67（A と B）の独立の再審査。D66 の指摘の受入はオーナーと審査者が判断する。
2. オーナーの判断：上の阻害の表（FC-08 の結び付け、共通の層の枠と判定のケース、RES-3 の比較、終了処理の上限）。
3. 環境の準備は別の承認。VM、配置、実の時間の移行、環境の適格の確認、E-6 の実行はしない。

# 第 4 の batch：D68-B（環境に依存しない統合の最終の sprint、2026-12-01 の D68 の指示）

> 文書の状態：**DRAFT**（仮。D67 と D68 の合同の独立の再審査を待つ）。オーナーの判断（D68）：母集団の三つの区分（固定の受付、上限のある動的な割り当て、受付に依らない実行）。**D66 の指摘の解消、D67・D68 の受入は、ここでは判定しない。**
>
> - 起点：`61903a4fb8a2b2f6f088b3144e2895c6fa6a0367`（リモートと一致、作業ツリーはきれい）。D68-A（`impl/phase-2-evaluation`、`8f5c1c5` まで push 済み）の記録は `docs/reviews/D68_POPULATION_INTEGRATION.md`。
> - 履歴の審査の対象は変えない：D65 `0bf3778`、W1〜W12 `d3bfe1e`。
> - 実環境の操作、故障の注入、setup script の実行、CI、費用、新しい依存関係はない。製品のコード（`src/`）は変えていない。

## B1：D68-A の cherry-pick

通常の `git cherry-pick -x`（衝突なし）。`git patch-id --stable` で同じ内容。共通の support のファイル（`e6_cases`、`e6_evidence`、`e6_independent`、`e6_harness`、`e6_trace`、`e6_identity`）は二つのブランチで同じ。

| D68-A（元） | このブランチ（結果） | patch-id |
|---|---|---|
| `7dc71b3`（A1・A2） | `cca15df` | 同じ |
| `15eaa73`（A3・A4 の試験） | `f3b64a8` | 同じ |
| `8f5c1c5`（D68-A の文書） | `ceb55f1` | 同じ |

同じ振る舞い：共通の対象の組（11 ファイル）は両方のブランチで 476 成功、3 除外。

## B2〜B6：コミットと対処

| コミット | 内容 |
|---|---|
| `71a7b16`（B3・B4・B5） | `run_e6` は run の期限、準備の予算、終了処理の上限を承認された RunSpec の `run_bounds` からだけ取る（別の `finalize` の引数を廃止）。上限か母集団の無い RunSpec は何も実行せずに拒否。計画は承認された instance と照合（固定は受付、動的は attempt、受付に依らないものは `judged`、各一度）。受付の試みは `AllocationProber` を通る：操作ごとに次の未使用の承認された枠を使い、その枠の前もって決めた受付の識別で試み、前後の記録の位置を `AllocationObservation` に残す。枠が無ければ試みない。動的な instance は操作の後に受付を解決し、`accept_e6` が認証された記録から結び付けを導き直す。受付に依らない実行は門を通して保護の中で集め、`accept_e6` が改めて判定（局所の判定だけでは足りない）。書き出しの結び付けに承認された母集団と上限を入れた |
| `500bb3d`（B2・B6） | `e6_fc08`：実際の P1・broker・Deadline Supervisor の論理を既存の偽の部品の上で一度に実行。承認された attempt と動的な枠は操作の前に固定。故障は次の開始で親の cgroup を除く（受付は前もって分からない）。開始の報告が失われ、対象は KILL_UNCONFIRMED、P1 は OUTCOME_UNKNOWN、同じ attempt の費用の保留が残る。P1 の結果は P1 自身の journal から。生成された受付は操作の後に解決し、`accept_e6` が認証された記録から結び付ける。同じ supervisor の固定の C-01 が承認された除去の inventory を与える（共通の層は空の inventory を受け入れないため） |
| この記録のコミット | 対応表の更新（101 行）と生成した文書、この節 |

## D68-B の統合の場面（合成）

| 場面 | 結果 |
|---|---|
| 固定の受付（FC-05・J-01・C-01）と、正しく拒否された試みの使われない条件付きの枠（`coordinated_run`） | PASS |
| 認証された結び付けの動的な受付：FC-08 を実際の P1・broker・DS で（`fc08_run`） | PASS（KILL_UNCONFIRMED、OUTCOME_UNKNOWN、費用の保留、試みは拒否） |
| 受付に依らない判定のケース（ISO-NNP） | PASS（`accept_e6` が元の証拠で判定） |
| 承認された終了処理と書き出し | 書き出しは完全で、信頼された digest で formal。digest なしでは formal でない |
| 受付の試みの受け入れ（承認された予約の枠） | 共通の層の `population_run`（D68-A）で PASS。調整役での受け入れの場面は作っていない（予約の終わりの診断の inventory を合わせる必要があるため。限界として記録） |
| CPU（RES-CPU） | 局所の合成の判定は PASS、`accept_e6` は UNCONFIRMED（資格にならない） |

負の場面（`test_d68_b_integration.py`、`test_d68_a_population.py`、D67 の回帰試験）：固定の受付の欠け、必須の動的な割り当ての欠け、承認されない割り当て、枠と受付の重複、受付のすり替え、別の run と別の attempt の証拠、誤って受け入れられた試み、隠された失敗した episode（D65 の隙の試験）、受付に依らないケースの欠け、作られた判定、誤って解放された費用の保留、承認されない終了処理の上限（引数が無い）、終了処理の時間切れ、安全でない後始末、緊急の停止、書き出しの証拠の欠けと未認証。

## 変えた既存の試験の期待と、代わりの範囲

| 試験 | 変更 | 理由と代わり |
|---|---|---|
| 調整役を呼ぶ W・D67 の試験（`test_weekend_coordinator`・`_integrated`・`_artifacts`、`test_d67_b_export`・`_harness`・`_i2`・`_probes`） | `finalize=c.finalize` を削除 | 終了処理の上限は承認された RunSpec からだけ（D68-A3・B5）。代わり：`test_d68_b5_*` |
| `test_d65_gap_an_unevaluated_receipt_of_an_executed_case` | 追加の受付を承認された固定の instance に入れる | 母集団のある RunSpec では各受付が instance に属する。性質（計画されない受付は PASS にならない）は同じ |
| `test_d66_05_probes_beyond_the_approved_operations_are_refused` | 10 回の承認を 10 個の拒否の枠で表す | 試みの仕組みが承認された割り当てになった。性質（操作の上限で門が拒否）は同じ |
| `test_d66_05_a_case_that_cannot_fit_the_run_deadline_is_never_started` | 期限を承認された合計（合成の 50 秒）に、保護の解除を 16 秒に | 期限は承認された `total_s`。性質は同じ |
| `test_d66_10_a_an_unexpected_admission_fails_the_run` | 「manifest の外」の代わりに、承認された枠の名を確認 | 試みは枠の前もって決めた受付の識別を使うため、予期しない受付は枠に結び付き、なお FAIL |
| `test_d66_10_a_an_unauthorized_probe_is_never_made` | 承認の除去を割り当ての除去に | 同上。性質は同じ |
| `test_d66_10_c_*`（判定のケース） | 判定のケースは承認された受付に依らない instance。RES-CPU は共通の CPU の証拠 | 基準は承認された instance から（呼び出し側の値を廃止）。未承認の基準は blocked |
| `test_d66_10_e_*`（対応表） | FC-08 の状態を owner_decision から environment_dependent に | D68 の判断で設計の判断が解消。実の故障の adapter は環境に依存 |

削除・skip した試験はありません。

## 対応表（101 行。行の数で、試験の数ではない）

owner_decision 1（RES-3：実の CPU の基準）、unverified 2（P5-C の古い DB の対応の提案、ISO-X の独立の手順）、missing 0、environment_dependent 80、fake_product 13、synthetic_validator 5。FC-08・P5-4・UO-1 は動的な割り当てで実装（実の故障の adapter が要るため environment_dependent）。受付に依らないケースの行は「`accept_e6` の受付に依らない instance」を追記。最終の正式な試験の数は決めていない。

## 手元の確認（D68-B、非 root。Docker・systemd・ネットワークなし）

| 命令 | 結果 |
|---|---|
| 共通の対象の組（11 ファイル：`test_d68_a_*`×2、`test_d67_a_*`×3、`test_d65_corrections_a/b`、`test_d63_corrections_b`、`test_d61_corrections_b`、`test_d59_e6_evidence`、`test_e6_real_env`） | 476 成功、3 除外（`e6`） |
| 対象の 28 ファイル（上の 11、`test_d68_b_integration`、`test_d67_b_*`×6、`test_weekend_*`×10） | 761 成功、3 除外。失敗・エラー・skip なし |
| うち `test_d68_b_integration.py` | 25 成功 |
| `AGENTCORE_E6=1 AGENTCORE_E6_RUN_SPEC=/dev/null pytest -m e6 tests/unit/test_e6_real_env.py` | 3 件とも `E6_NO_TRUSTED_LAUNCHER` で失敗（skip なし） |
| `uv run --offline ruff check .`、`ruff format --check .` | 合格（361 ファイル） |
| `uv run --offline mypy` | 合格（361 ファイル） |
| `PYTHONPATH=src uv run --offline lint-imports` | 10 契約を維持 |
| `python3 -I tools/secret_scan.py --mode index` / `--mode commit --rev HEAD`（各コミット） | 0 件 |

全件の pytest は実行していない。

## 残る環境に依存しない隙と、オーナーの判断

- 調整役での「正当に受け入れられた試み」の場面は無い（共通の層の `population_run` で受入を確かめた）。
- 共通の `accept_e6` は空の診断の inventory を受け入れない（承認された空の範囲を表す欄が RunSpec に無い）。FC-08 の場面は固定の C-01 で補った。
- 拒否そのものは主記録に事象が無く、harness の観測と記録の範囲で示す。
- オーナーの判断：RES-3 の実の基準（許容・作業・試行の数）、実の run と終了処理の上限の値、信頼された起動の部品と書き出しの digest の出所、P5-C の対応の確認。
- 環境に依存：実の adapter（故障の注入、systemd、tracefs、受付の試み、P1 の journal、外部の緊急の停止、証拠の保管）、信頼された起動の部品（`E6_NO_TRUSTED_LAUNCHER` を保つ）。

## 次の作業（正確に）

1. D67 と D68（A と B）の合同の独立の再審査。
2. オーナーの判断（上の一覧）。
3. 環境の準備は別の承認。VM、配置、実の移行、環境の適格の確認、E-6 の実行はしない。

# 第 5 の batch：D70-B（D69 の指摘への訂正と体系的な検証、2026-12-01 の D70 の指示）

> 文書の状態：**DRAFT**（仮。D71 の独立の審査を待つ）。D69 の独立の審査は二つの対象とも FAIL。**D69 の指摘の解消は、ここでは判定しない（D71 が判定）。**
>
> - 起点：`2eded32b427ae6b7f04c1f14ac382f0ad2254d74`（リモートと一致、作業ツリーはきれい）。D70-A（`impl/phase-2-evaluation`、`66c9ce0` まで push 済み）の記録は `docs/reviews/D70_D69_CORRECTIONS.md`（このブランチにも cherry-pick 済み）。
> - 履歴の審査の対象は変えない：D65 `0bf3778`、W1〜W12 `d3bfe1e`、D67-B `61903a4`、D68-B `2eded32`。
> - 実環境の操作、故障の注入、setup script の実行、CI、費用、新しい依存関係はない。製品のコード（`src/`）と主記録の形式は変えていない。

## B1：D70-A の cherry-pick

通常の `git cherry-pick -x`（衝突なし）。`git patch-id --stable` で同じ内容。共通の support のファイル（`e6_cases`、`e6_evidence`、`e6_harness`、`e6_independent`、`e6_observations`、`e6_trust`、`e6_cpu_fixture`）は二つのブランチで同じ。

| D70-A（元） | このブランチ（結果） | patch-id |
|---|---|---|
| `4a2502d`（観測の契約と訂正） | `eccb41b` | 同じ（`bd451dfdf9cf…`） |
| `f960647`（体系的な検証） | `a320ed5` | 同じ（`6c4909e261e2…`） |
| `66c9ce0`（D70-A の文書） | `5115ce4` | 同じ（`a4217873b6c1…`） |

## B2〜B6：コミットと処置（解消の判定ではない）

| コミット | 指摘 | 内容 |
|---|---|---|
| `ba48ae9` | 共通の契約の統合、D69-04、D69-07、D69-01（計画） | 調整役は収集の主体の信頼の出所（起動の部品が渡す。試験では合成）が無ければ何も実行しない。受付の試み、動的な操作（完了の時点で一度）、後始末（記録の窓に見える予約の終わり、P1 の journal に残る費用の保留）、受付に依らない実行、P1 の journal の最終の読み取りを、信頼された収集の主体が観測（承認の名札から作らない）。**D69-04**：受付のケース、受付に依らない実行、終了処理に一つの安全の処置の経路（`_dispose`）：その lifecycle の token の緊急の状態を**最初に**確かめ、次に後始末・保護の失敗と不明の状態（unsafe）、最後に通常の失敗。止める処置の後は、どの作業も始めない。**D69-07**：開始の時に一つの不変の絶対の期限。終了処理の時間を予約し、期限までに終われない終了処理は開始しない（それを超える保護を張らない）。出力は上限のある決定的な計上（循環・深すぎ・対応しない型は拒否、上限を超えた時点で止める）。ケースの中の adapter の呼び出しはすべて門の段階（前に回数と時間、後で遅れと出力を検出。後の検査は強制ではない）。動的な instance は承認された attempt ごとに計画 |
| `2b60269` | D69-08、D69-09 | **D69-08**：書き出しは承認された RunSpec、信頼された観測の流れ、各実行の元の証拠、受付に依らない実行、診断の収集（常に）、記録、trace、事実、結び付き、時計を含み、鍵は含まない（bytes は拒否）。必要な証拠が無ければ不完全。`e6_replay` は権威の側の承認された spec の digest・保持された書き出しの digest・記録の鍵・収集の信頼の出所で、書き出した元の証拠から判定をやり直す（報告は比べるだけ）。改ざん・欠け・すり替えは再現されない。完全性・欠けのなさ・真正性・正しさは分けて報告。**D69-09**：書き出し全体（成果物、manifest、封筒）を書く前に用意して大きさを確定。予算を超えれば決まった小さな「不完全」の封筒だけ（それも入らなければ何も）書く。`bytes_written` は書いた量で、ディスクの上と一致。一時ファイルは最後の名前に移るので、ピークは最終の大きさ |
| `d1fc6c3` | §15A・C・D、§16 | 受け入れられた試み（下）、単独の FC-08（下）、P5-C（下）、統合の体系的な検証（下） |
| この記録のコミット | — | 対応表の更新（101 行）と生成した文書、この節 |

## 反例（作り直したもの）の前と後

前は凍結した `2eded32` の一時的な worktree での手元の再現（scratch の script、試験には含めない）。

| 指摘 | 前（`2eded32`） | 後（恒久の試験） |
|---|---|---|
| D69-04 | Type C の収集の例外の間に緊急の停止：処置は `ordinary_failure`、次の Type C も実行された | `emergency`、次は unexecuted（`test_d70_b_lifecycle.py::test_d69_04_a_type_c_exception_during_an_emergency_is_an_emergency`） |
| D69-07 | 合計 50 秒（合成）、解除が各 14 秒：終了処理を 42 秒に開始し、52 秒までの保護を張った（4 回目の arm） | 開始しない、arm は 3 回、FAIL・unsafe（`test_d69_07_the_finalization_never_starts_after_the_deadline`） |
| D69-07 | 2 MB の mapping の出力が 0 バイトと数えられ、判定は PASS | 出力の上限で失敗（`test_d69_07_structured_output_is_accounted`） |
| D69-09 | 予算 21,195 バイト（成果物の合計）で 22,597 バイトを書き、complete と報告 | 予算ちょうどで complete、1 バイト少なければ incomplete で予算の内（`test_d70_b_export.py::test_d69_09_*`） |
| D69-08 | 書き出しは記録・事実・報告・結び付き・時計だけ（観測、実行の元の証拠、RunSpec なし） | 元の証拠から再現（`test_d69_08_the_replay_re_derives_the_verdict`）、報告を信じない（`..._never_trusts_the_report`） |

## D70-B の統合の場面（合成）

| 場面 | 結果 |
|---|---|
| 正当に受け入れられた試み（§15A、`coordinated_run(admitted_probe=True)`）：J-01 の承認された枠を停止の確認の後に使う | PASS。観測は受け入れ・一度だけの枠の消費・記録の予約・予約の終わり（後始末）。書き出しと再現も PASS。拒否として承認、後始末の欠け、二度目の使用は PASS にならない |
| 単独の FC-08（§15C、`fc08_run(standalone=True)`）：C-01 なし、承認された空の診断の inventory、実際の P1・broker・DS の論理 | PASS。P1 の結果は journal の位置付きの最終の読み取り（attempt の head と一致）。書き出しと再現も PASS。承認の無い空は UNCONFIRMED、費用の解放は FAIL、位置の無い読み取りは PASS にならない |
| P5-C（§15D） | 要件を特定（`docs/design/phase-2/WP2-04_P5.md` の C：生存の記録は 1 つで追記しない、以前の版の DB を開ける）。三つに分けた：(1) heartbeat の上書き（`test_wp2_04_p5.py::test_item_c_one_liveness_record_overwritten`）、(2) 古い journal の互換（`test_wp2_01_journal_v4.py::test_phase1_journals_open_with_the_same_meaning`）、(3) 古い journal の上の監視（`test_d70_b_p5c.py`：Phase 1 の実の v3 journal 4 種で監視の周期を回し、生存の記録は journal の外に 1 つ、古い事象と表は不変、新しい事象は v4、journal は検証でき同じ状態に開き直せる） |
| 体系的な検証（§16、`test_d70_b_mutations.py`） | adapter の呼び出しの各境界（24 まで、全部）で失敗を注入、単独と緊急の停止との組み合わせ。性質：PASS にならない、緊急は必ず緊急、止める処置の後に作業なし、期限を超える保護なし。組み合わせ：遅い終了処理＋出力の超過、予期しない受け入れ＋後始末の失敗、途中の操作＋token の欠け |

## 変えた既存の試験の期待と、代わりの範囲

| 試験 | 変更 | 理由と代わり |
|---|---|---|
| 調整役を呼ぶ試験（`test_weekend_coordinator`・`_integrated`・`_artifacts`、`test_d67_b_export`・`_harness`・`_i2`・`_probes`、`test_d68_b_integration`） | `trust=SYNTHETIC_TRUST` を渡す | 信頼の出所が無ければ何も実行しない（D70）。代わり：`test_d69_08_a_run_without_evidence_exports_incomplete` |
| `test_d66_05_probes_beyond_the_approved_operations_are_refused` | FC-05 の合成の `max_operations` を 20 に | adapter の呼び出しをすべて数える（既定の合成の値は 64）。性質（10 回の試みは収まらず門が拒否）は同じ |
| `test_d68_b2_a_released_cost_hold_fails` | 偽の journal が位置付きの読み取り（`readings`）でも RELEASED を返す | P1 の結果は journal の読み取りから（D69-03）。性質は同じ |
| `test_d68_b2_a_receipt_of_another_attempt_is_never_linked` | 「s-fc08: refused, yet」の代わりに「s-fc08: the operation is unknown」 | 収集の主体は観測しなかった拒否を主張しない。「manifest の外」の FAIL は同じ |
| `test_d66_10_c_*`、`test_d68_b4_cpu_enforcement_stays_unqualified` | CPU の試行に測定の識別と counter の系列、基準に不確かさの上限、文言は「only under formal acceptance」 | D69-05 の契約。性質（資格にならない）は同じ |
| 書き出しの合計の上限の試験（`test_the_total_size_bound_holds`） | 変更なし（文言「total bound」を保った） | — |
| fixture（`coordinated_run`、`fc08_run`） | 合成の `max_operations` 64、`max_output_bytes` 1 MiB | adapter の呼び出しをすべて数え、構造の出力を計上するため |

削除・skip した試験はありません。

## 対応表（101 行。行の数で、試験の数ではない）

owner_decision 1（RES-3）、unverified 2（ISO-X の独立の手順、P5-C：要件を特定し三つの部分を試験したが、対応は独立の審査の確認まで unverified のまま）、missing 0、environment_dependent 80、fake_product 13、synthetic_validator 5。FC-08 の行に単独の FC-08、受付に依らないケースの行に信頼された観測の結び付きを追記。最終の正式な試験の数は決めていない。

## 手元の確認（D70-B、非 root。Docker・systemd・tracefs・ネットワークなし）

| 命令 | 結果 |
|---|---|
| `uv run --offline python -B -m pytest -q -p no:cacheprovider` に E-6 の対象の全ファイル（`tests/unit/test_d6*_*.py`、`test_d70_*.py`、`test_weekend_*.py`、`test_e6_real_env.py`、`test_d59_e6_evidence.py`） | 956 成功、3 除外（`e6`）、失敗・エラー・skip なし |
| うち D70-B の新しい試験（このブランチだけ） | 54（`test_d70_b_lifecycle` 18、`_export` 18、`_scenarios` 8、`_mutations` 6、`_p5c` 4） |
| うち D70-A の共通の新しい試験（両方のブランチ） | 95（`test_d70_a_population` 51、`_independent` 28、`_mutations` 16） |
| `uv run --offline python -B -m pytest -q -p no:cacheprovider tests`（全件） | 4289 成功、134 除外（印：sandbox 56、simulation 34、e5 41、e6 3）、失敗・エラーなし（200 秒）。最初の全件の実行では、P5-C の状態を unverified から外した変更が既存の試験 `test_d66_10_e_the_inventory_names_every_judged_case_and_each_row_once` に失敗した（1 件）。独立の確認の前に確定とするのは過大な主張なので、P5-C を unverified に戻した（試験は変えていない）後の結果 |
| `AGENTCORE_E6=1 AGENTCORE_E6_RUN_SPEC=/dev/null pytest -m e6 tests/unit/test_e6_real_env.py` | 3 件とも `E6_NO_TRUSTED_LAUNCHER` で失敗（skip なし） |
| `uv run --offline ruff check .`、`ruff format --check .` | 合格（373 ファイル） |
| `uv run --offline mypy` | 合格（373 ファイル） |
| `PYTHONPATH=src uv run --offline lint-imports` | 10 契約を維持 |
| `python3 -I tools/secret_scan.py --mode index` / `--mode commit --rev HEAD`（各コミット） | 0 件 |

## 前提、環境に依存するもの、残る局所の欠け

- **前提**：受付の試みの副作用と予約の終わりは、収集の主体が主記録の窓から読む（`record_window`）。実の収集の主体は同じものを実の記録から読む必要がある。P1 の journal の位置は費用の予約の ledger の最後の entry（`entry_seq`）。
- **環境に依存（実環境の資格が要る）**：実の adapter（故障の注入、systemd、tracefs、受付の試み、P1 の journal の読み取り、外部の緊急の停止、証拠の保管）、信頼された起動の部品と収集の鍵の配送（`E6_NO_TRUSTED_LAUNCHER` を保つ）。
- **局所の欠け（環境に依存とはしない、D71 で扱う）**：DIAG-01 の受付に依らない証拠は、その digest が診断の記録の元の path を含むため、別の場所での再現では観測と一致しない（`e6_replay` に記録）。HMAC の鍵の保護は同じプロセスの中では主張しない。
- **オーナーの判断**：RES-3 の実の基準（不確かさの上限を含む）、実の run と終了処理の上限、信頼された起動の部品・収集の鍵・オーナーの anchor の配送・書き出しの digest の保管、必須の診断の観測を持つケースの集合の確認、P5-C の三つの対応の確認。

## 次の作業（正確に）と再開の手順

1. D71 の独立の審査（A と B）。D69 の指摘の解消は D71 が判定する。
2. 再開：`docs/STATUS.md`、`docs/reviews/D70_D69_CORRECTIONS.md`、この節を読み、A と B の HEAD をリモートで確かめる（A は `66c9ce0`、B はこの記録のコミット）。
3. 環境の準備は別の承認。VM、配置、実の移行、環境の適格の確認、E-6 の実行はしない。

---

## D72：D71 の指摘への限定した訂正（B）

> 状態：**DRAFT**（独立の審査を受けていない。次の審査は D73）　作成：2026-12-02。共通の記録は A の `docs/reviews/D72_D71_CORRECTIONS.md`。
>
> 変わらないこと：E-5 は正式に受入済み。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実の実行はない。`E6_NO_TRUSTED_LAUNCHER` は実の入口で保つ。`src/` と主記録の形式は変えていない。

| 項目 | 値 |
|---|---|
| 開始 | `1bfe01f31665c129c7d0d79a3e8d5ef9f208df2a`（リモートで一致を確認） |
| 共通（A からの `cherry-pick -x`） | `903afe1`（← A `df75c23`）、`dd465cc`（← `096103a`）、`b86ca39`（← `556634e`）、`22c864b`（← `9c2be5f`）。共通のファイルは A と同じバイト列 |
| B 固有 | `0d43c6b`（coordinator、finalization、export、replay、FC-08、lifecycle）、この記録のコミット |

**B 固有の訂正：**

- D71-02：動的な操作は drive の前に予約し、承認された操作が制御された境界にあることを確かめる。観測の操作は `DispatchMonitor`（FC-08 の世界：sandbox の `start` と supervisor の `reserve`）が見たもの。`PlannedCase.operation` は削除。動的なケースのある run は `dispatch_monitor` の adapter を要する（無ければ BLOCKED）。
- D71-04：P1 の journal の最後の読み取りを予約された finalization の保護された lifecycle の中へ移した（予算、token、共通の処分）。失敗は `final_reading` の lifecycle の観測として記録し、run は終える（証拠は不完全、受入は UNCONFIRMED）。停止した run では読まない。
- D71-05：run の上限と時計の関係（`lifecycle:run`）、各 lifecycle（ケース、判定、最後の読み取り、finalization）を観測する。export の `clock.json` は観測された関係を `observed` に持つ。replay は `e6_lifecycle.lifecycle_verdict` で元の証拠から実行全体の判定を導き、ケースの受入と合わせる（`whole_run_verdict`）。報告は比べるだけ。
- D71-06：FC-08 の reader は P1 の journal の read-only の snapshot を取り、読み取りはそこから再構成する。export は snapshot を SQL の文字列（`p1/journal-final.sql`）で持つ（二進のファイルは secret scan が拒否し、それは緩めない）。snapshot のない run は空の文字列で、replay は欠けとして扱う。
- D71-07：W13 の DIAG-01 の判定の延期（`DEFERRED`）を移植し、DIAG-01 の証拠は finalization の後（収集が完了した後）に観測する。最終の受入が判定する。

**変えた期待（弱めたものはない）：**

- `test_d70_b_scenarios.py::test_15c_fc08_alone_passes_...`：`journal_seq == attempt_head` を求めていた（D71-06 の欠陥そのもの）。二つの位置が別で、snapshot が一つあることを求める。
- `test_15c_a_released_cost_hold_fails_alone`、`test_d68_b_integration.py::test_d68_b2_a_released_cost_hold_fails`：reader の RELEASED の主張は P1 の journal と食い違うので「contradicts the journal」で FAIL（実の解放は A の `test_d72_a_p1.py`）。
- `test_15c_without_a_journal_reading_...`：reader が snapshot を取れない場合に置き換え（同じく PASS にならない）。
- `test_d70_b_export.py`：`CollectorTrust` に session を渡す。
- `test_d67_b_i2.py`：P5-C は D71 が局所の要件の範囲で解決したので `fake_product`（以前は `unverified`）。要件の一覧は 101 行のまま。`docs/e6/REQUIREMENT_TRACEABILITY.md` を再生成。

**確認（実効の UID 0。`-m "not privileged and not sandbox and not simulation and not e5 and not e6"` を明示し、ファイルを明示して選んだ。全件と実の e6 の印は実行していない）：**

| 命令 | 結果 |
|---|---|
| `uv run --offline python -B -m pytest -q -p no:cacheprovider -m "<上の式>"` に `tests/unit/test_d6*_*.py test_d7*_*.py test_weekend_*.py test_e6_real_env.py test_d59_e6_evidence.py`（43 ファイル） | 1036 成功、3 除外（`e6`）、失敗・エラー・skip なし。うち D72 の B 固有の新しい試験 21（`test_d72_b_lifecycle.py`）、A からの共通の新しい試験 59 |
| ruff check、ruff format --check、mypy、lint-imports、secret scan | 合格（380 ファイル、10 契約、秘密 0 件） |

D70 の確認の範囲の記録の限界（実効の UID、印の式、ログ、JUnit がない）は A の記録の6章。

**残る前提：** 信頼された起動の部品、実の adapter（P2・DS の socket、Docker、P1 の journal の実の場所）、外部の緊急の停止、VM の外の保管、鍵と anchor の配送、適格の確認。RES-3 の実の基準と ISO-X の手順の作者はオーナーの判断。

---

## D74：D73 の指摘への限定した訂正（B）

> 状態：**DRAFT**（独立の審査を受けていない。次の審査は D75）　作成：2026-12-02。共通の記録は A の `docs/reviews/D74_D73_CORRECTIONS.md`。D73 の pytest の実行は収集の前に阻まれたので、下の結果は開発の側の報告であり、独立に確認されたものではない。
>
> 変わらないこと：E-5 は正式に受入済み。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実の実行はない。`E6_NO_TRUSTED_LAUNCHER` は実の入口で保つ。`src/` と主記録の形式は変えていない。

| 項目 | 値 |
|---|---|
| 開始 | `1c0f04c6bb8c3de0c54a5c04a727003072cdf753`（リモートで一致を確認） |
| 共通（A からの `cherry-pick -x`） | `24bc0b3`（← A `43c3c53`）。共通のファイルは A と同じバイト列 |
| B 固有 | `6284d1c`、この記録のコミット |

**B 固有の訂正：**

- D73-01：FC-08 の境界（supervisor の `reserve`、sandbox の `start`）は target の識別と明示の plan（reserve の後に sandbox_run）を持つ。動的な操作は承認された slot の認可を drive の間だけ境界に開き、drive が失敗しても閉じて観測する。承認された slot の probe は、記録から導く phase と slot の target で境界で認可する。fixture の準備は明示の認可。
- D73-03：run の観測は二つの時計を一点で読み、元の開始を記録する。lifecycle の観測は token ごとの arm、clean-up（結果）、disarm の時刻を実の呼び出しから持つ。lifecycle の判定は承認された母集団を正確に照合し、token、既知の緊急の状態、disarm の前の検証された clean-up、絶対の期限、作業の上限、finalization の予備を求める。
- D73-04：export の P1 の snapshot は構造化された JSON のデータ（`p1/journal-final.json`）。
- D73-05：replay は再構成した証拠を返し、権威の束は実の export と replay から作る。

**基準 `1c0f04c` での再現：** FC-08 の case の lifecycle を除いて封じ直すと PASS、token と緊急の状態を None にすると PASS、開始 0 秒・最初の観測 10 秒・承認された上限 600 秒・完了 601 秒で PASS（三つとも再現）。訂正後はどれも PASS にならない（`test_d74_b_lifecycle_formal.py`）。

**変えた期待（同等以上の置き換え）：** `test_d72_b_lifecycle.py` の D71-02 の 3 件（境界での拒否、`mark()` の代わりに `refused`）と時計の項目の名前。`test_d68_b_integration.py` の `an_unexpected_admission`（早すぎる probe は境界で phase により拒否され、受け付けられない）と `a_substituted_receipt`（同じ差し替えが観測の結び付けで先に見つかる場合も FAIL として受け入れる）。削除・skip した試験はない。

**確認（実効の UID 0。`-m "not privileged and not sandbox and not simulation and not e5 and not e6"` を明示）：**

| 命令 | 結果 |
|---|---|
| `uv run --offline python -B -m pytest -q -p no:cacheprovider -m "<上の式>"` に `tests/unit/test_d6*_*.py test_d7*_*.py test_weekend_*.py test_e6_real_env.py test_d59_e6_evidence.py`（45 ファイル） | 1067 成功、3 除外（`e6`）、失敗・エラー・skip なし。D74 の新しい試験：B 10、共通 23 |
| ruff check、ruff format --check、mypy、lint-imports、secret scan | 合格（382 ファイル、10 契約、秘密 0 件） |

**D72 の選択のファイルの数：** D72 の B の選択は 43 ファイル（この報告の D72 の節のとおり）。A の共通の記録の「47」は誤りで、D74 の共通の記録で訂正した。要件の一覧は 101 行のまま、P5-C は解決済みのまま。

**残る前提：** 境界は同じプロセスの中の合成、FakeE6World には境界がない、保護の時刻は coordinator が見た呼び出しの時刻。信頼された起動の部品、実の adapter、外部の緊急の停止、VM の外の保管、鍵と anchor の配送、適格の確認。RES-3 の実の基準と ISO-X の手順の作者はオーナーの判断。
