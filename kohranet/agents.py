"""KohraNet multi-agent layer (Strands Agents on Amazon Bedrock).

* Three sector specialists (road, rail, air) read the nowcast through tools
  and write a bilingual (English + Hindi) advisory for their sector.
* A "Fog Desk" orchestrator answers free-form traveller questions by calling
  the specialists as tools (agents-as-tools pattern).

Safety design: alert LEVELS come from kohranet.advisory (deterministic, from
model probabilities). Agents only write wording. Agent output is merged onto
the rule-based bulletin by id; anything unknown is dropped and anything missing
falls back to the rule-based text. So a model failure can degrade wording,
never the alert itself.
"""
from __future__ import annotations

import json
import logging
import os

from pydantic import BaseModel, Field

from kohranet import advisory as A

log = logging.getLogger(__name__)

DEFAULT_MODEL_ID = os.environ.get("KOHRANET_MODEL_ID", "global.amazon.nova-2-lite-v1:0")
DEFAULT_REGION = os.environ.get("KOHRANET_BEDROCK_REGION", os.environ.get("AWS_REGION", "ap-south-1"))

SECTORS = ("road", "rail", "air")


# ------------------------------------------------------------------ schemas
class ItemText(BaseModel):
    id: str = Field(description="Corridor id or airport ICAO code, exactly as given by the tools")
    headline_en: str = Field(description="One short English sentence for travellers")
    headline_hi: str = Field(description="The same message in simple Hindi (Devanagari)")


class SectorAdvisory(BaseModel):
    summary_en: str = Field(description="2-3 sentence English overview for this sector")
    summary_hi: str = Field(description="The same overview in simple Hindi (Devanagari)")
    items: list[ItemText] = Field(description="One entry per corridor/airport that is not GREEN")


# ------------------------------------------------------------------ tools
def make_tools(snapshot: dict):
    """Tools bound to one nowcast snapshot. Plain functions, testable without a model."""
    from strands import tool

    road = A.corridor_levels(snapshot, "roads")
    rail = A.corridor_levels(snapshot, "rail")
    air = A.airport_levels(snapshot)

    @tool
    def fog_overview() -> str:
        """Overall fog situation: issue time, horizons and the alert level of every corridor and airport."""
        return json.dumps({
            "issued_at_utc": snapshot["issued_at"],
            "horizons_hours": snapshot["horizons"],
            "roads": {k: v["overall"] for k, v in road.items()},
            "rail": {k: v["overall"] for k, v in rail.items()},
            "airports": {k: v["overall"] for k, v in air.items()},
            "level_meaning": {"RED": "dense fog (<200 m) likely", "ORANGE": "dense fog possible",
                              "YELLOW": "fog (<1 km) likely", "GREEN": "no significant fog"},
        })

    def _corridor(group: str, levels: dict, cid: str) -> str:
        if cid not in snapshot.get(group, {}):
            return json.dumps({"error": f"unknown id {cid}", "valid_ids": sorted(levels)})
        info = snapshot[group][cid]
        return json.dumps({
            "id": cid, "name": info["name"], "stops": info["stops"],
            "levels": levels[cid]["levels"], "overall": levels[cid]["overall"],
            "by_horizon": {f"h{h}": {k: info[f"h{h}"].get(k) for k in
                                     ("max_p_fog", "max_p_dense", "min_vis_m", "share_fog", "worst_near")}
                           for h in snapshot["horizons"] if f"h{h}" in info},
            "recommended_action": A.ACTIONS["road" if group == "roads" else "rail"].get(levels[cid]["overall"]),
        })

    @tool
    def road_corridor(corridor_id: str) -> str:
        """Fog forecast along one highway for the next 1, 3 and 6 hours.

        Args:
            corridor_id: one of the ids listed by fog_overview under "roads".
        """
        return _corridor("roads", road, corridor_id)

    @tool
    def rail_corridor(corridor_id: str) -> str:
        """Fog forecast along one rail line for the next 1, 3 and 6 hours.

        Args:
            corridor_id: one of the ids listed by fog_overview under "rail".
        """
        return _corridor("rail", rail, corridor_id)

    @tool
    def airport(icao: str) -> str:
        """Latest observation and 1/3/6-hour visibility forecast for one airport.

        Args:
            icao: ICAO code, e.g. VIDP (Delhi), VILK (Lucknow), VIAR (Amritsar).
        """
        st = next((s for s in snapshot["stations"] if s["icao"] == icao.upper()), None)
        if st is None:
            return json.dumps({"error": f"no current data for {icao}", "valid": sorted(air)})
        return json.dumps({**st, "levels": air[st["icao"]]["levels"], "overall": air[st["icao"]]["overall"],
                           "recommended_action": A.ACTIONS["air"][air[st["icao"]]["overall"]]})

    return {"fog_overview": fog_overview, "road_corridor": road_corridor,
            "rail_corridor": rail_corridor, "airport": airport}


