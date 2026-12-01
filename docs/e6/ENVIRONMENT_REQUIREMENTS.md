# E-6 の環境の要件（提案。用意はしない）

> 文書の状態：**DRAFT**（提案。オーナーの承認なし）　作成：2026-12-01　根拠：D65 16 章
>
> **これは要件の整理だけです。** VM の用意、設定、操作はしていません。費用は見積もっていません（推測しない）。各能力は「要件」であり、どれも確認されていません（環境の適格の確認は別の承認）。

## 1. 要件と、その確認の方法

| # | 要件 | 確認の方法（環境の適格の確認のとき） | 対応する事前の確認 | 状態 |
|---|---|---|---|---|
| 1 | Ubuntu 24.04 | `/etc/os-release` の `VERSION_ID` | PF-01（カーネルの版） | 未確認 |
| 2 | systemd が PID 1 | `/proc/1/comm` が `systemd` | PF-03 | 未確認 |
| 3 | cgroup v2 だけ（v1 の mount なし）、`cgroup.kill` あり | `/proc/self/mountinfo`、`/sys/fs/cgroup/cgroup.controllers` | PF-02 | 未確認 |
| 4 | AppArmor が enforcing、決めた profile が読み込まれている | `/sys/module/apparmor/parameters/enabled`、`/sys/kernel/security/apparmor/profiles` | PF-04 | 未確認 |
| 5 | Docker の固定の設定（版、`userns-remap`、`cgroupfs` の driver） | `docker info` の JSON | PF-05 | 未確認 |
| 6 | userns-remap と A1 の委任（DS が所有する親 cgroup の下に container） | container の cgroup の位置と所有者 | PF-06 | 未確認 |
| 7 | P1・P2・DS の別々の OS 利用者、DS の実効 capability なし | `id`、`/proc/<pid>/status` の `CapEff` | PF-07 | 未確認 |
| 8 | CPU・メモリー・PID・disk・network の上限 | VM の設定、cgroup の上限、egress の試み | PF-08・PF-09 | 未確認 |
| 9 | VM と別の管理の経路 | 管理の経路の文書 | なし（運用） | 未確認 |
| 10 | 外部の緊急の停止（VM の外から、期限つき） | 腕・解除・状態の照会の試験（承認の後） | なし（`RunAdapter.arm_emergency_stop`） | 未確認 |
| 11 | VM の寿命と破棄 | 破棄の手順の digest | PF-11 | 未確認 |
| 12 | trace の能力（tracefs、`record-tgid`、cgroup・sched・signal の tracepoint、CPU ごとの統計） | `/sys/kernel/tracing/available_events` など | PF-01 | 未確認 |
| 13 | 証拠の保管と書き出し（manifest、保管の承認、秘密の鍵を書き出さない） | 書き出しの manifest の digest と保管の承認 | PF-10 | 未確認 |

## 2. 環境の情報が要る adapter

| adapter | 要る情報 | interface |
|---|---|---|
| 故障の注入 | cgroup の木の位置、root の権限、操作の一覧 | `e6_cases.FaultAdapter` |
| 実行と保護 | 外部の停止の手段、上限の強制、後始末の検証 | `e6_evidence.RunAdapter` |
| systemd | 単位の名前、`InvocationID`、`Result` | 開発ブランチの `e6_adapters.UnitInspector` |
| tracefs | tracefs の位置、instance の名前、CPU の集合 | 開発ブランチの `e6_adapters.TraceSource` |
| 受付の試み | P2・DS の socket、主記録の位置 | 開発ブランチの `e6_adapters.AdmissionProber` |
| P1 の journal | P1 の利用者、journal の位置 | 開発ブランチの `e6_adapters.P1JournalReader` |
| 証拠の書き出し | 保管先、承認の参照 | 開発ブランチの `e6_export` |

## 3. 未確認の項目（推測しない）

- 費用、VM の提供者、CPU の型、カーネルの正確な版。
- 選んだカーネルでの tracepoint の欄の名前（`cgroup_attach_task` の `dst_id` など）。開発ブランチの解析器は、その名前を設定として受け取り、既定値は未確認として扱う。
- 外部の緊急の停止の実装の手段。
