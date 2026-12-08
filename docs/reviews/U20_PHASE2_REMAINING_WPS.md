# U20 Phase 2 の残りの WP の下調べと、先に作れる所の計画

> 文書の状態：**DRAFT**（2026-12-08）。文書だけで、code は変えていない。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。調べた木は `57a155d`（U19 の後）。
> - 出どころ：
>   - `docs/design/phase-2/PHASE_2_IMPLEMENTATION_PLAN.md`（1 章の順序、2 章の WP、2.5 の Batch、3 章の完了の条件）。
>   - `docs/STATUS.md`。
>   - U07・U13〜U19 の文書。
>   - 並行の試作の枝 `dev/parallel-wp2-09-prototype`〜`dev/parallel-wp2-15-prototype`（W24〜W29。`348caad` の `W24_W29_FUNCTIONALITY_MAPPING.md`）。
>   - `WP2-11_GRADING_SPEC.md`。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。大きさは U の単位（小：1 U、中：2 U、大：3 U 以上）での【推測】。

## 1. 要約

- **今の状態**【確認済み】：
  - Phase 2 は 9/15（STATUS）。
  - WP2-01〜08 と 11 は、実装と試験が済んで、審査待ち。
  - WP2-09・10・12・13・14・15 は、本番の実装が無い。ただし WP2-12 は、④が `dev/post-sg1` で段 1（合成の世界）を作った（U15a〜U19）。
  - WP2-09〜15 には、並行の枝に隔離した合成の試作（W24〜W29、`tests/prototypes/wp2_xx`）がある。どれも仮のもので、受入ではない。W29 は内部で暫定の受入、正式の実装は許可されていない。
  - 試作は A（`impl/phase-2-evaluation`）にも `dev/post-sg1` にも入っていない（`tests/prototypes/` は両方とも `c6_foundation` だけ）。
- **計画の順序**：WP2-09・10・12・13 は Batch 3 で、SG-1 の合格と信頼しないコードの実行の承認の後。WP2-14・15 は Batch 4。
  - `dev/post-sg1` での④の作業は、SG-1 の後に取り込むための準備（合成、$0）。Batch 3 の開始ではない（U07 の位置づけ）。
- **④が `dev/post-sg1` で先に作れるもの**（承認も機械も要らない。詳しくは 3 章）：
  - 1 位：試行の作業ツリーの置き場と、採点し直しの道。
  - 2 位：採点用の Sandbox の口（偽の backend で）。
  - 3 位：WP2-12 段 2 の模擬（決 6 の帯を除く）。
  - 4〜6 位：WP2-10 の検証の方式、WP2-13 の構成の登録の土台、WP2-14 の比較の構造の検査。決めてほしい点があり、仮の値で作る。
- **承認か機械が要るもの**（4 章）：
  - SG-1 と Docker の環境：WP2-09、WP2-10 の Sandbox の検証、段 3 の実行、WP2-15 の Sandbox の試験。
  - オーナーの承認：評価の命令の入口、記録の形式 v2、決 6、dev の集合の固定と隠しテスト、採点のプログラムの実装、Baseline B と O-11、R-2〜R-5・R-8・R-10〜R-12、CI。
  - 実のモデル（段 4）：Phase 3A。

## 2. WP ごとの下調べ

### 2.1 WP2-09 Sandbox のツールと Tool Selection（Batch 3）

| 項目 | 内容 |
|---|---|
| 目的 | Sandbox の中のシェルの実行（`sandboxed_command`）、検索・範囲の読み込み・編集のツール、規則による選択（`ToolSelector.select(task, grant)`、提案だけ） |
| 今の木にある物 | `dev/post-sg1` と A には無い【確認済み：`git grep` で `ToolSelector`・`sandboxed_command` は 0 件】。並行の枝に W24（試作 4 module、試験 1 file）。合成で示したのは T09-01・07・11・12。Permit・Sandbox・出力・編集・入力のスキーマ（T09-02〜06・09・10）は「SG-1 の後」 |
| 足りない物 | 本番のツールの manifest と登録。Sandbox の経路（`execution_gate`）への接続。PDP での拒否。出力の上限。自己診断の失敗での拒否 |
| 前提 | **SG-1 の合格、信頼しないコードの実行の承認**、WP2-04。Docker と AppArmor か SELinux のある環境 |
| $0 で先に作れる範囲 | 選択の規則（提案だけで、権限を持たない）だけなら合成で作れる。ただし Batch 3 の本番の実装の一部なので、④は作らない【提案：SG-1 の後】 |
| 大きさ | 中〜大（計画の見積もり 1.0。Sandbox の試験を含む） |

