from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import patch

import runner
import targets


@contextmanager
def app():
    picks = []

    def observe():
        options = targets.STAGES[len(picks)][1] if len(picks) < 3 else []
        return {
            "picks": picks.copy(),
            "buttons": [[name, i * 320, 0, 320, 560] for i, name in enumerate(options)],
        }, b"image"

    def click(x, y):
        picks.append(targets.STAGES[len(picks)][1][int(x // 320)])

    yield observe, click


def decision(i, score):
    name = f"button{i}"
    return {
        "answers": {
            "next": {
                "type": "choice",
                "choice": name,
                "confidence": score,
                "probabilities": {name: score},
            },
            "clear": {"type": "noul", "noul": 0.99},
        }
    }


def action(x):
    return {
        "steps": [
            {"type": "function_call", "name": "click", "arguments": {"x": x, "y": 500}}
        ]
    }


class Tests(TestCase):
    def simulate(self, replies, mode="Hybrid"):
        calls = []
        events = []

        def fixture(path, payload):
            calls.append(path)
            return replies.pop(0)

        with patch.object(targets, "browser", app):
            runner.run(
                "browser", targets.TASKS[0], mode, 0.9, events.append, fixture=fixture
            )
        return calls, events

    def test_fallback(self):
        calls, events = self.simulate(
            [decision(2, 0.97), decision(2, 0.51), action(500), decision(0, 0.98)]
        )
        self.assertEqual(len(calls), 4)
        self.assertEqual(events[1]["fallback"], "Uncertain")
        self.assertTrue(events[-1]["done"] and events[-1]["ok"])

    def test_baseline(self):
        calls, events = self.simulate(
            [action(800), action(500), action(100)], "Computer Use"
        )
        self.assertEqual(calls, ["v1/interactions"] * 3)
        self.assertTrue(events[-1]["ok"])

    def test_mismatch(self):
        _, events = self.simulate([decision(0, 0.99)])
        self.assertFalse(events[0]["ok"])

    def test_confirmation(self):
        reply = action(800)
        reply["steps"][0]["arguments"]["safety_decision"] = {
            "decision": "require_confirmation"
        }
        with self.assertRaisesRegex(ValueError, "Safety"):
            self.simulate([reply], "Computer Use")

    def test_bounds(self):
        with self.assertRaisesRegex(ValueError, "coordinates"):
            self.simulate([action(-10)], "Computer Use")
