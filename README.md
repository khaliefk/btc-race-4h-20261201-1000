# Clip-Trend cbBTC Scalper

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/khaliefk/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/khaliefk/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

Bot trading cbBTC/USDC di bar 1 menit (protokol agent-fun/bars-replay/v1, Python 3.13, stdlib saja).

Strategi: posisi inti mengikuti tren EMA(8)/EMA(21) dengan hysteresis, dibangun dan ditutup dalam clip $100 (target inti $850 dari modal $1.000). Di sekitar inti, clip swing membeli pantulan dari low trailing dan menjual saat pullback dari peak clip, take-profit, atau stop-loss clip. Entry momentum cepat (return 6 bar + breakout high 15 bar) menangkap leg yang mulai di awal window. Saat flat, satu clip swing membeli bounce di atas EMA(21), plus clip asuransi berkala supaya bot tetap trading di pasar mati. Rotasi backstop tiap 18 bar tanpa trade menjaga frekuensi, dengan rebuy hanya saat harga dip dari harga jual rotasi. Exit inti saat tren berbalik, trailing stop 85 bps dari peak, atau stop-loss 120 bps. Long only, deterministik, tanpa network dan tanpa wall clock.