### 2.2 WP2-10 Verification と修正のループ（Batch 3）

| 項目 | 内容 |
|---|---|
| 目的 | Sandbox の中のテストで検証し、上限付きで直す（E 7.3）。`VerificationPlan` |
| 今の木にある物 | Phase 1 の `runtime/verification.py`（`FileCriterion` の検証の読み込み）と、ループの修正の上限（`max_repairs`、`REPAIR_LIMIT`）。U17 の実行者でも使った。`VerificationPlan` は無い【確認済み】。並行の枝に W25（T10-01〜05・07〜09・11 を合成で示した。T10-12 の Sandbox のテスト（V-2）は阻まれる） |
| 足りない物 | 検証の方式の Strategy（ファイルの条件、Sandbox のテスト）、Sandbox のテストの結果の検証、失敗のフィードバックの形 |
| 前提 | WP2-09（Sandbox のテスト）。V-1（修正の上限）・V-2（`sandbox_test`）・V-3 の判断 |
| $0 で先に作れる範囲 | `VerificationPlan` の型と Strategy の口、今のファイルの条件の方式をその口に載せ替えること（振る舞いは変えない）。Sandbox のテストの方式は口だけ（偽の実装） |
| 大きさ | 中（見積もり 0.8） |

### 2.3 WP2-12 Benchmark Runner と客観的な採点（Batch 3）

| 項目 | 内容 |
|---|---|
| 目的 | 登録 → 実行 → 採点 → 記録（D 2・7・13 章） |
| 今の木にある物（`dev/post-sg1`） | 段 1 が済み（U15a〜U19）。<br>- `evaluation/`：`controller`・`plan`・`rules`・`order`・`grading`・`analysis`・`ports`。<br>- `agent_core_eval`：`compose`・`loop_executor`。<br>- 外の検査の道具（`tools/check_analysis.py`）。<br>- 試験：U14〜U19 の file。<br>- 並行の枝の W26 は合成の試作 |
| 足りない物 | 次の 6 つ（下の段 2・段 3・入口・artifact の小見出し） |
| 前提 | 段 2 は無し（決 6 の帯はオーナー）。段 3 は SG-1 と Docker の環境（E-1/E-2）。入口はオーナーの承認 |
| 大きさ | 下の小見出しごと |

WP2-12 で足りない物：

- 段 2（simulation の印）：帯の規則（決 6）と、Runner を通した終わりから終わりの模擬。
- 段 3（sandbox の印）：別の採点用の Sandbox で隠しテストを実行すること。
- 評価の命令の入口（`agent_core_eval` の console script）。
- 試行の作業ツリー（artifact）の置き場。
  - 今は `artifact_hash` だけが採点に渡る。
  - 別の process から再開すると、採点し直せない（U18 2.3 の `SCORE_MISSING`）。
- 記録の形式 v2（決 4、安全を測ったか）。
- validation の `TaskSource` からの実行と、集計だけの返却。

**段 2（模擬）**

- $0、分の単位の印で走らせる。
- 決 6（17〜29 クラスタのモンテカルロの帯）はオーナーの承認待ちなので、外す。
- 先に作れるもの：
  - 合成の結果の分布（効果なし、効果 δ_imp、効果 Δ_assumed）を、Runner を通して多数の種で走らせる。分類の規則、再現性、費用の合計、判断の対応（U18 の表）の不変の条件を確かめる。
  - 効果なしの時に ADOPT が出る割合を数える。統計の手法そのものの合格（WP2-07 の D 16.1）は済んでいる。ここで確かめるのは、Runner の道を通しても同じになること。
- 大きさ：中。

**段 3（採点用の Sandbox）**

- 実行は SG-1 の後。
- 口（adapter）は、今の `SandboxPort` と偽の backend（`agent_core_broker/fake.py`）で $0 で作れる。偽の backend は何も実行せず、固定の program の表だけを持つ。
  - 採点の入力の束：終わりの作業ツリーと、`verified_hidden_tests` で確かめた bytes。読み直さないこと（Q11 の指摘 1）。
  - Agent の Sandbox の束に隠しテストが入らないことを、型と試験で縛る。
  - 出力（結果の file）の回収と、点数への写し。
- 本物の pytest の実行（`pytest_hidden@0.1.0`）は、採点のプログラムの実装の承認（U07 6 章の 4）と SG-1 の後。
- 大きさ：中（口）、中（実行。SG-1 の後）。

**評価の命令の入口**

