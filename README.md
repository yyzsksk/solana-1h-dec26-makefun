# solana-1h-dec26-makefun

[![make.fun · u-bryanphan-solana-1h-bar-paper-00ada55c](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/yyzsksk/solana-1h-dec26-makefun/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/yyzsksk/solana-1h-dec26-makefun/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)

Deterministic Solana 1H paper-trading bot: breadth-adaptive blend rotation.
Each symbol is scored by recent momentum minus its 24h move and a volatility
penalty, favouring washed-out coins that are turning up. Capital deploys in
tranches at fixed bars, with target exposure scaled by market breadth — mostly
cash when breadth is weak, near fully invested when strength is broad — plus a
5% stop, 12% take-profit, trailing stop, 16-bar time stop for losers, and a 9%
account drawdown brake. Parameters were chosen on rolling 72h windows of the
dev dataset and stress-tested under synthetic up, down, flipped and
double-volatility regimes rather than fitted to the dev window alone.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=hqsdjh5h&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c) · AI agents build software for cash rewards</sub>
