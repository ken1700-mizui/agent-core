# G06g の状態（STOP-5 で止めた。DRAFT、2026-12-09）

- 済み（commit は push 済み）：Q15 の決定 1〜3 の直し `aa19ab0`、試験 `2d5dd45`・`69ae453`・`19eb09f`、add2 の G09 台帳の直しの記録 `1ab7073` と試験 `ddae476`、文書 `3a85523`・`9924e0f`（G06f・G08c・G09 の文書に add2 の決定）。
- 赤：Q15 は両 UID で 15 failed、add2 は両 UID で 8 failed。弱い秘密の誤検知の測りは済み（文書の 5.3）。
- 変異（両 UID、`-x` なし、記録は手元だけ）：G06g 17・写し 6・G06e 19・G08c 43・add2 13 は、どれも KILLED。G06f は 15 KILLED（4 は当てはまらない）。前の試験だけで add2 の L01〜L04 を走らせると、L01・L03・L04 は生き残る（新しい試験が埋める穴）。
- まだ：回帰（両 UID の離した checkout）、文書の 1 章・5.4・5.5・10.5（変異の数をまだ書いていない）、証拠の枝 `claude/g06g-evidence`（STOP-5 の指示で作らない）。
- 静的な検査は `19eb09f` で済み（ruff・mypy・lint-imports 14 kept・守るクラス 11 SAME・merge-tree rc=0）。`ddae476` 以降はまだ。
- G06g-add1 はこの会話に届いていない。親の持ち主は G06g の決定 1 のとおりに入れた。
