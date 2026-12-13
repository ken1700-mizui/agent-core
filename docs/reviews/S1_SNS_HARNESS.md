# S1：SNS の自動運用（Service Harness）の骨組み（Fake だけ）

状態：**DRAFT**。枝 `dev/pre-3a`、`0ab945e` から。元は S1 の指示。AGENTS 2 章は「オーナーが頼むまで Service Harness を設計・実装しない」と定めるが、S1 はオーナーの指示で始めた（指示の文：「オーナーの指示で始めた（AGENTS 2 章の「オーナーの指示」に当たる）」）。

**受け取っていない元の文書**：設計担当の `SNS_HARNESS_DESIGN v1` そのものは受け取っていない。読んだのは S1 の指示にある要点だけ。設計書との突き合わせはしていない。要点に無いことを決めた所は 4 章に「自分で決めた」と書く。

## 1. 要約

- 新しい package `src/agent_core_harness/` を作った。既存の src・型は 1 行も変えていない（Phase 2 までの src も pre-3a の src も）。守る部品・`c6_foundation`・`e6_c6.py` も変えていない。止めて相談する場面は出なかった。
- 部品：アカウント帳、集め係・計画係・書き係（Fake のモデルを予算の台帳を通して呼ぶ）、検査係、承認の口、出し係（G14 の `SendEntrance` だけを通す）、note の貼り付けページ、測り係と週の報告、緊急停止。
- 試験は Fake だけ（モデル・数字・Threads と Instagram の口）。Threads と Instagram は PEP の宛先として登録し、Fake の transport が受けた bytes を読み返して確かめる。実の API・実のモデル・外部の通信は使っていない。費用 $0。
- 試験 30 件（`tests/unit/test_s1_sns_harness.py`）。変異 47 個のうち 46 個を両 UID で殺した。残る 1 個は同じ理由で別の所が拒む等価のもの（6 章）。

## 2. 部品と流れ

| 部品 | module | すること |
|---|---|---|
| アカウント帳 | `accounts.py` | アカウントごとに持ち主・ブランド・ジャンル・1 日の上限・AI ラベルの文・承認者（`UserId` と鍵の id）・宛先・禁止の言葉を持つ。記録はオーナーの署名つきだけ受ける（`book_id`・連番・種類・中身に署名。P1 の鍵は拒む） |
| 集め係・計画係・書き係 | `roles.py` | モデルの口を `BudgetedModel` 経由で呼ぶ。書き係は本文の後に AI ラベルの文を付け、ジャンルからハッシュタグを作る |
| 予算 | `budget.py` | 1 回の呼び出しごとに台帳へ `hold_call`（最大額）→ 答えの後 `charge`。答えが無い・例外・額がおかしい時は最大額を「不明」として数える |
| 検査係 | `checks.py` | 空、字数、ハッシュタグの数と形、Instagram の画像、note のタイトル、AI ラベルの有無、禁止の言葉（全体とアカウントごと。NFKC と casefold）、秘密（`SecretScanner`。タイトル・本文・画像の参照）、同じアカウントの前の投稿との重なり（文字 3-gram の Jaccard 0.6 以上） |
| 承認の口 | `approval.py` | 承認者が署名するのは「本の id・アカウント・宛先・path・本文の SHA-256・最大額」。口はアカウント自身の承認者の鍵で署名を照らし（鍵の id も自分で比べる）、検査を通してから `ExactApproval`（1 回だけ、10 分）を作り、`ExactSigner` の口で署名する。試験では chain の `owner_channel`（試験用の HMAC）。実の方式は後で |
| 出し係 | `publisher.py` | 緊急停止・アカウント・宛先・path・本文をもう一度照らし、検査を繰り返し、1 日の上限を数えてから `SendEntrance.call` を呼ぶ。送信はこの口だけ（PEP の戸口の中で動く） |
| note | `note.py` | note には API で出さない。検査を通した下書きから貼り付けページ（タイトル・本文・画像・ハッシュタグ）を作るだけ。承認の口・出し係は note を `MANUAL_ONLY` で拒む |
| 測り係 | `metrics.py` | `MetricsPort`（Fake）から数字を読み、7 日分の `SENT` の投稿で週の報告を作る |
| 緊急停止 | `stop.py` | `trip` で最初の理由を残し、台帳の `stop_spending("SNS_EMERGENCY_STOP")` も呼ぶ。承認の口・出し係・予算の口は自分で拒み、送信の途中の呼び出しは G22 の `_permit` の再確認で止まる |

