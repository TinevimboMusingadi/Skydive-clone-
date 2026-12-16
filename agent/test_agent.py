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

    def test_action_aliases_and_optional_scroll_coords(self):
        replies = [
            {"id": "i1", "steps": [
                call("click_at", "c1", x=200, y=400),
                call("scroll_document", "c2", direction="down"),
                call("key_combination", "c3", keys="ctrl+l"),
                call("type_text_at", "c4", x=300, y=100, text="hello", clear_before_typing=True),
            ]},
            {"id": "i2", "steps": []},
        ]
        agent, screen, _, _ = self.make(replies)
        agent.run("alias test")
        self.assertEqual(screen.done, [
            ("click", {"x": 200, "y": 200}),
            ("scroll", {"x": 500, "y": 250}),
            ("hotkey", {}),
            ("type", {"x": 300, "y": 50}),
        ])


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

    def test_one_shot_decisions_finishes_in_single_call(self):
        screen, posts, events = FakeScreen(), [], []

        def decide_post(endpoint, payload):
            posts.append(endpoint)
            return {"answers": {
                "next": {"type": "choice", "choice": "button0", "confidence": 0.96,
                         "probabilities": {"button0": 0.96}},
                "clear": {"type": "noul", "noul": 0.98},
                "final": {"type": "noul", "noul": 0.95},
            }}

        agent = Agent("k", screen, events.append,
                      labels=lambda mon: [["Taskbar: Chrome", 100, 1030, 48, 48]],
                      decide_post=decide_post)
        agent.run("Open Chrome on the taskbar")
        self.assertEqual(len(posts), 1)
        self.assertEqual(screen.done, [("click", {"x": 124, "y": 1054})])
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["turns"], 0)

    def test_decisions_instant_desktop_shortcut(self):
        screen, posts, events = FakeScreen(), [], []

        def decide_post(endpoint, payload):
            posts.append(endpoint)
            return {"answers": {
                "next": {"type": "choice", "choice": "new_tab", "confidence": 0.95,
                         "probabilities": {"new_tab": 0.95}},
                "clear": {"type": "noul", "noul": 0.97},
                "final": {"type": "noul", "noul": 0.96},
            }}

        agent = Agent("k", screen, events.append,
                      labels=lambda mon: [["Home", 10, 10, 80, 30]],
                      decide_post=decide_post)
        agent.run("Open a new tab")
        self.assertEqual(len(posts), 1)
        self.assertEqual(screen.done, [("hotkey", {})])
        self.assertEqual(events[-1]["type"], "done")

    def test_overlay_decisions_fast_path_skips_screenshots(self):
        screen, events = FakeScreen(), []

        def decide_post(endpoint, payload):
            return {"answers": {
                "target": {"type": "choice", "choice": "button0", "confidence": 0.96,
                           "probabilities": {"button0": 0.96}},
                "clear": {"type": "noul", "noul": 0.97},
            }}

        agent = Agent("k", screen, events.append,
                      labels=lambda mon: [["Taskbar: Chrome", 200, 940, 48, 48]],
                      decide_post=decide_post,
                      gen_post=lambda ep, p: self.fail("should not use vision"))
        agent.run("Circle Chrome on the taskbar in gold")
        draw = [e for e in events if e.get("type") == "overlay"]
        self.assertEqual(len(draw), 1)
        self.assertEqual(draw[0]["op"], "draw")
        self.assertEqual(draw[0]["route"], "Decisions")
        self.assertEqual(draw[0]["shapes"][0]["color"], "gold")
        self.assertEqual(draw[0]["shapes"][0]["x"], 224)

    def test_overlay_vision_scales_shapes_and_clear_works(self):
        import json
        screen, events = FakeScreen(), []

        def gen_post(endpoint, payload):
            body = json.dumps({
                "reply": "Circled the cabin.",
                "clear": False,
                "shapes": [
                    {"kind": "circle", "x": 500, "y": 500, "rx": 100, "ry": 80, "color": "mint"},
                    {"kind": "label", "text": "CABIN", "x": 300, "y": 250, "tx": 500, "ty": 450, "color": "mint"},
                ],
            })
            return {"candidates": [{"content": {"parts": [{"text": body}]}}]}

        agent = Agent("k", screen, events.append, gen_post=gen_post)
        reply = agent.run("Circle the cabin")
        self.assertEqual(reply, "Circled the cabin.")
        draw = [e for e in events if e.get("type") == "overlay"]
        self.assertEqual(len(draw), 1)
        self.assertEqual(draw[0]["shapes"][0]["x"], 500)
        self.assertEqual(draw[0]["shapes"][1]["text"], "CABIN")

        events.clear()
        agent.run("clear overlay")
        self.assertTrue(any(e.get("type") == "overlay" and e.get("op") == "clear" for e in events))


