# For judges

Each criterion of Track 1, what we did about it, and a check that takes about a minute. [Back to the README](../README.md).

You need Python 3.13 and nothing else, except for the check on the test network:

```console
git clone https://github.com/mryavascann/loophole
cd loophole
```

| Criterion | What we did | Check it |
| --- | --- | --- |
| **Incentive mechanism design** (30%) | One flaw is paid once, to whoever sealed it first. The payment comes out of what the team burned, never more than 80% of it. Copies, tweaks and mixes earn 0 | `python -m loophole.selfaudit` plays seventeen attacks on our own payout in seconds. [The threat model](incentive-design.md#attacks-on-loophole-itself) also names what still works |
| **Technical execution** (25%) | Subnet 770 on the test network has two validators and has paid a miner from outside our team. Anybody can recompute every row of weights from the chain | [The last check on GitHub](https://github.com/mryavascann/loophole/actions/workflows/check.yml), or run it: below |
| **Market relevance** (15%) | We read the public code of 119 live subnets: at least 24 closed a hole in their reward rule in the last 12 months, 11 of them more than once | [The list](closed-holes.md), with a link to every change |
| **Suitability for Bittensor** (10%) | The hole that pays is often a move that the team did not think of. Miners compete to find it, validators only replay it, and both get the same number from the same block hash | `python -m loophole.demo`, a few seconds: the team's own search calls the rule clean at 1.15x, then a miner earns 2.9x |
| **Scalability and economics** (10%) | Teams pay by burning our alpha, so emission carries the payment and does not fund it. A new customer is one folder that validators vote in, without a change of our code | [The full economics](economics.md), with what a miner earns and when it does not pay. `python -m loophole.economics` prints the tables |
| **Go-to-market** (10%) | Free scan in a team's own GitHub, free private pilot, then a paid listing. Teams in this hackathon went first, and [three changed their rule](../README.md#three-teams-changed-their-rule-after-our-check) | Their own commits, linked there. [Who comes next, and what it costs](go-to-market.md) |

**The test network, without a wallet.** Linux or WSL, about a minute with the installation:

```console
pip install bittensor==11.3.16 pynacl==1.6.2
mkdir -p runs
python -m loophole.testnet verify --json runs/check.json
```

It replays every claim on 770 on the target's own code, computes who is owed what, and prints `same` or `differs` for every row a validator sent. [What it reads, and why you need not trust our files](testnet.md#check-us-no-wallet-needed).

**What is simulated.** The scoring code is the real one, byte for byte. The work it scores is a simulation, except on the test network. [The table](../README.md#what-is-real-and-what-is-simulated).