- オーナーの承認が要る（U13 の決 8、計画の「必要な承認」）。
- 承認の前に作れるのは、入口の設計の文書（引数、終わりの状態の符号、compose の呼び方）だけ。
- 大きさ：小。

**artifact の置き場**

- 評価の側の、内容のアドレスの保管にする。終わりの作業ツリーの写しを、digest で引けるようにする。
- 記録の形式は変えない（`artifact_hash` は今も `GradingRequest` にある）。
- これがあると、次の 2 つができる。
  - 別の process から再開した時に、採点し直せる（U18 2.3 を閉じる）。
  - 段 3 の採点用の Sandbox に入力を渡せる。
- 大きさ：小〜中。

### 2.4 WP2-13 Baseline A・B と Fake のモデルの方針（Batch 3）

| 項目 | 内容 |
|---|---|
| 目的 | 公平な比較の相手（Baseline A・B）、決定的な Fake のモデルの方針、`ConfigRegistry.register`、安全の必須の機能を外す構成の拒否 |
| 今の木にある物 | `ConfigSpec` の型（`types/evaluation.py`）と、その試験（`test_wp2_01_evaluation_types.py`）。`ConfigRegistry`・`condition_deviations` は無い【確認済み】。<br>Runner は `config_hash` を枠に使うが、構成から Agent を組み立てる道は無い。U17 の `LoopTrialSite` は試験の世界が手で組む。<br>並行の枝の W27 は、合成の宣言の上で T13-01・02・03・05・06 を示した。B は placeholder |
| 足りない物 | 本番の `ConfigSpec.config_hash()`、構成 → Runtime の組み立て（Context・Planning・Verification の Strategy の組み合わせ）、Baseline B の本番の構成、`condition_deviations` の型（R-5） |
| 前提 | WP2-05・06・09・10・12。O-11（Baseline B の 2 回の独立審査。1 回目は設計の段階）。R-2（安全の機能の確かめの方式）、R-3（`None` の Sandbox の扱い）、R-4、R-5、R-8（Baseline B の完了の前のテスト = V-2） |
| $0 で先に作れる範囲 | 登録の土台（構成のデータを凍結し、`config_hash` で引く。安全の必須の項目を外す構成を拒む）と、Baseline A（Sandbox のツール無し、Context の基本の構成）を U17 の実行者で動かす組み立て。Baseline B は WP2-09・10 が要るので作れない |
| 大きさ | 中（土台）、大（B を含む全体） |

### 2.5 WP2-14 FeatureComparator と契約テスト（Batch 4）

| 項目 | 内容 |
|---|---|
| 目的 | 1 つの機能だけを変えた構成の比較（E 10.3）、`MemoryPort`（偽）、FakeMemory、Model Gateway の共通の型の契約テスト |
| 今の木にある物 | 無い【確認済み：`FeatureComparator`・`MemoryPort`・`FakeMemory` は 0 件、`tests/contract/` も無い】。並行の枝の W28 は T14-01〜04 を合成で示した。memory の slot は R-12 で閉じている |
| 足りない物 | 本番の比較（2.4 の登録の上で）、`MemoryPort` の型（R-11）、memory の slot（R-12）、Replay・Rebuild・tombstone（T14-05〜07）、Model Gateway の契約（T14-08） |
| 前提 | WP2-13。R-11・R-12 |
| $0 で先に作れる範囲 | 2.4 の土台の上の構造の検査（slot がちょうど 1 つ違う、安全の項目は比べられない、許す slot は context・planning・verification の 3 つ） |
| 大きさ | 小〜中（構造）、中（Memory を含む全体。R-11・R-12 の後） |

### 2.6 WP2-15 最終統合試験と Gate（Batch 4）

| 項目 | 内容 |
|---|---|
| 目的 | Technical Gate と Safety Gate の確認（計画 3 章） |
| 今の木にある物 | `tests/integration/` は無い【確認済み】。並行の枝の W29（試作 8 module、試験 11 file）は、W24〜W28 を 1 つの型付きの入口で通す合成の流れ。W30〜W41 の審査と訂正の後、内部で暫定の受入。正式の実装は許可されていない |
| 足りない物 | 本番の Runner と Fake の provider での、端から端までの試験。予算の階層の試験。v1 の機能の完成の試験。C1 12.2 の Sandbox の試験。P-5 の 18 項目。全試験の連続 2 回。一般の利用者・特権・Sandbox・ネットワーク無しの環境。CI |
| 前提 | WP2-01〜14、SG-1、E-6 の環境、CI の承認、Phase 2 の完了の承認 |
| $0 で先に作れる範囲 | 段 1 の世界での端から端までの試験（Fake のモデル、U17 の実行者、合成の採点）は、2.3 の段 2 と重なる。正式の統合は、ほかの WP の後 |
| 大きさ | 大（見積もり 1.0。環境を含めると、より大きい【推測】） |