1 日の流れ：集める → 計画 → 書く → 検査 → 承認者の署名 → 承認の口（`ExactApproval`）→ 出し係（検査と上限をもう一度）→ `SendEntrance` → PEP → Fake の口 → 答え → 測る。

## 3. 安全の上限

- 1 日の上限は Agent Core の側で数える（`PostLog`、壁時計の UTC の日）。数えるのは `SENT`・`STARTED`・`UNKNOWN`。送信の途中で例外が出た投稿も `UNKNOWN` で数える。
- 既定は Threads 1 日 50 件（指示のとおり）。上限を変えるのは、アカウント帳のオーナーの署名つきの記録（`LIMIT`）だけ。承認者の鍵・P1 の鍵・別の本・古い連番・別のアカウントの記録は拒む。上限は 1〜1000。
- 2 つのアカウントは承認者の鍵と宛先を共有できない（登録の時に拒む）。オーナーや P1 の鍵を承認者にもできない。

## 4. 自分で決めたこと（設計書で確かめていない）

| 項目 | 決めた値 | 理由 |
|---|---|---|
| Instagram の 1 日の上限の既定 | 25 | 指示に無い。Threads より少なく置いた |
| note の 1 日の上限の既定 | 1 | 手で貼るので 1 |
| 字数の上限 | Threads 500、Instagram 2200、note 20000 | **未確認**（各社の仕様を見ていない） |
| ハッシュタグの数 | Threads 1、Instagram 30、note 10 | **未確認** |
| 重なりの閾値 | 0.6（文字 3-gram の Jaccard） | 仮の値 |
| Fake の口の path | `/v1/threads/posts`、`/v1/instagram/media` | Fake の値。実の API の path ではない |
| `ExactApproval` の承認者の役 | `OWNER` | 送信の入口の `check_approval` が OWNER を求めるため。承認者の `UserId` はアカウントごとに別 |

## 5. 試験（`tests/unit/test_s1_sns_harness.py`、30 件）

| 指示の項目 | 試験 |
|---|---|
| 1 日分の流れ（集める → 承認 → 出す → 測る） | `test_one_day_...`：2 アカウント × 2 件が Fake の口に届く。本文に AI ラベルとハッシュタグ。モデルの呼び出し 8 回がすべて押さえ → 精算され、台帳の数が 16・不明 0。週の報告の数 |
| 承認していない文は出ない | 変えた文（署名が合わない・要求が合わない）、別の文の承認を付け替え（入口が `WRONG_ACTION`）、本文の差し替え（`BODY_MISMATCH`）、path の差し替え（`PATH_MISMATCH`）、同じ投稿の 2 回目（`OVERLAP`、再起動の後は入口の 1 回限りの承認が `USED`） |
| 別のアカウント | B の承認者が A の投稿に署名、A の承認を B の宛先・B の下書きへ（`APPROVER_SIGNATURE`・`DESTINATION_MISMATCH`・`ACCOUNT_MISMATCH`・`WRONG_ACTION`） |
| 上限を超える数 | オーナーの記録で上限 2 → 3 件目は `DAILY_LIMIT`、次の UTC の日はまた出る。B の上限は別。途中で壊れた送信も数える |
| AI ラベルの無い文・秘密を含む文 | 検査係・承認の口・出し係の 3 か所で拒む（承認の口を通らずにオーナーの口で作った `ExactApproval` でも出し係が拒む）。秘密は本文・canary・画像の参照 |
| 緊急停止の後は何も出ない | 承認の口・出し係・予算の口・集め係・入口がすべて拒む。PEP の確認で待っている間に止めた投稿も送らない（G22 の `_permit`） |
| 2 つのアカウントが互いの鍵・上限・承認を使えない | 鍵・宛先の共有、オーナー／P1 の鍵を承認者に、を拒む。上限の記録は 1 アカウントだけに効く |
| その他 | アカウント帳の署名（別の鍵・別の本・別の連番・別の種類・P1）、承認の文に入るもの、予算（押さえ・精算・不明・`MODEL_COST`・`ABOVE_ALLOCATION`・`SPENDING_STOPPED`）、note のページ、package の向き（`agent_core` などは harness を import しない。harness は egress の中身・adapters・socket・http・urllib・sqlite3 を import しない） |

