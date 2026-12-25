# Clearance, before and after 25 December 2026

[Clearance](https://github.com/OoJae/clearance-subnet) is subnet 756 on Bittensor's test network. MIT License.

| Version | Commit | Who is paid |
| --- | --- | --- |
| `before/rule.py` | `1316e5c47d12f7714faf58c07a079037aecc4311` | The leader, and past winners that stay within 3% of it, by crowns whose credit halves every two weeks |
| `after/rule.py` | [`0580aa26e2d919ad6ba0568d429526bf76fd80d8`](https://github.com/OoJae/clearance-subnet/commit/0580aa26e2d919ad6ba0568d429526bf76fd80d8) | Only the current leader |

**These two files are ours.** We read `validator/state.py`, `protocol/weights.py` and `protocol/crown.py` and wrote the rule again, shorter, in plain Python. Unlike the packs in `targets/`, nothing here is a byte-for-byte copy, and nothing was run on the live subnet. The owner confirmed the flaw in a simulation with the real code.

Simulated: the decisions, every forecaster's errors, a rival that is 4 to 5% better, and a beaten leader that comes back to within 2% of it. Without that last step the move earns nothing.

`python scripts/clearance_runs.py` repeats our 11 searches of each version, in about four minutes. [What it printed](../clearance-runs.txt).