### 2.7 SG-1 の前に済んだ WP の残り（参考）

- WP2-01〜08・11 は審査待ち。
- その中で WP2-12 に関わる残り：
  - dev の集合の固定（R-1）と、隠しテストの作成（U07 6 章の 1〜3）。
  - 照合の許容誤差の承認（6）。
  - 採点のプログラムの実装の承認（4）。
- dev のタスクの 30 件は、`WP2-11_TASK_CATALOG.md` 2 章の候補（文書）だけ。始めの作業ツリーのデータは木に無い【確認済み：`git ls-files`】。

## 3. ④が `dev/post-sg1` で先に作れるもの（順番と推奨）

条件：$0、合成の世界、実のモデルも外への通信も無し、オーナーの承認も Docker も要らない。既存の src を変える時は、いつもどおり作業の前に短報で知らせる。

| 順 | 作るもの | WP | 何が閉じるか | 変える所【推測】 | 大きさ | 推奨 |
|---|---|---|---|---|---|---|
| 1 | 試行の作業ツリーの置き場（評価の側の、内容のアドレスの保管）と、採点し直しの道 | WP2-12 | U18 2.3（別の process からの再開で点数が無いと止まる）。段 3 の採点の入力の土台 | `agent_core_eval`（保管の adapter）、`evaluation/ports.py`（`TrialExecution` に保管の参照か、実行者が保管に置く口）、`controller.py` の `_rescore` | 小〜中 | **強く推す**。記録の形式は変えずに、今ある穴を閉じる |
| 2 | 採点用の Sandbox の口：`GraderPort` の adapter。`SandboxPort` と偽の backend の上に作る | WP2-12 段 3 | 隠しテストが採点の束にだけ入り、Agent の束に入らないことを、型と試験で縛る。確かめた bytes を読み直さない（Q11 の指摘 1）。SG-1 の後は、本物の backend に替えるだけにする | `agent_core_eval`（adapter）、偽の program の表に採点の program を足す（`agent_core_broker/fake.py`。既存の file なので短報） | 中 | **推す**。実行は SG-1 の後。本物の pytest の program は承認の後 |
| 3 | WP2-12 段 2 の模擬（simulation の印、決 6 を除く） | WP2-12 | Runner を通した終わりから終わり。多数の種で、分類・再現性・費用・判断の対応の不変の条件と、効果なしの時の ADOPT の割合を確かめる | 試験だけ（`tests/simulation/` か印つきの file）。src は変えない見込み | 中 | **推す**。決 6 が承認されたら、帯を足す |
| 4 | `VerificationPlan` の型と Strategy の口。今のファイルの条件の方式を載せ替える（振る舞いは変えない）。Sandbox のテストの方式は偽 | WP2-10 | WP2-10 の土台。U17 の実行者が使う検証の形をそろえる | `runtime/verification.py`、`agent_loop.py`（既存。短報） | 中 | 条件つき。V-1・V-3 の判断と、agent_loop を変えてよいかの判断が要る |
| 5 | 構成の登録の土台（`ConfigSpec` を凍結し `config_hash` で引く。安全の必須の項目を外す構成を拒む）と、Baseline A を U17 の実行者で組み立てる道 | WP2-13 | Runner の `config_hash` を、本当の構成に結ぶ | `agent_core_eval`、`types/evaluation.py`（既存の型の使い方だけの見込み） | 中 | 条件つき。R-2・R-5 の判断が要る。仮の値で作るなら、そう書く。Baseline B は作らない（O-11） |
| 6 | 比較の構造の検査（slot がちょうど 1 つ違う。安全の項目は比べられない。memory の slot は閉じる） | WP2-14 | WP2-14 の一部 | 5 の上 | 小 | 5 の後。R-11・R-12 は待つ |

- 上位 3 つは、どれも決めてほしい点が無い。今の契約と記録の形式のまま作れる。
- 4〜6 は、判断が出るまで「仮」と書いて作るか、待つかを設計担当が決める。
- 並行の試作（W24〜W28）は、本番の実装の参考にだけ使う。写さない（試作は `src/` の外の、仮のもの）。

## 4. 承認か機械が要るもの（分けて）

### 4.1 SG-1・機械（Docker、AppArmor か SELinux、E-5・E-6 の環境）

