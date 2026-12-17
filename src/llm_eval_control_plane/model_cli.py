"""Opt-in live model evaluation against an OpenAI-compatible chat API."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from llm_eval_control_plane.adapters import (
    BuiltInEvaluatorKind,
    DatasetImportError,
    FilesystemRunRepository,
    RunStoreError,
    build_evaluators,
    read_dataset_jsonl,
)
from llm_eval_control_plane.adapters.model_judge import ModelJudgeEvaluator
from llm_eval_control_plane.adapters.openai_compatible import (
    MAX_MESSAGE_CHARS,
    MAX_OUTPUT_TOKENS,
    MAX_TIMEOUT_SECONDS,
    ModelOutputFormat,
    OpenAICompatibleTarget,
)
from llm_eval_control_plane.application import (
    EvaluatorPort,
    InProcessRunner,
    RunnerConfigurationError,
)
from llm_eval_control_plane.cli_support import print_json, run_summary
from llm_eval_control_plane.domain import (
    MAX_RUN_CONCURRENCY,
    ExecutionMode,
    RunStatus,
)

app = typer.Typer(
    help=(
        "Evaluate a real model through an OpenAI-compatible chat API. "
        "Every case input is sent to the provider you name."
    ),
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)

_DEFAULT_SCORERS = (
    BuiltInEvaluatorKind.EXACT_MATCH,
    BuiltInEvaluatorKind.JSON_SCHEMA,
    BuiltInEvaluatorKind.NUMERIC_TOLERANCE,
    BuiltInEvaluatorKind.REFUSAL,
    BuiltInEvaluatorKind.LATENCY,
    BuiltInEvaluatorKind.USAGE,
)
# UTF-8 needs at most four bytes per character.
_MAX_PROMPT_FILE_BYTES = MAX_MESSAGE_CHARS * 4


@app.command("run")
def run_model_evaluation(
    dataset: Annotated[
        Path,
        typer.Argument(
            exists=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="Strict JSONL dataset whose inputs are prompts or conversations.",
        ),
    ],
    run_id: Annotated[
        str,
        typer.Option("--run-id", help="Unique immutable run identifier."),
    ],
    base_url: Annotated[
        str,
        typer.Option(
            "--base-url",
            help="API base URL ending before /chat/completions, e.g. .../v1.",
        ),
    ],
    model: Annotated[
        str,
        typer.Option(
            "--model",
            help="Model name to request; prefer a dated snapshot so it stays fixed.",
        ),
    ],
    allow_live: Annotated[
        bool,
        typer.Option(
            "--allow-live",
            help="Required: permit sending every case input to the provider.",
        ),
    ] = False,
    api_key_env: Annotated[
        str | None,
        typer.Option(
            "--api-key-env",
            help="Environment-variable name holding the API key; omit for no key.",
        ),
    ] = None,
    system_prompt_file: Annotated[
        Path | None,
        typer.Option(
            "--system-prompt-file",
            exists=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="UTF-8 system prompt; its exact text is part of the target digest.",
        ),
    ] = None,
    temperature: Annotated[
        float,
        typer.Option("--temperature", min=0.0, max=2.0),
    ] = 0.0,
    max_output_tokens: Annotated[
        int,
        typer.Option("--max-output-tokens", min=1, max=MAX_OUTPUT_TOKENS),
    ] = 1_024,
    seed: Annotated[
        int | None,
        typer.Option("--seed", min=0, help="Sampling seed, where supported."),
    ] = None,
    output_format: Annotated[
        ModelOutputFormat,
        typer.Option(
            "--output-format",
            help="Store the reply as text, or parse it as JSON where it parses.",
        ),
    ] = ModelOutputFormat.TEXT,
    concurrency: Annotated[
        int,
        typer.Option(
            "--concurrency",
            min=1,
            max=MAX_RUN_CONCURRENCY,
            help="Cases sent at once; recorded with the run.",
        ),
    ] = 1,
    timeout_seconds: Annotated[
        float,
        typer.Option("--timeout-seconds", min=0.001, max=MAX_TIMEOUT_SECONDS),
    ] = 60.0,
    allow_insecure_loopback: Annotated[
        bool,
        typer.Option(
            "--allow-insecure-loopback",
            help="Permit plain HTTP only for a local server such as Ollama.",
        ),
    ] = False,
    scorers: Annotated[
        list[BuiltInEvaluatorKind] | None,
        typer.Option(
            "--scorer",
            help="Built-in scorer to run; repeat the option to select several.",
        ),
    ] = None,
    judge_rubric_file: Annotated[
        Path | None,
        typer.Option(
            "--judge-rubric-file",
            exists=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="Grade each reply with a model judge using this UTF-8 rubric.",
        ),
    ] = None,
    judge_model: Annotated[
        str | None,
        typer.Option("--judge-model", help="Judge model; required with a rubric."),
    ] = None,
    judge_base_url: Annotated[
        str | None,
        typer.Option(
            "--judge-base-url", help="Judge API base URL; defaults to --base-url."
        ),
    ] = None,
    judge_api_key_env: Annotated[
        str | None,
        typer.Option(
            "--judge-api-key-env",
            help="Judge API key variable; defaults to --api-key-env.",
        ),
    ] = None,
    judge_metric: Annotated[
        str,
        typer.Option("--judge-metric", help="Metric name for judge scores."),
    ] = "judge.score",
    judge_name: Annotated[
        str,
        typer.Option("--judge-name", help="Stable logical judge evaluator name."),
    ] = "judge/rubric",
    judge_revision: Annotated[
        int,
        typer.Option("--judge-revision", min=1),
    ] = 1,
    dataset_name: Annotated[
        str,
        typer.Option("--dataset-name", help="Stable logical dataset name."),
    ] = "model-eval",
    dataset_revision: Annotated[
        int,
        typer.Option("--dataset-revision", min=1),
    ] = 1,
    target_name: Annotated[
        str,
        typer.Option("--target-name", help="Stable logical target name."),
    ] = "model/release",
    target_revision: Annotated[
        int,
        typer.Option("--target-revision", min=1),
    ] = 1,
    store: Annotated[
        Path,
        typer.Option(
            "--store",
            file_okay=False,
            help="Local artifact root; stored evidence contains model replies.",
        ),
    ] = Path(".llm-eval"),
) -> None:
    """Run one live model evaluation and persist the result."""
    if not allow_live:
        typer.echo(
            "Live model runs send every case input to the provider; "
            "pass --allow-live to proceed",
            err=True,
        )
        raise typer.Exit(code=2)
    try:
        system_prompt = (
            None
            if system_prompt_file is None
            else _read_text(system_prompt_file, "system prompt")
        )
        target = OpenAICompatibleTarget(
            base_url=base_url,
            model=model,
            api_key_env=api_key_env,
            system_prompt=system_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            seed=seed,
            output_format=output_format,
            name=target_name,
            revision=target_revision,
            timeout_seconds=timeout_seconds,
            allow_insecure_loopback=allow_insecure_loopback,
        )
        evaluators: tuple[EvaluatorPort, ...] = build_evaluators(
            tuple(scorers) if scorers else _DEFAULT_SCORERS
        )
        if judge_rubric_file is not None:
            if judge_model is None:
                raise ValueError("a judge rubric requires --judge-model")
            evaluators = (
                *evaluators,
                ModelJudgeEvaluator(
                    base_url=judge_base_url or base_url,
                    model=judge_model,
                    rubric=_read_text(judge_rubric_file, "judge rubric"),
                    metric=judge_metric,
                    api_key_env=judge_api_key_env or api_key_env,
                    name=judge_name,
                    revision=judge_revision,
                    timeout_seconds=timeout_seconds,
                    allow_insecure_loopback=allow_insecure_loopback,
                ),
            )
        elif judge_model is not None or judge_base_url is not None:
            raise ValueError("judge options require --judge-rubric-file")
        dataset_version = read_dataset_jsonl(
            dataset,
            name=dataset_name,
            revision=dataset_revision,
        )
        target.preflight_dataset(dataset_version)
        result = asyncio.run(
            InProcessRunner().run(
                run_id=run_id,
                dataset=dataset_version,
                target=target,
                evaluators=evaluators,
                execution_mode=ExecutionMode.LIVE,
                max_concurrency=concurrency,
            )
        )
        FilesystemRunRepository(store).save(result)
    except DatasetImportError as error:
        location = "" if error.line is None else f" at line {error.line}"
        typer.echo(f"Dataset import failed ({error.code}){location}", err=True)
        raise typer.Exit(code=2) from error
    except RunStoreError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=2) from error
    except (OSError, RunnerConfigurationError, ValidationError, ValueError) as error:
        detail = f": {error}" if _is_safe_message(error) else ""
        typer.echo(f"Model evaluation could not be completed{detail}", err=True)
        raise typer.Exit(code=2) from error

    print_json(run_summary(result))
    if result.status is RunStatus.COMPLETED_WITH_FAILURES:
        raise typer.Exit(code=1)


def _read_text(path: Path, label: str) -> str:
    raw = path.read_bytes()
    if len(raw) > _MAX_PROMPT_FILE_BYTES:
        raise ValueError(f"{label} must be 1 to 32,000 characters")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{label} must be UTF-8 text") from None


def _is_safe_message(error: Exception) -> bool:
    """Show only our own configuration messages, never provider or file text."""
    return type(error) in {ValueError, RunnerConfigurationError}
