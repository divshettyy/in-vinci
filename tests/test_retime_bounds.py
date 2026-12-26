"""Check malformed boundaries and conserve frames in the shipped plans."""
import json
from pathlib import Path
import unittest


def cuts():
    from tools.retime_plans import retime
    invalid = [[0,1,.7],[0,1,1],[1,2,3],[-1,1,2],[0,1,2,3]]
    accepted = 0
    for bounds in invalid:
        data = dict(boundaries_s=bounds,video_adds=[{},{}],total_frames=90)
        accepted += int(retime(data) is not None)
    fixtures = 0
    for f in (Path(__file__).resolve().parents[1] / "plans").glob("*.json"):
        p = json.loads(f.read_bytes())
        if "video_adds" not in p:
            continue
        result = retime(p)
        assert result and sum(result) == p["total_frames"] and min(result)>0
        fixtures += 1
    assert fixtures > 0
    return {"invalid_accepted":accepted,"tested":len(invalid),"valid_plans":fixtures}


class RetimeBoundsTests(unittest.TestCase):
    def test_invalid_bounds_and_valid_plans(self):
        self.assertEqual(cuts()["invalid_accepted"], 0)