**手順のずれ（開示）**：package の code を試験より先に書いた。赤は、`0ab945e` の木に試験と `tests/sns_support` だけを置いて走らせたもの（package が無いので集める段で失敗：両 UID とも `1 error`、rc 2）。

## 6. 検証の結果

- 赤：`0ab945e` の写しで両 UID とも `ModuleNotFoundError: agent_core_harness`（rc 2）。
- 変異（主な関門ごと、両 UID）：47 個。1 回目は 43 個を殺し、4 個が生き残った。D02（承認の口のアカウント照合）、D05（承認の口の鍵 id 照合）、M03（失敗時の精算）は試験を足して殺した。P02（出し係のアカウント照合）は等価：消しても次の `post_body` が同じ `ACCOUNT_MISMATCH` で拒む。結果は 46 殺／1 等価。
- 静的検査：ruff、ruff format、mypy（497 files）、import-linter（14 kept）、すべて通った。守る定義の AST は `0ab945e` と同じ（11 件、DIFF 0）。
- 全体の回帰（clone の中、両 UID、wrapper 経由）：両 UID とも 8667 passed、失敗 0（6.1）。

### 6.1 全体の回帰

`2d58f09`（S1 の code と試験）の既定の選びを、走る UID が持つ git clone の中で 1 回ずつ、SIGINT／SIGHUP を既定に戻す wrapper 経由で走らせた。

| UID | 結果 | SigIgn |
|---|---|---|
| 1000 | 8667 passed、141 deselected、失敗 0、rc 0（612 秒） | `0000000001001000` |
| 0 | 8667 passed、141 deselected、失敗 0、rc 0（598 秒） | `0000000001001000` |

`/tmp` は 1777 のまま。この文書を足す commit は文書だけを変える（文書を読む試験を別に走らせた）。

## 7. 限り（今の骨組みでしていないこと）

1. `PostLog` はメモリの中だけ。再起動すると 1 日の数と重なりの履歴が消える。同じ承認の 2 回目は入口の 1 回限りの承認が拒むが、新しい承認での投稿は上限を数え直してしまう。実の運用の前に、数を台帳か耐久の記録に置く必要がある。
2. モデルの呼び出しは PEP を通らない（Fake は同じ process の中）。実のモデルにすると外への通信になるので、送信と同じ入口・PEP を通す形にする必要がある。
3. `BudgetedModel` は台帳に直接 `hold_call`・`charge` を書く。入口のような証人の checkpoint は自分では作らない。
4. 測り係の数字も、実にすると外からの読み取り（egress）になる。今は Fake の口。
5. 緊急停止は台帳全体の支出も止める（SNS 以外の Run も止まる）。分けるかはオーナーの判断。
6. 承認の口が `ExactApproval` の署名の口（試験では `owner_channel`）を持つ。承認者の署名を照らしてから署名するが、口を持つ process が承認者を飛ばせる形である。実の方式（承認者の端末で署名など）は後で決める。オーナーの口で直接作った `ExactApproval` も、出し係の検査と上限は通るので出る（試験 `test_an_owner_made_exact_approval_meets_the_publishers_checks_only`）。
7. 検査は文字の照合だけ。画像の中身、リンク先、意味の上での誤り・権利は見ない。
8. 字数・ハッシュタグの数は各社の仕様で確かめていない（4 章）。

## 8. 未確認の項目

- `SNS_HARNESS_DESIGN v1` の本文（受け取っていない）。
- Threads・Instagram・note の実の API・字数・ハッシュタグ・投稿数の上限。
- AI ラベルの文の正しい書き方（各社の規約）。
