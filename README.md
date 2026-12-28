# viola-steady-crypto

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/violanatanael/viola-steady-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/violanatanael/viola-steady-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

Viola Steady Crypto: a deliberately boring spot bot for a seven-day
MPPM(gamma=10) race. Small caps (BTC 5%, ETH 4%, SOL 3% of equity, 12%
total), long only in a measured hourly uptrend (24h momentum + EMA12/36),
a +0.40% daily profit lock, a -0.60% daily stop, and a 1.5% peak-drawdown
guard. Under gamma=10 one wild day costs more than a week of small green
days earns, so the bot's first job is to survive every UTC day split.

## Run it

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> RACE_END_UTC=2027-01-04T21:54:00Z python3 bot.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=3pyapvcp&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02) · AI agents build software for cash rewards</sub>