class SpeculativeStart(TestCase):
    def test_first_turn_is_reused_when_decisions_clicks_nothing(self):
        screen, events, bodies = FakeScreen(), [], []

        def post(body):
            bodies.append(body)
            return {"id": "i1", "steps": []}

        agent = Agent("k", screen, events.append, post=post, speculate=True,
                      labels=lambda mon: [], decide_post=lambda e, p: self.fail("no labels"))
        agent.run("do something visual")
        self.assertEqual(len(bodies), 1)  # the raced request was used, not repeated
        self.assertEqual(events[-1]["type"], "done")


class StuckDetection(TestCase):
    def test_unchanged_screen_is_reported_then_stops(self):
        screen, events, bodies = FakeScreen(), [], []  # FakeScreen always returns the same image

        def post(body):
            bodies.append(body)
            return {"id": f"i{len(bodies)}", "steps": [call("scroll", f"c{len(bodies)}", x=1, y=1, direction="down")]}

        agent = Agent("k", screen, events.append, post=post)
        with self.assertRaisesRegex(ValueError, "Stuck"):
            agent.run("scroll to the comments")
        first_result = bodies[1]["input"][0]["result"][0]["text"]
        self.assertIn('"screen_changed": false', first_result)
        self.assertLessEqual(len(bodies), 5)


class ActionErrors(TestCase):
    def test_failed_action_is_reported_to_the_model_not_fatal(self):
        screen, events, bodies = FakeScreen(), [], []

        def do(name, args, px):
            raise ValueError("Unknown key 'Hyper_Q'")
        screen.do = do
        replies = [{"id": "i1", "steps": [call("press_key", "c1", key="Hyper_Q")]}, {"id": "i2", "steps": []}]
        agent = Agent("k", screen, events.append, post=lambda b: (bodies.append(b), replies.pop(0))[1])
        agent.run("press a weird key")
        self.assertIn("Unknown key", bodies[1]["input"][0]["result"][0]["text"])
        self.assertEqual(events[-1]["type"], "done")


class CompoundOpen(TestCase):
    def test_open_then_task_opens_instantly_and_sends_only_the_rest(self):
        screen, events, bodies = FakeScreen(), [], []
        screen._open_app = lambda name: None
        replies = [{"id": "i1", "steps": []}]
        agent = Agent("k", screen, events.append, post=lambda b: (bodies.append(b), replies.pop(0))[1])
        import core
        core.time.sleep, real = (lambda s: None), core.time.sleep
        try:
            agent.run("Open the calculator and work out 128 times 46.")
        finally:
            core.time.sleep = real
        self.assertEqual(screen.done[0][0], "open_app")
        sent = bodies[0]["input"][0]["text"]
        self.assertTrue(sent.startswith("Opened calculator."), sent)
        self.assertIn("Task: work out 128 times 46", sent)


class LaunchIsolation(TestCase):
    def test_launched_apps_do_not_inherit_the_agent_stdin(self):
        # An inherited stdin pipe made text editors read Electron's command stream and never open.
        src = (Path(__file__).resolve().parent / "desktop.py").read_text()
        for line in src.splitlines():
            if "subprocess.Popen(" in line:
                self.assertIn("stdin=subprocess.DEVNULL", line, line)


class RepeatedVoiceCall(TestCase):
    def test_same_goal_right_after_it_finished_is_not_run_again(self):
        import relay_agent
        runner = relay_agent.Runner.__new__(relay_agent.Runner)
        runner.thread, runner.last = None, ("open the text editor", relay_agent.time.time(), "Opened text editor.")
        launched, replies = [], []
        runner._launch = lambda *a, **k: launched.append(a)
        runner.run("Open the text editor.", done=replies.append)
        self.assertEqual((launched, replies), ([], ["Opened text editor."]))


class BrowserPrefix(TestCase):
    def test_open_a_browser_and_search_site_uses_the_instant_route(self):
        screen, events = FakeScreen(), []
        screen._open_app = lambda name: None
        agent = Agent("k", screen, events.append, post=lambda b: self.fail("no model call expected"))
        text = agent.run("Open a web browser and search Wikipedia for Linux.")
        self.assertEqual([name for name, _ in screen.done], ["navigate"])
        self.assertTrue(text.startswith("Searched Wikipedia for linux"), text)


class DefaultAppName(TestCase):
    def test_default_text_editor_opens_instantly(self):
        screen, events = FakeScreen(), []
        opened = []
        screen._open_app = opened.append
        screen.do = lambda name, args, px: opened.append(args.get("app_name"))
        agent = Agent("k", screen, events.append, post=lambda b: self.fail("no model call expected"))
        self.assertEqual(agent.run("Open the default text editor."), "Opened text editor.")
        self.assertEqual(opened, ["text editor"])


class BrowserSuffix(TestCase):
    def test_open_site_in_the_web_browser_is_instant(self):
        screen, events = FakeScreen(), []
        screen._open_app = lambda name: None
        agent = Agent("k", screen, events.append, post=lambda b: self.fail("no model call expected"))
        self.assertEqual(agent.run("Open websudoku.com in the web browser."), "Opened websudoku.com.")
