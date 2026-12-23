# Go to market

## Who needs this first

Teams about to switch on a reward rule: a new subnet, a new reward track, or a change to live scoring. Fixing a rule costs least before emissions depend on it.

On 22 December 2026, 27 of the 142 live subnets had been registered in the last 60 days ([chain snapshot](../evidence/chain-snapshot.json)). Live subnets have the problem too: at least 24 of the 119 with public code closed a way to be paid without the work in the last 12 months, 17 of them while the rule was live ([the list](closed-holes.md)).

## Three steps, each useful on its own

| Step | What the team does | What it gets | Price |
| --- | --- | --- | --- |
| 1. Scan | Keeps a test pack in its repository and adds [our GitHub step](add-your-rule.md#scan-every-change-of-your-rule-for-free) | Every change of its rule is tried against the moves on its own list, before it is live | Free, runs on the team's side |
| 2. Pilot | Gives permission and one commit | We write that pack and search it | Free, private |
| 3. Listing | Burns alpha for one rule | Other people search for moves that are not on the list yet, for 90 days | From 10 TAO |

The scan is how Loophole stays in use between listings. It runs again on each change without us, and it prints the hash of the pack that a listing needs. So a team that wants more than its own list has the pack ready: validators read it, and one burn opens the listing.

## The first offer: a free private pilot

| The team gives | The team gets |
| --- | --- |
| Permission and one commit | A test pack that runs its own scoring code |
| One or two sentences on what an honest miner does | The number of strategies tried and the best result |
| No payment | One command to replay any strategy that beats honest work, and a re-run after the fix |

We run our own search on our own machine. Nothing goes on chain.

**Our rules for a pilot**

- We ask before we search a team's current rule.
- The result goes to that team only. We publish it, or name the team, only with written permission.
- If we find nothing, we say so. That is not proof of safety.

## How teams hear about it

1. A direct message through a team's published contact route, about one rule change.
2. Teams building subnets in the same hackathons and launch programs.
3. The scan in a team's public repository, where other builders see it run on each pull request.

## From pilot to paid listing

A pilot uses one searcher. A listing opens the same pack to competing miners and funds their reward. The minimum was 14.30 TAO at 22 December prices ([economics](economics.md)).

Launches come first. Rule changes on live subnets come next, because one subnet can return: 11 of the 24 above closed such a hole more than once, Leadpoet seven times. For those [the team reads a finding first](incentive-design.md#live-rules-the-team-reads-first), so a listing does not hand its users a manual.

## What counts as progress

In this order: an outside team supplies its rule, confirms a result, keeps the scan in its repository, and pays for a listing.
