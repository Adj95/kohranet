"""A scripted stand-in for Bedrock so the real Strands agent loop runs in tests.

Each call to stream() plays the next scripted turn: either a text reply or one
or more tool calls. It also records the tool results it was sent back, so
tests can check what the tools returned to the model.
"""
from __future__ import annotations

import json
import uuid

from strands.models.model import Model


class ScriptedModel(Model):
    def __init__(self, turns):
        self.turns = list(turns)
        self.seen_messages = []
        self.config = {}

    def update_config(self, **cfg):
        self.config.update(cfg)

    def get_config(self):
        return self.config

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.seen_messages.append(messages)
        if not self.turns:
            raise RuntimeError("ScriptedModel ran out of turns")
        turn = self.turns.pop(0)
        if callable(turn):
            turn = turn(messages)
        yield {"messageStart": {"role": "assistant"}}
        if isinstance(turn, str):
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": turn}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
            return
        for name, args in turn:
            tid = f"t-{uuid.uuid4().hex[:8]}"
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": tid, "name": name}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(args)}}}}
            yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "tool_use"}}


def tool_results(messages):
    """All toolResult texts in a message list."""
    out = []
    for m in messages:
        for c in m.get("content", []):
            tr = c.get("toolResult")
            if tr:
                out.extend(x.get("text", "") for x in tr.get("content", []))
    return out
