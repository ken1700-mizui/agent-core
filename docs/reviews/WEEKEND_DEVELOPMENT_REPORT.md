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
| W2 | E-6 の adapter の interface と、明示の blocker | 完了 | 次の更新で記入 |
| W3 | tracefs の文字の解析（TraceCollector へ） | 未着手 | — |
| W4 | 能力の発見の解析器（事前の確認の事実へ） | 未着手 | — |
| W5 | 証拠の書き出しの manifest | 未着手 | — |
| W6 | 実行しない環境の準備の script と設定の雛形 | 未着手 | — |
| W7 | 最終の確認と、ブランチの通常の push 1 回 | 未着手 | — |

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