SPECIALIST_PROMPT = """You are the KohraNet {sector} fog desk for North India's Indo-Gangetic Plain.
Use the tools to read the current fog nowcast. Rules:
- Every fact must come from a tool result. Never invent visibility values, probabilities, places or times.
- Alert levels are fixed by the forecast system. Report them as given; never upgrade or downgrade them.
- Times in tool results are UTC; convert to IST (UTC+5:30) when you mention them.
- Write for ordinary travellers: short, calm, specific about where and when. Hindi must be simple Devanagari.
- Include one item for every {unit} whose level is not GREEN, using its exact id.
"""

ORCHESTRATOR_PROMPT = """You are KohraNet Fog Desk, a fog safety assistant for travellers in North India.
Answer the traveller's question using the road, rail and air desks (tools). Rules:
- Ground every statement in tool results. If the data does not cover the place, say so plainly.
- Never change an alert level. Give the level, the worst place and time window (IST), and the recommended action.
- Reply in the language the traveller used (Hindi or English). Keep it under 120 words.
"""


def _model(model=None):
    if model is not None:
        return model
    from kohranet import llm  # Bedrock by default; Anthropic/OpenAI only while Bedrock is blocked
    return llm.make_model()


def _sector_tools(tools: dict, sector: str):
    specific = {"road": "road_corridor", "rail": "rail_corridor", "air": "airport"}[sector]
    return [tools["fog_overview"], tools[specific]]


def specialist(snapshot: dict, sector: str, model=None, tools=None):
    from strands import Agent
    tools = tools or make_tools(snapshot)
    unit = "airport" if sector == "air" else "corridor"
    return Agent(model=_model(model), tools=_sector_tools(tools, sector),
                 system_prompt=SPECIALIST_PROMPT.format(sector=sector, unit=unit),
                 callback_handler=None, name=f"{sector}_desk")


def merge_advisory(rule_bulletin: dict, sector: str, adv: SectorAdvisory | None) -> dict:
    """Attach agent wording to the deterministic bulletin; levels are never taken from the agent."""
    sec = {"items": [dict(x) for x in rule_bulletin["sectors"][sector]], "source": "rules"}
    if adv is None:
        return sec
    by_id = {i.id: i for i in adv.items}
    known = {x["id"] for x in sec["items"]}
    dropped = sorted(set(by_id) - known)
    if dropped:
        log.warning("agent returned unknown ids for %s: %s", sector, dropped)
    for x in sec["items"]:
        t = by_id.get(x["id"])
        if t is not None:
            x["headline_en"], x["headline_hi"] = t.headline_en, t.headline_hi
    sec.update(summary_en=adv.summary_en, summary_hi=adv.summary_hi, source="agent")
    return sec


def generate_bulletin(snapshot: dict, model=None) -> dict:
    """Bulletin for all three sectors. Falls back to rule text per sector on any agent error."""
    rules = A.rule_based_bulletin(snapshot)
    tools = make_tools(snapshot)
    out = {"issued_at": snapshot["issued_at"], "sectors": {}}
    if model is None:  # name the model that actually wrote the text (after any quota fallback)
        from kohranet import llm
        out["model"] = llm.describe()
    for sector in SECTORS:
        adv = None
        for attempt in range(3):
            try:
                agent = specialist(snapshot, sector, model=model, tools=tools)
                res = agent(f"Write the current {sector} fog advisory.", structured_output_model=SectorAdvisory)
                adv = res.structured_output
                break
            except Exception as e:  # noqa: BLE001 - any model/service failure must not block alerts
                from kohranet import llm
                if model is None and llm.is_quota_error(e) and llm.note_quota_error(e):
                    continue  # retry on the next model
                log.exception("agent failed for %s: %s", sector, e)
                break
        out["sectors"][sector] = merge_advisory(rules, sector, adv)
    if model is None:
        from kohranet import llm
        out["model"] = llm.describe()
    return out


def fog_desk(snapshot: dict, model=None, specialist_model=None):
    """Orchestrator agent; specialists are exposed to it as tools."""
    from strands import Agent, tool
    tools = make_tools(snapshot)
    smodel = specialist_model if specialist_model is not None else model

    def _desk(sector):
        def ask(question: str) -> str:
            return str(specialist(snapshot, sector, model=smodel, tools=tools)(question))
        return ask

    road_q, rail_q, air_q = _desk("road"), _desk("rail"), _desk("air")

    @tool
    def road_desk(question: str) -> str:
        """Ask the road fog desk about highways and driving.

        Args:
            question: the traveller's road question, with route and time if known.
        """
        return road_q(question)

    @tool
    def rail_desk(question: str) -> str:
        """Ask the rail fog desk about train routes.

        Args:
            question: the traveller's rail question.
        """
        return rail_q(question)

    @tool
    def air_desk(question: str) -> str:
        """Ask the air fog desk about airports and flights.

        Args:
            question: the traveller's flight or airport question.
        """
        return air_q(question)

    return Agent(model=_model(model), tools=[tools["fog_overview"], road_desk, rail_desk, air_desk],
                 system_prompt=ORCHESTRATOR_PROMPT, callback_handler=None, name="fog_desk")
