# E-6 の隔離された環境の準備の計画（提案。用意はしない）

> 文書の状態：**DRAFT**（提案。オーナーの承認なし）　作成：2026-12-01　根拠：W17（並行の開発の sprint）、`docs/e6/ENVIRONMENT_REQUIREMENTS.md`
>
> **これは計画と雛形だけです。** VM の作成・購入・設定・配置はしていません。setup script（`tools/e6/prepare_vm.sh`）は実行していません。費用は見積もっていません（価格は推測しない）。どの能力も確認されていません。
>
> 雛形：`deploy/e6/environment.example.json`（環境の設定、既存）、`deploy/e6/preparation.example.json`（この計画の追加：通信、寿命、管理、緊急の停止、破棄と課金の終了、証拠の保管、信頼の部品、費用の入力）。検証：`tests/support/e6_preparation.py`、`tests/support/e6_environment.py`。

## 1. 四つの段階（混ぜない）

| 段階 | 内容 | 終わりの証拠 | 承認 | 今 |
|---|---|---|---|---|
| 1 準備（preparation） | 二つの雛形を埋める。手順書（構築、緊急の停止の試験、破棄、課金の終了の確認）を書き、その SHA-256 を記録 | 埋めた文書（`require_real` が通る）、手順書の digest | オーナー（準備の承認の参照） | 雛形と検証だけ（このブランチ） |
| 2 配置（deployment） | 運用者が VM を作り、手順どおりに設定する | 構築の記録、管理の経路の記録 | オーナー（配置の承認） | **許可なし** |
| 3 適格の確認（qualification） | VM の中で PF-01〜PF-15 を実行し、環境の設定の digest を記録 | 事前の確認の結果、`config_digest` | オーナー（適格の承認） | **許可なし** |
| 4 正式な E-6（formal_e6） | 承認された RunSpec を、信頼された起動の部品と収集の主体で実行し、書き出し、独立に再現 | 書き出しと保持された digest、再現の判定 | オーナー（実行ごとの承認） | **到達できない**（`E6_NO_TRUSTED_LAUNCHER`） |

各段階は前の段階の完了とその承認の参照が無ければ始めない（`stage_blockers`）。

## 2. 要件（`ENVIRONMENT_REQUIREMENTS.md` の 13 行と、この計画の追加）

| 項目 | 要件 | 雛形の欄 | 確認の方法（段階 3） |
|---|---|---|---|
| OS | Ubuntu 24.04 | `environment.os` | PF-01 |
| init | systemd が PID 1 | — | PF-03 |
| cgroup | v2 だけ、`cgroup.kill`、DS への A1 の委任 | `environment.cgroup` | PF-02、PF-06 |
| MAC | AppArmor が enforcing、決めた profile | `environment.apparmor` | PF-04 |
| Docker | 固定の版、`userns-remap`、`cgroupfs` | `environment.docker` | PF-05 |
| 利用者 | P1・P2・DS を別々の OS 利用者、DS の実効 capability なし | `environment.users` | PF-07 |
| 上限 | CPU・メモリー・PID・disk、VM の寿命と遊休の停止 | `environment.limits`、`preparation.lifetime` | PF-08・PF-09・PF-11 |
| 通信 | egress は拒否（許可の一覧は空）、受信は管理の経路だけ | `environment.limits.egress`、`preparation.network` | egress の試み（段階 3） |
| 管理 | workload と独立した管理の経路、管理の操作の記録 | `preparation.administration` | 管理の記録の確認 |
| 外部の緊急の停止 | VM の外から、期限つき、腕・解除・状態の照会 | `environment.emergency_stop`、`preparation.emergency_stop` | 停止の試験の手順（digest） |
| 破棄と課金 | 実行の後の破棄、破棄の検証、課金の終了の確認 | `environment.vm_lifetime`、`preparation.destruction` | 破棄の手順（digest） |
| 証拠 | VM の外の承認された保管、保管の期間、鍵を書き出さない | `environment.evidence`、`preparation.evidence` | PF-10、書き出しの manifest |
| 信頼の部品 | VM の外の起動の部品、オーナーの anchor の配送、収集の鍵の配送、書き出しの digest の保持 | `preparation.trust` | 下の 5 章 |

## 3. 運用者の点検表（段階 1 と 2。段階 2 以後は承認の後だけ）

1. **準備の承認を得る**：オーナーから準備の承認の参照を得る。無ければ止める。
2. **雛形を埋める**：`deploy/e6/environment.example.json` と `deploy/e6/preparation.example.json` の写しを作り、山かっこと 0 の値をすべて埋める。`require_real` と `e6_environment.require_real` が通ることを確かめる。
3. **手順書を書く**：構築、緊急の停止の試験、破棄、課金の終了の確認。それぞれの SHA-256 を雛形に記録。
4. **費用の入力をそろえる**：4 章の一覧。価格は提供者の公式の情報からオーナーが確かめる（この文書は価格を書かない）。
5. **配置の承認を得る**：無ければ止める。
6. **（承認の後）VM を作る**：通信は既定で拒否、受信は管理の経路だけ。管理の経路は workload と別。
7. **（承認の後）設定を適用する**：`tools/e6/prepare_vm.sh` は既定で計画の表示だけ。適用には root、Ubuntu 24.04、`AGENTCORE_E6_PREPARE_APPROVAL`、placeholder の無い設定、`--apply` が要る。各命令は実の VM で未検証。
8. **（承認の後）緊急の停止を試す**：VM の外から、試験の手順どおり。腕・解除・状態の照会。
9. **適格の承認を得て、PF-01〜PF-15 を実行**し、結果と `config_digest` を記録。
10. **終わり**：実行の後、破棄の手順で VM を破棄し、破棄を検証し、課金の終了を確かめ、記録する。

各段は、失敗や不明の結果で止める（推測で先へ進まない）。

## 4. 費用の見積もりに要る情報（価格は書かない）

`cost_inputs`：提供者、地域、インスタンスの型、vCPU、メモリー、disk、予定の稼働時間、実行の回数、証拠の保管の量、egress の量（`missing_cost_inputs` が埋まっていない欄を列挙）。加えてオーナーが確かめること：保管の期間と単価の体系、破棄の後の課金の終了の確認の方法、外部の緊急の停止の仕組みの費用、管理の経路の費用。

## 5. 信頼された起動の部品と収集の主体の配置の前提（W14・W15 の試作から）

- オーナーの anchor は VM の外で、オーナーの管理の下にあり、起動の部品にだけ配送される（実行の主体はそれを書けない）。
- 起動の部品は、承認（launch id、期限、取り消し、V と E、RunSpec の digest、収集の主体、入力の閉じた一覧）を使う前に検証し、入力を一度だけ上限つきで読み、検証した bytes を渡す。
- 収集の鍵は実行ごとに新しく作り、収集の主体と検証者にだけ配送する（実行の主体へは渡さない）。メッセージの大きさの上限、呼び出しの一意、封印、途中の中断は封印の無い不完全として扱う。
- 書き出しの digest は起動の部品の側（権威）で一度だけ保持する。
- 試作は同じ host の子プロセスと pipe で、**OS の隔離や鍵の保護を主張しない**。実の配置では、別の host・別の利用者・承認された鍵の保管が要る（オーナーの判断）。

## 6. 未確認の項目（推測しない）

- 提供者、地域、価格、CPU の型、カーネルの正確な版、tracepoint の欄の名前。
- 外部の緊急の停止の実装の手段と、その試験の方法。
- 証拠の保管先と保管の期間。
- 信頼された起動の部品の host と、anchor・収集の鍵の配送の手段。
