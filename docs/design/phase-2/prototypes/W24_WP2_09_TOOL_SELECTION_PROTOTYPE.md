# W24：WP2-09 の Tool Selection の試作（仮の先行の開発）

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-03　根拠：オーナーの指示「W24：Parallel Forward Development」
>
> **これは WP2-09 の実装ではなく、受け入れられた機能でもない。** 承認された Gate が WP2-09 の実装を禁じているので、W24 の指示の代替（interface design、test specifications、mock demonstration）に限った。実行の経路には接続していない。E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。

## 1. 起点と隔離

| 項目 | 値 |
|---|---|
| 起点（凍結） | `impl/phase-2-evaluation` @ `2a03cff31b09f7d79c0dc9533f59ef5ecbb497a6` |
| 先行の設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4`（`WP2-09_TOOLS_SPEC.md`、`FORWARD_IMPLEMENTATION_PREPARATION.md` はこの参照にだけある。起点には無い） |
| ブランチ | `dev/parallel-wp2-09-prototype`（ローカル、新規。push・merge はしていない） |
| 置き場所 | `tests/prototypes/wp2_09/`（`src/` の外。`agent_core` から import されない。`pyproject.toml`・import-linter の契約・依存・CI は変えていない） |

## 2. Gate の確認（変えない）

| Gate | 出典 | 影響 |
|---|---|---|
| Batch 3 以後の実装（WP2-09 を含む）の禁止 | `docs/STATUS.md` の禁止事項 | 製品の WP2-09（`src/agent_core/tool/selector.py`、`registry.py` の Phase の検査、`execution_gate.py`）は実装しない |
| SG-1 の合格 | 計画の WP2-09 と 2.5 節、`WP2-09_TOOLS_SPEC.md` の冒頭 | 未受入。WP2-09 の開始の前提を満たさない |
| 信頼しないコードの実行の開始の承認 | 同上、STATUS の禁止事項 | 無い。Sandbox の命令は実装も実行もしない |
| C-1〜C-4 のオーナーの判断 | `WP2-09_TOOLS_SPEC.md` 3 章・7 章 | 未決。Sandbox の実行のツールは `PENDING_OWNER_DECISION` として拒否するだけ |

進められること：選択の側の**提案だけ**の論理（E 7.2：選択の結果は提案で、実行の権限を持たない）を、模擬のデータで示すことと、その interface と試験の仕様。実行、Permit、予約、Sandbox、登録簿の変更は進められない。

## 3. 構成

```
TaskInput（step ごとの capability、許す permission と effect）
ToolDescription（本物の ToolManifest ＋ artifact_hash ＋ capability の宣言）  ← catalog.py（模擬）
GrantView（RunGrant.tools の pin だけ）                                         ← MockGrant（模擬）
Availability（模擬の自己診断の報告。無い報告は利用不可＝fail-closed）
        │
        ▼
select_tools()（純粋な関数、決定的）  ← selector.py
  1. 各ツールの screening（すべての理由を集める）：manifest_hash の再計算、grant の pin、
     kind（MCP・MODEL_CALL は範囲外、SANDBOXED_COMMAND／sandbox_profile は判断待ち）、
     ネットワークの宛先、可用性、permission、effect
  2. step ごとに、capability を宣言するツールの中の適格なものを順位付けて 1 つ選ぶ
  3. 適格なものが無い step は unmet（不適格なツールで代えない）
        │
        ▼
SelectionResult（proposal_only=true、step ごとの選択と拒否の理由、screening、unmet、decision_digest）
```

- `ToolCandidate` の欄は `step_id`、`capability`、`pin`、`reason_code`、`reason` だけ。Permit、予約、Receipt、token を持たない（試験で確かめる）。凍結。
- 本物の `ToolManifest`・`ToolPin`・`ToolPermission`・`ToolEffectClass` を読むだけで使う（新しい manifest の型を作らない。仕様 2 章）。

## 4. 試作の前提（承認なし。決めたことにしない）

| # | 前提 | 未決の判断との関係 |
|---|---|---|
| PA-1 | 適格なものの中の順位：permission の少なさ → effect の低さ → tool id → 新しい版 → manifest_hash | 選択の規則の初期の集合（オーナーの判断）。**例示**。決定性のためだけ |
| PA-2 | capability は manifest の外（`ToolDescription.capabilities`）に宣言する | C-2・仕様 4.1（宣言の場所は案 A／B で違う） |
| PA-3 | task が許す permission と effect で絞る | 本番では PDP が決める。選択の側の絞り込みは多重の防御で、権限を与えない |
| PA-4 | 可用性は模擬の報告。報告が無ければ利用不可 | Sandbox の自己診断の形（WP2-09） |
| PA-5 | `MockGrant` は `RunGrant.tools` だけを持つ | 期限・epoch・取り消しは消費のトランザクションの検査で、選択の範囲外 |

## 5. 仕様の受入の試験との対応（模擬の部分だけ）

| ID | 試作で扱う部分 | 残る部分（WP2-09 で、Gate の後） |
|---|---|---|
| T09-01 | grant の外の pin を選ばない | `propose` と PDP での拒否 |
| T09-07 | `ToolCandidate` に権限の欄が無い、凍結 | 静的な検査（型）での確認 |
| T09-08 | 自己診断の失敗でツールを拒否 | 本物の Sandbox の自己診断 |
| T09-11 | 同じ入力で同じ候補と digest（入力の順に依らない） | — |
| T09-12 | ネットワークの宛先を持つツールを選ばない | 登録での拒否 |
| T09-02〜06、09、10 | 扱わない（Permit、Sandbox、出力、編集、入力のスキーマ） | すべて |

## 6. 試験と実演

- 試験：`tests/prototypes/wp2_09/test_w24_wp2_09_prototype.py`（20 の関数、26 件）。入力の検証、capability の照合、順位と OUTRANKED、決定性（入力の順を変えた 5 回）、grant の外、pin の不一致（manifest・artifact・再計算できない manifest）、permission・effect、利用不可（3 通り）と別の版への切り替え、ネットワーク、範囲外の kind、判断待ち、宣言の無い capability、候補が権限を持たないこと、構造化した結果と digest、隔離（import の許可リスト、`src/` から参照されない）、実演。
- 実演：`PYTHONPATH=src:tests python -B -m prototypes.wp2_09.demo`。2 つの場面（`read_only_investigation`：`run_tests` は C-1〜C-4 の判断待ちで unmet、`guarded_edit`：すべて選択）を JSON で出力する。

## 7. 未決の判断と阻むもの

- 阻むもの：SG-1 の合格、信頼しないコードの実行の承認、Batch 3 の許可（STATUS の禁止事項）。
- 未決：C-1〜C-4、Sandbox の実行の権限の名前、ツールごとの時間と出力の承認された上限、選択の規則の初期の集合（PA-1）、capability の宣言の場所（PA-2）、ActionDescriptor の版、選択の記録を Journal の provenance にどう入れるか（仕様 4.7）。

## 8. 記録しないこと

- `docs/STATUS.md` は変えていない（進捗の正本は `impl/phase-2-evaluation` の側にあり、この隔離のブランチから書き換えると正本と食い違うため）。この試作は Phase 2 の進捗に数えない。