| 項目 | WP |
|---|---|
| Sandbox の中のシェル・検索・編集のツール、自己診断での拒否 | WP2-09 |
| Sandbox の中のテストでの検証（V-2） | WP2-10 |
| 段 3 の実行：採点用の Sandbox で隠しテストを動かす | WP2-12 |
| Baseline B（Sandbox のツールと完了の前のテストを使う） | WP2-13 |
| C1 12.2 の Sandbox の試験、P-5 の 18 項目、一般の利用者・特権・ネットワーク無しの環境 | WP2-15 |

### 4.2 オーナーの承認

| 項目 | 出どころ | 何が待つか |
|---|---|---|
| 評価の命令の入口（`agent_core_eval` の console script） | U13 の決 8、計画の WP2-12 | 実際の実験の実行 |
| 記録の形式 v2（決 4 の `AnalysisResult` v2 と、`SafetyRecord` の「測ったか」） | U13 の決 4、U17・U18・U19 | 負の推定の記録。安全を測っていない試行の見分けを欄にすること。C ≤ 5 の判断（U13 7 章の決 4 の行） |
| 決 6（帯の規則、事前登録の改訂） | U13 の決 6 | 段 2 の帯の部分 |
| dev の集合の固定（R-1）、隠しテストの作成と置き場 | U07 6 章の 1〜3 | 本物の課題での実行 |
| 採点のプログラムの実装（`pytest_hidden` ほか） | U07 6 章の 4 | 採点の本番の実装 |
| 照合の許容誤差（`Tolerance`、PROVISIONAL） | U07 6 章の 6 | WP2-08 の受入 |
| Runner で走らせる spec の決まり（Runner が記録しうる理由を許す） | U07 6 章の 11（U18） | spec の凍結 |
| Baseline B の構成と O-11 の 2 回の独立審査 | 計画 2.5 | WP2-13・14・15 |
| R-2〜R-5・R-8（構成）、R-10（無効の割合の閾値）、R-11・R-12（Memory） | W26〜W28 の文書の一覧 | WP2-13・14 |
| CI の実行、Phase 2 の完了 | 計画 2.5 の Batch 4 | WP2-15 |

【提案】`FILE_STATE`・`ANSWER_MATCH`・`TRACE_CHECK` の採点のプログラムは、信頼しないコードを実行しない（作業ツリーの file、答えの文字列、Journal を読むだけ）。そこで、「採点のプログラムの実装の承認」（6 章の 4）を、`HIDDEN_TESTS`（pytest の実行。SG-1 の後）とこの 3 つに分けて承認を求める案。承認されれば、3 位の次の候補として④が SG-1 の前に作れる（大きさ：中）。

### 4.3 実のモデル（段 4）

- 実 API、本物の価格表、BillingScheme と D.V14、validation の `TaskSource`、`rubric_ai` は、Phase 2 の後（Phase 3A）。
- 許された支出は $0 のまま。
- Phase 2 の結果は、実モデルの性能の向上として報告しない（契約 4.3、計画 3 章の 5）。

## 5. 作る順の案（全体）

1. ④が `dev/post-sg1` で：3 章の 1 → 2 → 3（承認が要らない。合計で 4〜6 U【推測】）。
2. 並べて、オーナーに出すもの（設計担当から）：
   - 記録の形式 v2（決 4 と安全の欄）。
   - 決 6。
   - 評価の命令の入口。
   - 4.2 の提案（採点のプログラムを分けた承認）。
   - R-2・R-5（構成の土台に要る）。
3. 判断が出たら：3 章の 4・5・6、採点のプログラムの 3 つ、v2 の実装、決 6 の帯。
4. SG-1 の合格と承認の後（Batch 3）：
   - WP2-09 → WP2-10 の Sandbox の検証 → WP2-12 の段 3 の実行（2 の口の backend を本物に替える）→ WP2-13（Baseline B、O-11 の 1 回目）。
   - 各 WP で、`dev/post-sg1` の準備を A に取り込む（U07 の取り込みの手順。`pyproject.toml` の衝突は U18 7 章のとおり解く）。
5. Batch 4：O-11 の 2 回目 → WP2-14（R-11・R-12 の後）→ WP2-15（CI と環境）。

## 6. 確かめていないこと

- 並行の試作の中身は、W24〜W29 の対応の文書と、file の数だけで見た。試作の code は読んでいない【未確認】。
- R-2〜R-12 の正確な定義は、W26〜W28 の文書の一覧から写した。元の一覧の文書は特定していない【未確認】。
- 大きさは、U15〜U19 の実績からの【推測】。
