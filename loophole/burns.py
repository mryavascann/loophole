"""Read listings and miner pay from decoded blocks of a subtensor chain. No node and no SDK needed here.

A listing is one signed `Utility.batch_all` with exactly two calls, `add_stake_burn` on our subnet and
then `remark_with_event` with the message below. Everything else that burns alpha is only a burn.
"""

import re

from .chain import Burn

MESSAGE = re.compile(r"loophole:list:([A-Za-z0-9_]{1,64}):([0-9a-f]{64})")
SHAPE = [("SubtensorModule", "add_stake_burn"), ("System", "remark_with_event")]
MECHANISMS = 4096  # the chain counts a subnet's extra mechanisms as netuid + 4096, + 8192, ...


def message(rule, pack_sha256):
    """What a lister writes next to its burn."""
    text = f"loophole:list:{rule}:{pack_sha256}"
    if not MESSAGE.fullmatch(text):
        raise ValueError("a listing names a rule and the SHA-256 of its pack")
    return text


def _calls(extrinsic):
    """[(pallet, call, arguments)] in a signed batch_all at the top of an extrinsic, otherwise nothing."""
    if not extrinsic or not extrinsic.get("address"):  # none at all if the SDK could not decode it
        return []
    call = extrinsic["call"]
    if (call["call_module"], call["call_function"]) != ("Utility", "batch_all"):
        return []
    return [(part["call_module"], part["call_function"], {arg["name"]: arg["value"] for arg in part["call_args"]})
            for part in call["call_args"][0]["value"]]


def has_burn(events, netuid):
    return any(event["event_id"] == "AddStakeBurn" and event["attributes"]["netuid"] == netuid for event in events)


def listings(block, extrinsics, events, netuid, registration_cost):
    """The listings in one block, in order.

    Amounts and the lister come from the events. The hotkey in `AddStakeBurn` is no proof of who paid,
    because the caller picks it freely, and its alpha is what was bought, a rao more than was burned in our
    runs. `AlphaBurned` has the coldkey that signed and the alpha really burned.
    """
    found = []
    for index, extrinsic in enumerate(extrinsics):
        own = {event["event_id"]: event["attributes"] for event in events if event["extrinsic_idx"] == index}
        calls = _calls(extrinsic)
        # A failed batch leaves no burn event, because batch_all undoes all of it.
        if [call[:2] for call in calls] != SHAPE or own.get("AddStakeBurn", {}).get("netuid") != netuid:
            continue
        named = MESSAGE.fullmatch(str(calls[1][2]["remark"]))
        if named:
            lister, _, alpha, _ = own["AlphaBurned"]
            found.append(Burn(block, index, lister, *named.groups(), own["AddStakeBurn"]["amount"], alpha,
                              registration_cost))
    return found


def miner_pay(events, netuid):
    """[rao of alpha] by UID that an epoch in this block gave to miners, or [] without an epoch.

    It includes what went to the subnet owner's hotkeys. The chain burns that part.
    """
    rows = [event["attributes"]["emissions"] for event in events
            if event["event_id"] == "IncentiveAlphaEmittedToMiners"
            and event["attributes"]["netuid"] % MECHANISMS == netuid]
    return [sum(uid) for uid in zip(*rows)]
