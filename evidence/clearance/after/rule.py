"""The crown rule of Clearance (testnet subnet 756) as we read it, written again by us. Their code is not in here.

Read at commit 0580aa2: validator/state.py, protocol/weights.py, protocol/crown.py. Their test draws
2000 bootstrap samples by trademark agent, and draws them again without each of the largest agents, applicants and classes. This
one takes the same quantile of a normal curve, from sums per week.
"""

from math import log, sqrt
from statistics import NormalDist

THETA = 1.030454534  # a challenger has to be this much better
LOOKS = 12           # weekly looks of one test
BELOW = [None, 0, 0, 0, 0, 1, 3, 7, 12, 17, 24, 32, 40]  # of 2000 samples, how many may miss THETA at look k
SPREAD = 1.3         # stands for the rest of that test. Set once, from how many weeks an honest leader keeps the crown
Z = [None, *(-NormalDist().inv_cdf((below + 0.7) / 2000.4) for below in BELOW[1:])]


class State:
    """Who holds the crown, who is being tested against it, and who won it when and by how much."""

    def __init__(self, head):
        self.head, self.first, self.tests, self.crowns, self.records, self.sealed = head, {}, {}, [], [], {}

    def seals(self, key, on_time, weeks):
        """The weeks that this miner sealed in time. After a gap a challenger starts again."""
        if not on_time:
            return
        self.sealed[key] = seen = self.sealed.get(key, set()) | set(on_time)
        self.first.setdefault(key, min(on_time))
        missed = [week for week in weeks if self.first[key] <= week < max(on_time) and week not in seen]
        if missed and key != self.head:
            self.first[key] = min(week for week in on_time if week > max(missed))
            self.tests.pop(key, None)

    def shared(self, record, one, other):
        """(decisions, sum of errors of each, variance terms) over the weeks since the later of the two joined."""
        start, memo = max(self.first.get(one, 0), self.first.get(other, 0)), record["memo"]
        if (one, other, start) not in memo:
            count, total = 0, [0.0] * 5
            for week, cell in record["cells"].items():
                if week >= start:
                    part = cell(one, other)
                    count += part[0]
                    total = [have + more for have, more in zip(total, part[1:])]
            memo[one, other, start] = count, *total
        return memo[one, other, start]

    def look(self, key, head, issue):
        """(passed, size). The size is the log of how much better, at the quantile that this look allows."""
        entry = self.tests[key]
        parts = [self.shared(record, head, key) for record in self.records if record["issue"] >= entry]
        count, theirs, mine, hh, hc, cc = (sum(column) for column in zip(*parts)) if parts else (0,) * 6
        if not count:
            return False, None
        ratio = log(theirs / mine)
        error = sqrt(max(hh / theirs ** 2 - 2 * hc / theirs / mine + cc / mine ** 2, 0.0))
        size = ratio - Z[min(issue - entry + 1, LOOKS)] * SPREAD * error
        return size >= log(THETA), size

    def issue(self, issue, cells, keys):
        self.records = [*self.records, {"issue": issue, "cells": cells, "memo": {}}][-(LOOKS + 1):]
        for key in keys:
            if key != self.head and key not in self.tests and key in self.first:
                self.tests[key] = issue
        winners = []
        for key in sorted(self.tests, key=lambda key: (self.tests[key], key)):
            passed, size = self.look(key, self.head, issue)
            if passed:
                winners.append((key, size))
        over = [key for key, entry in self.tests.items() if issue - entry + 1 >= LOOKS]
        if winners:
            winners.sort(key=lambda one: (-self.first[one[0]], one[1], one[0]), reverse=True)
            best, size = winners[0]
            for key, larger in winners[1:]:
                if self.look(key, best, issue)[0]:
                    best, size = key, larger
            old, self.head = self.head, best
            self.crowns.append((best, issue, size))
            del self.tests[best]
            self.tests[old] = issue + 1
        for key in over:
            if key in self.tests:
                self.tests[key] = issue + 1

    def shares(self, issue):
        """What each miner is paid, as a share. Only the leader is, since commit 0580aa2."""
        return {self.head: 1.0}
