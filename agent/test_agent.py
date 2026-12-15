import sys
import threading
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import Agent, Stopped, scale  # noqa: E402


class FakeScreen:
    def __init__(self):
        self.done = []

    def size(self):
        return 1000, 500

    def capture(self):
        return b"jpeg"

    def do(self, name, args, px):
        self.done.append((name, px))


def call(name, cid, **args):
    return {"type": "function_call", "name": name, "id": cid, "arguments": args}


class AgentTests(TestCase):
    def make(self, replies, **kw):
        bodies, events = [], []

        def post(body):
            bodies.append(body)
            return replies.pop(0)

        screen = FakeScreen()
        agent = Agent("k", screen, events.append, post=post, **kw)
        return agent, screen, bodies, events

    def test_multi_action_turn_and_continuation(self):
        replies = [
            {"id": "i1", "steps": [call("click", "c1", x=500, y=500),
                                   call("type", "c2", text="hi", press_enter=True)]},
            {"id": "i2", "steps": [{"type": "model_output", "content": [{"type": "text", "text": "Done!"}]}]},
        ]
        agent, screen, bodies, events = self.make(replies)
        self.assertEqual(agent.run("goal"), "Done!")
        self.assertEqual(screen.done, [("click", {"x": 500, "y": 250}), ("type", {})])
        second = bodies[1]
        self.assertEqual(second["previous_interaction_id"], "i1")
        self.assertEqual([r["call_id"] for r in second["input"]], ["c1", "c2"])
        # one screenshot, attached to the last result only
        self.assertEqual([len(r["result"]) for r in second["input"]], [1, 2])
        self.assertEqual(bodies[0]["generation_config"]["thinking_level"], "minimal")
        self.assertEqual(events[-1]["type"], "done")

    def test_stop_between_actions(self):
        stop = threading.Event()
        replies = [{"id": "i1", "steps": [call("click", "c1", x=1, y=1), call("click", "c2", x=2, y=2)]}]
        agent, screen, _, _ = self.make(replies)
        agent.stopped = stop.is_set
        original = screen.do
        screen.do = lambda *a: (original(*a), stop.set())
        with self.assertRaises(Stopped):
            agent.run("goal")
        self.assertEqual(len(screen.done), 1)

    def test_safety_confirmation_declined_stops(self):
        replies = [{"id": "i1", "steps": [call("click", "c1", x=1, y=1,
                                                safety_decision={"decision": "require_confirmation"})]}]
        agent, screen, _, _ = self.make(replies, confirm=lambda text: False)
        with self.assertRaises(Stopped):
            agent.run("pay")
        self.assertEqual(screen.done, [])

    def test_safety_confirmation_accepted_is_acknowledged(self):
        replies = [
            {"id": "i1", "steps": [call("click", "c1", x=1, y=1,
                                        safety_decision={"decision": "require_confirmation"})]},
            {"id": "i2", "steps": []},
        ]
        agent, _, bodies, _ = self.make(replies, confirm=lambda text: True)
        agent.run("pay")
        self.assertIn("safety_acknowledgement", bodies[1]["input"][0]["result"][0]["text"])

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            scale(1200, 100)
        agent, _, _, _ = self.make([{"id": "i", "steps": [call("format_disk", "c")]}])
        with self.assertRaises(ValueError):
            agent.run("x")
