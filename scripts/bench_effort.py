r"""Time real AI calls per model and Speed level, to choose defaults with numbers.

Uses the installed Grifo's settings and sign-in (config.json and the vault), so it spends
plan usage: models x speeds x tasks x repeats calls, plus one warm-up per model. Prints
only timings and answer lengths, never the texts or tokens. `--list-models` prints the
models the plan offers, without timing anything.

Run on Windows from a normal terminal (not one inside a packaged app such as the Claude
desktop app, which sees a private copy of %APPDATA%), with Grifo closed so both never
renew the sign-in at the same time:

    $env:PYTHONPATH = "src"
    uv run --no-project --python 3.12 --with httpx --with "pyjwt[crypto]" `
        python scripts\bench_effort.py --models <a> <b> --speeds balanced
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
import time

import httpx

from grifo.adapters.ai import chatgpt, compatible
from grifo.adapters.ai.factory import get_provider
from grifo.adapters.storage import config
from grifo.adapters.storage.vault import SecretStore
from grifo.core.ports import Provider
from grifo.core.prompts import prompt_for
from grifo.core.request import SPEEDS, CallOptions, Request

TASKS = {
    "fix (1 sentence)": Request(
        "ai_fix", "i didnt knw it wuold rain today, so i forgot my umbrela"
    ),
    "summarize (1 paragraph)": Request(
        "ai_summarize",
        "The team spent most of the quarter moving the billing service to the new cluster. "
        "The migration itself went smoothly, but two problems showed up afterwards: invoices "
        "for customers in other time zones were dated one day early, and the nightly export "
        "to the accounting system took four hours instead of forty minutes. The date bug was "
        "fixed within a week by storing every timestamp in UTC and converting only when "
        "printing. The export turned out to be slow because the new database ran without the "
        "index the old one had; adding it brought the export back to thirty-five minutes. "
        "Next quarter the team plans to retire the old cluster and move the reports service.",
    ),
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Read the command line.

    Args:
        argv: Arguments; defaults to `sys.argv[1:]`.

    Returns:
        The options: `repeats`, `speeds`, `models`, `seed` and `list_models`.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeats", type=int, default=5, help="calls per model, speed and task")
    parser.add_argument(
        "--speeds", nargs="+", default=list(SPEEDS), choices=list(SPEEDS), help="speeds to time"
    )
    parser.add_argument(
        "--models", nargs="+", default=None, help="models to time (default: the one in Settings)"
    )
    parser.add_argument("--seed", type=int, default=None, help="seed for the call order")
    parser.add_argument("--list-models", action="store_true", help="print the plan's models")
    return parser.parse_args(argv)


def time_call(provider: Provider, task: Request, options: CallOptions) -> tuple[float, int]:
    """Make one AI call and time it.

    Args:
        provider: The AI provider.
        task: The action and text.
        options: Model and effort.

    Returns:
        Seconds taken and the length of the answer.
    """
    prompt = prompt_for(task)
    assert prompt is not None
    start = time.perf_counter()
    answer = provider.complete(prompt, options)
    return time.perf_counter() - start, len(answer)


Key = tuple[str, str, str]  # (task, model, speed)


def summarize(
    samples: dict[Key, list[tuple[float, int]]], models: list[str], speeds: list[str]
) -> str:
    """Format the timings as a table.

    Args:
        samples: Seconds and answer length of every successful call, by (task, model, speed).
        models: Models in display order.
        speeds: Speeds in display order.

    Returns:
        One row per task, model and speed with the median, minimum and maximum time and
        the median answer length.
    """
    width = max(len(m) for m in [*models, "model"]) + 2
    lines = [
        f"{'task':<26}{'model':<{width}}{'effort':<8}{'n':>3}"
        f"{'median':>9}{'min':>8}{'max':>8}{'chars':>7}"
    ]
    for task in TASKS:
        for model in models:
            for speed in speeds:
                values = samples.get((task, model, speed), [])
                effort = SPEEDS[speed] or "-"
                prefix = f"{task:<26}{model:<{width}}{effort:<8}{len(values):>3}"
                if not values:
                    lines.append(f"{prefix}{'failed':>9}")
                    continue
                times = [t for t, _ in values]
                chars = statistics.median(c for _, c in values)
                lines.append(
                    f"{prefix}{statistics.median(times):>8.2f}s{min(times):>7.2f}s"
                    f"{max(times):>7.2f}s{chars:>7.0f}"
                )
    return "\n".join(lines)


def _rejected(model: str) -> bool:
    """Tell whether the model already rejected the reasoning effort in this run.

    Args:
        model: Model name.

    Returns:
        `True` when the effort is no longer sent to that model.
    """
    return chatgpt._NO_EFFORT.rejects(model) or compatible._NO_EFFORT.rejects(model)


def run(
    provider: Provider, models: list[str], speeds: list[str], repeats: int, seed: int | None
) -> str:
    """Time every model, speed and task, shuffled so no combination always runs first.

    Args:
        provider: The AI provider.
        models: Models to time.
        speeds: Speeds to time.
        repeats: Calls per model, speed and task.
        seed: Seed for the order, or `None` for a random one.

    Returns:
        The results table.
    """
    plan = [(t, m, s) for t in TASKS for m in models for s in speeds for _ in range(repeats)]
    random.Random(seed).shuffle(plan)
    for model in models:
        print(f"warm-up call ({model})…", flush=True)
        try:
            time_call(provider, TASKS["fix (1 sentence)"], CallOptions(model, None))
        except Exception as exc:  # noqa: BLE001 (reported; its calls will fail too)
            print(f"  {model}: failed ({type(exc).__name__}: {exc})")
    samples: dict[Key, list[tuple[float, int]]] = {}
    for i, (task, model, speed) in enumerate(plan, 1):
        options = CallOptions(model, SPEEDS[speed])
        label = f"[{i}/{len(plan)}] {model} {speed:<9} {task}"
        try:
            seconds, length = time_call(provider, TASKS[task], options)
        except Exception as exc:  # noqa: BLE001 (a failed call is reported, not fatal)
            print(f"{label}: failed ({type(exc).__name__}: {exc})", flush=True)
            continue
        samples.setdefault((task, model, speed), []).append((seconds, length))
        sent = "effort sent" if options.effort and not _rejected(model) else "no effort"
        print(f"{label}: {seconds:.2f}s, {length} chars, {sent}", flush=True)
    return summarize(samples, models, speeds)


def main(argv: list[str] | None = None) -> int:
    """Run the benchmark with the installed Grifo's settings.

    Args:
        argv: Command-line arguments.

    Returns:
        The exit code: 0, or 1 when the AI is not ready.
    """
    args = parse_args(argv)
    settings = config.load()
    store = SecretStore()
    with httpx.Client() as client:
        provider = get_provider(settings, store, client)
        try:
            provider.check_ready()
        except Exception as exc:  # noqa: BLE001
            print(f"The AI is not ready: {exc}")
            return 1
        if args.list_models:
            for slug, name in provider.list_models():
                print(f"{slug}  ({name})")
            return 0
        default = settings.chatgpt_model if settings.ai_provider == "chatgpt" else settings.ai_model
        models = args.models or [default]
        print(f"provider: {provider.name} · models: {', '.join(models)} · repeats: {args.repeats}")
        table = run(provider, models, args.speeds, args.repeats, args.seed)
    print()
    print(table)
    for model in models:
        if _rejected(model):
            print(f"Note: {model} rejected the reasoning effort, so it ran without it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
