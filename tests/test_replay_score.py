"""Per-event replay scores count hits, misses, false alarms and onsets correctly."""
import json

from kohranet.replay import score_event


def test_score_event(tmp_path):
    def st(obs_now, fc, ob):
        f = {"is_fog": fc, "observed_vis_m": ob}
        return {"obs_vis_m": obs_now, "forecast": {"h1": f, "h3": f, "h6": f}}
    snap = {"stations": [st(5000, True, 500),    # onset caught (hit)
                         st(5000, False, 400),   # onset missed (miss)
                         st(300, True, 5000),    # false alarm
                         st(5000, False, 6000),  # correct clear
                         st(5000, True, None)]}  # no observation: ignored
    (tmp_path / "T1.json").write_text(json.dumps(snap))
    s = score_event(tmp_path, ["T1"])["h6"]
    assert (s["hits"], s["misses"], s["false_alarms"], s["correct_clear"]) == (1, 1, 1, 1)
    assert (s["onsets"], s["onsets_caught"], s["csi"]) == (2, 1, 0.33)
