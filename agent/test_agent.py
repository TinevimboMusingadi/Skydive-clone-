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


class DecisionsFastPath(TestCase):
    """Codex's decide() on accessibility labels, with Computer Use as fallback."""

    STAGES = [["Orbit", "Bloom", "Tide"], ["Serif", "Mono", "Sans"], ["Square", "Portrait", "Landscape"]]

    def run_with(self, choices, done_yes, cu_replies):
        picks, posts, events = [], [], []
        screen = FakeScreen()

        def labels(mon):
            if len(picks) >= 3:
                return []
            return [[n, i * 300, 100, 280, 150] for i, n in enumerate(self.STAGES[len(picks)])]

        original = screen.do

        def do(name, args, px):
            original(name, args, px)
            if name == "click":
                picks.append(self.STAGES[len(picks)][px["x"] // 300])
        screen.do = do

        def decide_post(endpoint, payload):
            posts.append(endpoint)
            if "done" in payload["questions"]:
                return {"answers": {"done": {"type": "noul", "noul": done_yes}}}
            i, score = choices.pop(0)
            name = f"button{i}"
            return {"answers": {"next": {"type": "choice", "choice": name, "confidence": score,
                                         "probabilities": {name: score}},
                                "clear": {"type": "noul", "noul": 0.99}}}

        agent = Agent("k", screen, events.append, post=lambda body: cu_replies.pop(0),
                      labels=labels, decide_post=decide_post)
        import core
        core.time.sleep = lambda s: None
        agent.run("Select Tide, then Mono, then Square")
        return picks, posts, events

    def test_all_steps_by_decisions_then_done_without_screenshots(self):
        picks, posts, events = self.run_with([(2, .97), (1, .96), (0, .98), (0, .2)], 0.95, [])
        self.assertEqual(picks, ["Tide", "Mono", "Square"])
        self.assertTrue(all(e.get("route") == "Decisions" for e in events if e["type"] == "action"))
        self.assertEqual(events[-1]["type"], "done")

    def test_uncertain_step_falls_back_to_computer_use(self):
        cu = [{"id": "i1", "steps": [call("click", "c1", x=0, y=300)]},
              {"id": "i2", "steps": []}]
        picks, posts, events = self.run_with([(2, .97), (1, .55)], 0.1, cu)
        self.assertEqual(picks, ["Tide", "Serif"])  # first by Decisions, second by Computer Use
        routes = [e.get("route") for e in events if e["type"] == "action"]
        self.assertEqual(routes, ["Decisions", None])
