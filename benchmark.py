"""Run matched Gemini trials. Each pair takes up to nine API calls."""

import argparse
import json
import math
import sys
from statistics import median

import httpx

import runner
import targets


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", choices=["browser", "desktop"], default="browser")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--threshold", type=float, default=0.90)
    args = parser.parse_args()
    if not runner.KEY:
        parser.error("Set GEMINI_API_KEY for live measurements.")
    if not 0.5 <= args.threshold <= 0.99 or args.repeat < 1:
        parser.error("Invalid repeat count or threshold")
    modes = ["Computer Use", "Hybrid"]
    times = {mode: [] for mode in modes}
    for trial in range(args.repeat * len(targets.TASKS)):
        task = targets.TASKS[trial % len(targets.TASKS)]
        for mode in modes[:: (-1 if trial % 2 else 1)]:
            steps = []
            record = {
                "env": args.env,
                "task": task,
                "trial": trial,
                "mode": mode,
                "threshold": args.threshold,
                "model": runner.MODEL,
                "steps": steps,
                "success": False,
            }

            def collect(step, steps=steps):
                step.pop("image")
                steps.append(step)

            try:
                runner.run(args.env, task, mode, args.threshold, collect)
                if steps[-1]["ok"] and steps[-1]["done"]:
                    record["success"] = True
                    times[mode].append(steps[-1]["total"])
            except (ValueError, httpx.HTTPError, KeyError, TypeError) as error:
                record["error"] = str(error)
            print(json.dumps(record), flush=True)
    for mode, values in times.items():
        values.sort()
        print(
            mode,
            len(values),
            "/",
            args.repeat * len(targets.TASKS),
            "successful",
            f"median {median(values):.1f} ms, p95 {values[math.ceil(0.95 * len(values)) - 1]} ms"
            if values
            else "",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
