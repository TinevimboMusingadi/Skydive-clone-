import base64
import os
from time import perf_counter, sleep

import httpx

import targets

KEY = os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("COMPUTER_MODEL", "gemini-4-hydrogen")
# Speed only: hydrogen defaults to "high" thinking. "" keeps the model default.
THINKING = os.getenv("COMPUTER_THINKING", "low")


def decide(post, goal, state, threshold):
    options = {
        f"button{i}": f"Click {row[0]}" for i, row in enumerate(state["buttons"])
    }
    answers = post(
        "v1beta/decisions",
        {
            "model": "gemini-decision-1",
            "input": f"Goal: {goal}. Already selected: {state['picks']}. Visible buttons: {list(options.values())}",
            "questions": {
                "next": {
                    "type": "choice",
                    "instructions": "Choose the next click to complete the goal.",
                    "criteria": {**options, "other": "No clear next click"},
                },
                "clear": {
                    "type": "noul",
                    "instructions": "Does exactly one visible button match the next required selection?",
                },
            },
        },
    ).get("answers", {})
    choice, clear = answers.get("next", {}), answers.get("clear", {})
    code = choice.get("choice")
    scores = [
        choice.get("confidence"),
        clear.get("noul"),
        choice.get("probabilities", {}).get(code),
    ]
    if (
        choice.get("type") != "choice"
        or clear.get("type") != "noul"
        or code not in options
        or not all(type(v) in (float, int) and threshold <= v <= 1 for v in scores)
    ):
        return None
    _, x, y, w, h = state["buttons"][list(options).index(code)]
    return x + w / 2, y + h / 2


def computer(post, goal, state, png, env):
    result = post(
        "v1/interactions",
        {
            "model": MODEL,
            **({"generation_config": {"thinking_level": THINKING}} if THINKING else {}),
            "tools": [
                {
                    "type": "computer_use",
                    "environment": env,
                    "enable_prompt_injection_detection": True,
                }
            ],
            "input": [
                {
                    "type": "text",
                    "text": f"{goal}. Selected so far: {state['picks']}. The app is open. Return exactly one click on the next required option.",
                },
                {"type": "image", "mime_type": "image/png", "data": encode(png)},
            ],
        },
    )
    calls = [s for s in result.get("steps", []) if s.get("type") == "function_call"]
    if len(calls) != 1 or calls[0].get("name") != "click":
        raise ValueError("Expected a single click. Run halted.")
    call = calls[0]
    args = call["arguments"]
    for item in (result, call, args):
        if "safety_decision" in item and item["safety_decision"].get(
            "decision"
        ) not in ("regular", "allowed"):
            raise ValueError("Safety review required. Run halted.")
    x, y = args["x"], args["y"]
    if not all(type(v) in (int, float) and 0 <= v <= 1000 for v in (x, y)):
        raise ValueError("Invalid coordinates.")
    return int(x * targets.WIDTH / 1000), int(y * targets.HEIGHT / 1000)


def encode(png):
    return base64.b64encode(png).decode()


def run(env, task, mode, threshold, emit, cancelled=lambda: False, fixture=None):
    goal = "Select " + ", then ".join(task)
    with (
        getattr(targets, env)() as (observe, click),
        httpx.Client(timeout=25) as client,
    ):

        def request(endpoint, payload):
            if fixture:
                return fixture(endpoint, payload)
            response = client.post(
                "https://generativelanguage.googleapis.com/" + endpoint,
                json=payload,
                headers={"x-goog-api-key": KEY},
            )
            if not response.is_success:
                raise ValueError(
                    f"{endpoint} returned HTTP {response.status_code}. Check model access and quota."
                )
            return response.json()

        elapsed = 0
        for i, wanted in enumerate(task):
            if cancelled():
                return
            start = perf_counter()
            if i == 0:
                state, png = observe()
            point = None
            route = "Computer Use"
            fallback = None
            if not KEY and not fixture:
                route = "Scripted"
                sleep(0.45)
                _, x, y, w, h = next(b for b in state["buttons"] if b[0] == wanted)
                point = x + w / 2, y + h / 2
            elif mode == "Hybrid":
                route = "Decisions"
                try:
                    point = decide(request, goal, state, threshold)
                    if not point:
                        fallback = "Uncertain"
                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    httpx.HTTPError,
                ) as err:
                    fallback = (
                        str(err)
                        if type(err) == ValueError
                        else "Decision request failed"
                    )
            if point is None:
                if cancelled():
                    return
                route = "Computer Use"
                point = computer(request, goal, state, png, env)
            x, y = point
            if not any(
                l <= x < l + w and t <= y < t + h for _, l, t, w, h in state["buttons"]
            ):
                raise ValueError("Click outside visible options. Run halted.")
            if cancelled():
                return
            click(x, y)
            state, png = observe()
            ms = (perf_counter() - start) * 1000
            elapsed += ms
            ok = state["picks"] == task[: i + 1]
            emit(
                {
                    "route": route,
                    "fallback": fallback,
                    "ms": round(ms, 1),
                    "total": round(elapsed, 1),
                    "ok": ok,
                    "selected": state["picks"][-1]
                    if len(state["picks"]) > i
                    else "Miss",
                    "image": encode(png),
                    "done": not ok or i == 2,
                }
            )
            if not ok:
                return
