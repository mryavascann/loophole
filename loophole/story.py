"""What our own subnet accepts, without a vote: the packs of an example team."""

from pathlib import Path
import shutil

from targets.bitmind_sn34 import pack as bitmind
from targets.taoshi_sn8 import pack as taoshi
from .demo import ANY_FRAME, FIRST_DRAFT, WITH_FIX
from .live import accept
from .packs import load, no_fix, variant


def story(folder, team_key=None, embargo=0, run=load):
    """By target and oldest first: the three versions of the demo and, once the example team has a key, a rule whose
    findings that team reads first. Built anew on every start. `run` is how packs run."""
    shutil.rmtree(folder, ignore_errors=True)
    packs = [variant(bitmind, Path(folder) / name, text, run) for name, text in
             (("live_first_draft", FIRST_DRAFT), ("live_any_frame", ANY_FRAME), ("live_with_fix", WITH_FIX))]
    targets = {"bitmind": [accept(pack) for pack in packs]}
    if team_key:
        secret = no_fix("taoshi_before_fix") + f"OWNER_KEY = {team_key!r}\nEMBARGO = {embargo!r}\n"
        targets["taoshi"] = [accept(variant(taoshi, Path(folder) / "live_private", secret, run))]
    return targets
