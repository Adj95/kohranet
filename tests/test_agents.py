import json
import pathlib

import pandas as pd
import pytest

from kohranet import advisory as A
from kohranet import agents as AG
from tests.fake_model import ScriptedModel, tool_results

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _snapshot():
    """Small hand-made snapshot: Yamuna Expressway RED, Delhi airport ORANGE."""
    def corr(name, stops, p_fog, p_dense, near):
        return {"name": name, "stops": stops, **{f"h{h}": {
            "coverage": 1.0, "max_p_fog": p_fog, "max_p_dense": p_dense, "min_vis_m": 150.0,
            "share_fog": 0.6, "share_dense": 0.3, "worst_point": [27.5, 77.7], "worst_near": near}
            for h in (1, 3, 6)}}
    return {
        "issued_at": "2024-01-23T12:00:00+00:00", "horizons": [1, 3, 6],
        "roads": {"yamuna_expressway": corr("Yamuna Expressway", ["Greater Noida", "Agra"], 0.9, 0.7, "Mathura"),
                  "nh44_delhi_amritsar": corr("NH-44", ["Delhi", "Amritsar"], 0.1, 0.02, "Karnal")},
        "rail": {"delhi_howrah": corr("Delhi - Howrah", ["New Delhi", "Howrah"], 0.5, 0.1, "Kanpur")},
        "stations": [{"icao": "VIDP", "name": "Delhi (IGI Airport)", "lat": 28.567, "lon": 77.103,
                      "obs_time": "2024-01-23T12:00:00+00:00", "obs_vis_m": 3000.0,
                      "forecast": {f"h{h}": {"vis_m": 400.0, "p_fog": 0.8, "p_dense": 0.3,
                                             "is_fog": True, "is_dense": False} for h in (1, 3, 6)}}],
    }


def test_levels_are_deterministic():
    s = _snapshot()
    assert A.corridor_levels(s, "roads")["yamuna_expressway"]["overall"] == "RED"
    assert A.corridor_levels(s, "roads")["nh44_delhi_amritsar"]["overall"] == "GREEN"
    assert A.corridor_levels(s, "rail")["delhi_howrah"]["overall"] == "YELLOW"
    assert A.airport_levels(s)["VIDP"]["overall"] == "ORANGE"
    assert A.level_from_probs(None, None) == "UNKNOWN"


def test_tools_return_grounded_json_and_reject_unknown_ids():
    t = AG.make_tools(_snapshot())
    ov = json.loads(t["fog_overview"]())
    assert ov["roads"]["yamuna_expressway"] == "RED"
    d = json.loads(t["road_corridor"](corridor_id="yamuna_expressway"))
    assert d["by_horizon"]["h3"]["worst_near"] == "Mathura"
    assert "error" in json.loads(t["road_corridor"](corridor_id="made_up_road"))
    assert json.loads(t["airport"](icao="vidp"))["overall"] == "ORANGE"


def test_specialist_runs_strands_loop_with_tools_and_structured_output():
    adv = {"summary_en": "Dense fog on the Yamuna Expressway.", "summary_hi": "यमुना एक्सप्रेसवे पर घना कोहरा।",
           "items": [{"id": "yamuna_expressway", "headline_en": "Dense fog near Mathura tonight.",
                      "headline_hi": "आज रात मथुरा के पास घना कोहरा।"},
                     {"id": "invented_road", "headline_en": "x", "headline_hi": "x"}]}
    model = ScriptedModel([
        [("fog_overview", {})],
        [("road_corridor", {"corridor_id": "yamuna_expressway"})],
        [("SectorAdvisory", adv)],
        "Done.",
        "Done.", "Done.",  # spare turns for rail/air falling back
    ])
    snap = _snapshot()
    out = AG.generate_bulletin(snap, model=model)
    road = out["sectors"]["road"]
    assert road["source"] == "agent"
    ye = next(x for x in road["items"] if x["id"] == "yamuna_expressway")
    assert ye["level"] == "RED"  # from rules, not the agent
    assert ye["headline_en"] == "Dense fog near Mathura tonight."
    assert all(x["id"] != "invented_road" for x in road["items"])  # unknown id dropped
    # The tools really ran inside the Strands loop and fed the model real data
    seen = " ".join(tool_results(model.seen_messages[2]))
    assert "Mathura" in seen and "RED" in seen


def test_bulletin_falls_back_to_rules_when_model_fails():
    class Broken(ScriptedModel):
        async def stream(self, *a, **k):
            raise RuntimeError("bedrock unavailable")
            yield  # pragma: no cover
    out = AG.generate_bulletin(_snapshot(), model=Broken([]))
    for sector in AG.SECTORS:
        assert out["sectors"][sector]["source"] == "rules"
    assert out["sectors"]["road"]["items"][0]["level"] == "RED"


def test_fog_desk_orchestrator_calls_specialist_as_tool():
    spec = ScriptedModel([[("road_corridor", {"corridor_id": "yamuna_expressway"})],
                          "RED on Yamuna Expressway near Mathura."])
    orch = ScriptedModel([[("road_desk", {"question": "Delhi to Agra at 5 AM?"})],
                          lambda msgs: "Avoid: " + tool_results(msgs)[-1]])
    agent = AG.fog_desk(_snapshot(), model=orch, specialist_model=spec)
    reply = str(agent("Can I drive Delhi to Agra at 5 AM?"))
    assert "Mathura" in reply and "RED" in reply


@pytest.mark.skipif(not (ROOT / "models/meta.json").exists(), reason="needs model + data")
def test_rule_bulletin_on_real_demo_snapshot():
    from kohranet import model as M, nowcast as N
    hourly = pd.read_parquet(ROOT / "data/processed/hourly.parquet")
    at = pd.Timestamp("2024-01-23T12:00Z")
    snap = N.build_snapshot(hourly[(hourly.time > at - pd.Timedelta(hours=30)) & (hourly.time <= at)],
                            M.load(ROOT / "models"), at)
    b = A.rule_based_bulletin(snap)
    assert set(b["sectors"]) == {"road", "rail", "air"}
    assert any(x["level"] in ("YELLOW", "ORANGE", "RED") for x in b["sectors"]["air"])
