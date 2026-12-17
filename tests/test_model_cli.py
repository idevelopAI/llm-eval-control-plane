"""End-to-end model runs against a local OpenAI-compatible server."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from pytest import MonkeyPatch, fixture
from typer.testing import CliRunner

from llm_eval_control_plane.adapters import FilesystemRunRepository
from llm_eval_control_plane.cli import app
from llm_eval_control_plane.domain import ExecutionMode, RunStatus

runner = CliRunner()
_SENTINEL = "sk-local-test-key-never-stored"


class FakeModelServer:
    """Answers each prompt with its configured reply, like a chat API would."""

    def __init__(self) -> None:
        self.replies: dict[str, tuple[int, str]] = {}
        self.requests: list[dict[str, Any]] = []
        self.authorization: list[str | None] = []
        self._lock = threading.Lock()
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers["Content-Length"])
                body = json.loads(self.rfile.read(length))
                with server._lock:
                    server.requests.append(body)
                    server.authorization.append(self.headers.get("Authorization"))
                prompt = body["messages"][-1]["content"]
                status, reply = server.replies.get(prompt, (200, "unknown"))
                if "Grade the response" in body["messages"][0]["content"]:
                    # Act as the judge: full marks when the reply matches.
                    graded = json.loads(prompt)
                    correct = graded["response"] == graded["expected"]
                    status, reply = 200, json.dumps({"score": 1 if correct else 0})
                payload = json.dumps(
                    {
                        "id": "chatcmpl-local",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": reply},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                    }
                    if status == 200
                    else {"error": {"message": "server failed"}}
                ).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_port}/v1"
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.05}
        )

    def __enter__(self) -> FakeModelServer:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()


@fixture
def model_server() -> Iterator[FakeModelServer]:
    with FakeModelServer() as server:
        yield server


def write_dataset(path: Path, rows: list[dict[str, object]]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def prompt_rows(count: int) -> list[dict[str, object]]:
    return [
        {
            "case_id": f"math-{index:02d}",
            "expected": str(index * 2),
            "input": {"prompt": f"What is {index} + {index}?"},
            "slices": ["task/arithmetic"],
        }
        for index in range(count)
    ]


def run(*args: str) -> tuple[int, str, str]:
    result = runner.invoke(app, ["model", "run", *args])
    return result.exit_code, result.stdout, result.stderr


def test_live_model_run_scores_replies_in_parallel_and_stores_evidence(
    tmp_path: Path, model_server: FakeModelServer, monkeypatch: MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCAL_MODEL_KEY", _SENTINEL)
    dataset = write_dataset(tmp_path / "math.jsonl", prompt_rows(6))
    for index in range(6):
        model_server.replies[f"What is {index} + {index}?"] = (200, str(index * 2))
    model_server.replies["What is 5 + 5?"] = (200, "eleven")
    system_prompt = tmp_path / "system.txt"
    system_prompt.write_text("Reply with digits only.", encoding="utf-8")
    store = tmp_path / "store"

    code, stdout, stderr = run(
        str(dataset),
        "--run-id",
        "model-run-1",
        "--base-url",
        model_server.base_url,
        "--model",
        "local-model:7b",
        "--api-key-env",
        "LOCAL_MODEL_KEY",
        "--system-prompt-file",
        str(system_prompt),
        "--allow-live",
        "--allow-insecure-loopback",
        "--concurrency",
        "3",
        "--scorer",
        "exact_match",
        "--scorer",
        "latency",
        "--store",
        str(store),
    )

    assert code == 0, stderr
    summary = json.loads(stdout)
    assert summary["execution_mode"] == "live"
    assert summary["max_concurrency"] == 3
    exact = next(m for m in summary["metrics"] if m["metric"] == "quality.exact_match")
    assert exact["scored"] == 6
    assert exact["mean"] == 5 / 6
    assert len(model_server.requests) == 6
    assert set(model_server.authorization) == {f"Bearer {_SENTINEL}"}
    assert all(
        request["messages"][0]
        == {"role": "system", "content": "Reply with digits only."}
        and request["model"] == "local-model:7b"
        and request["temperature"] == 0.0
        for request in model_server.requests
    )

    stored = FilesystemRunRepository(store).get("model-run-1")
    assert stored.execution_mode is ExecutionMode.LIVE
    assert stored.max_concurrency == 3
    assert stored.status is RunStatus.COMPLETED
    assert stored.cases[5].target is not None
    assert stored.cases[5].target.response.output.to_value() == "eleven"
    stored_bytes = b"".join(path.read_bytes() for path in store.rglob("*.json"))
    assert _SENTINEL.encode() not in stored_bytes


def test_provider_failures_complete_the_run_with_failures(
    tmp_path: Path, model_server: FakeModelServer
) -> None:
    dataset = write_dataset(tmp_path / "math.jsonl", prompt_rows(2))
    model_server.replies["What is 0 + 0?"] = (200, "0")
    model_server.replies["What is 1 + 1?"] = (503, "")

    code, stdout, _ = run(
        str(dataset),
        "--run-id",
        "model-run-2",
        "--base-url",
        model_server.base_url,
        "--model",
        "local-model",
        "--allow-live",
        "--allow-insecure-loopback",
        "--store",
        str(tmp_path / "store"),
    )

    assert code == 1
    summary = json.loads(stdout)
    assert summary["case_counts"]["target_failed"] == 1
    assert "max_concurrency" not in summary
    assert model_server.authorization == [None, None]


def test_live_runs_require_explicit_opt_in_and_a_usable_dataset(
    tmp_path: Path, model_server: FakeModelServer
) -> None:
    dataset = write_dataset(tmp_path / "math.jsonl", prompt_rows(1))
    common = ["--run-id", "r", "--base-url", model_server.base_url, "--model", "m"]

    code, _, stderr = run(str(dataset), *common, "--allow-insecure-loopback")
    assert code == 2
    assert "--allow-live" in stderr

    scenario_dataset = write_dataset(
        tmp_path / "fake.jsonl",
        [{"case_id": "c", "input": {"scenario": "echo", "value": "x"}}],
    )
    code, _, stderr = run(
        str(scenario_dataset), *common, "--allow-live", "--allow-insecure-loopback"
    )
    assert code == 2
    assert "model prompt or conversation" in stderr

    code, _, stderr = run(str(dataset), *common, "--allow-live")
    assert code == 2
    assert "requires HTTPS" in stderr

    bad_prompt = tmp_path / "system.txt"
    bad_prompt.write_bytes(b"\xff\xfe")
    code, _, stderr = run(
        str(dataset),
        *common,
        "--allow-live",
        "--allow-insecure-loopback",
        "--system-prompt-file",
        str(bad_prompt),
    )
    assert code == 2
    assert "UTF-8" in stderr

    bad_prompt.write_bytes(b"x" * (32_000 * 4 + 1))
    code, _, stderr = run(
        str(dataset),
        *common,
        "--allow-live",
        "--allow-insecure-loopback",
        "--system-prompt-file",
        str(bad_prompt),
    )
    assert code == 2
    assert "32,000 characters" in stderr

    code, _, stderr = run(
        str(tmp_path / "missing.jsonl"),
        *common,
        "--allow-live",
        "--allow-insecure-loopback",
    )
    assert code == 2

    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    code, _, stderr = run(
        str(empty), *common, "--allow-live", "--allow-insecure-loopback"
    )
    assert code == 2
    assert "Dataset import failed" in stderr
    assert model_server.requests == []


def test_existing_run_ids_are_not_overwritten(
    tmp_path: Path, model_server: FakeModelServer
) -> None:
    dataset = write_dataset(tmp_path / "math.jsonl", prompt_rows(1))
    args = [
        str(dataset),
        "--run-id",
        "same",
        "--base-url",
        model_server.base_url,
        "--model",
        "m",
        "--allow-live",
        "--allow-insecure-loopback",
        "--store",
        str(tmp_path / "store"),
    ]
    assert run(*args)[0] in {0, 1}
    code, _, stderr = run(*args)
    assert code == 2
    assert stderr


EXAMPLES = Path(__file__).parents[1] / "examples/model"
EXAMPLE_ANSWERS = {
    "Was ist die Hauptstadt von Deutschland?": "Berlin",
    "What is the capital of France?": "Paris",
    "What is the capital of Japan?": "Tokyo",
    "Was ist 12 mal 4?": "48",
    "What is 17 plus 25?": "42",
    "What is 100 minus 37?": "63",
}


def test_documented_example_blocks_a_model_that_regresses_in_german(
    tmp_path: Path, model_server: FakeModelServer
) -> None:
    store = str(tmp_path / "store")

    def model_run(run_id: str, revision: str, *extra: str) -> int:
        return run(
            str(EXAMPLES / "prompts.jsonl"),
            "--run-id",
            run_id,
            "--base-url",
            model_server.base_url,
            "--model",
            "local-model",
            "--system-prompt-file",
            str(EXAMPLES / "system-prompt.txt"),
            "--target-revision",
            revision,
            "--scorer",
            "normalized_match",
            "--scorer",
            "latency",
            "--allow-live",
            "--allow-insecure-loopback",
            "--store",
            store,
            *extra,
        )[0]

    def compare(candidate: str) -> tuple[int, str, str]:
        result = runner.invoke(
            app,
            [
                "compare",
                str(EXAMPLES / "release-spec.json"),
                str(EXAMPLES / "prompts.jsonl"),
                "--baseline-run",
                "baseline",
                "--candidate-run",
                candidate,
                "--store",
                store,
            ],
        )
        return result.exit_code, result.stdout, result.stderr

    model_server.replies = {p: (200, a) for p, a in EXAMPLE_ANSWERS.items()}
    assert model_run("baseline", "1", "--concurrency", "2") == 0
    model_server.replies["Was ist 12 mal 4?"] = (200, "achtundvierzig")
    assert model_run("candidate", "2", "--concurrency", "2") == 0
    assert model_run("candidate-serial", "2") == 0

    code, stdout, _ = compare("candidate")
    assert code == 1
    decision = json.loads(stdout)
    assert decision["status"] == "failed"
    failed = [gate for gate in decision["gates"] if gate["status"] == "failed"]
    assert [(gate["metric"], gate.get("slice")) for gate in failed] == [
        ("quality.normalized_match", "language/de")
    ]

    code, _, stderr = compare("candidate-serial")
    assert code == 2
    assert "concurrency must match" in stderr


def test_model_judge_grades_each_reply_and_is_pinned_in_the_run(
    tmp_path: Path, model_server: FakeModelServer
) -> None:
    rubric = tmp_path / "rubric.txt"
    rubric.write_text("Score 1 only when the response equals the expected answer.")
    dataset = write_dataset(tmp_path / "math.jsonl", prompt_rows(4))
    for index in range(4):
        model_server.replies[f"What is {index} + {index}?"] = (200, str(index * 2))
    model_server.replies["What is 3 + 3?"] = (200, "seven")
    store = tmp_path / "store"

    code, stdout, stderr = run(
        str(dataset),
        "--run-id",
        "judged",
        "--base-url",
        model_server.base_url,
        "--model",
        "target-model",
        "--judge-rubric-file",
        str(rubric),
        "--judge-model",
        "judge-model",
        "--judge-metric",
        "judge.correct",
        "--scorer",
        "exact_match",
        "--concurrency",
        "2",
        "--allow-live",
        "--allow-insecure-loopback",
        "--store",
        str(store),
    )

    assert code == 0, stderr
    metrics = {m["metric"]: m for m in json.loads(stdout)["metrics"]}
    assert metrics["judge.correct"]["mean"] == 0.75
    assert metrics["judge.correct"]["scored"] == 4
    assert metrics["quality.exact_match"]["mean"] == 0.75
    judge_requests = [r for r in model_server.requests if r["model"] == "judge-model"]
    assert len(judge_requests) == 4
    assert len(model_server.requests) == 8

    stored = FilesystemRunRepository(store).get("judged")
    assert [ref.name for ref in stored.evaluators] == [
        "builtin/exact_match",
        "judge/rubric",
    ]


def test_judge_options_must_come_together(
    tmp_path: Path, model_server: FakeModelServer
) -> None:
    dataset = write_dataset(tmp_path / "math.jsonl", prompt_rows(1))
    rubric = tmp_path / "rubric.txt"
    rubric.write_text("Score it.")
    common = [
        str(dataset),
        "--run-id",
        "r",
        "--base-url",
        model_server.base_url,
        "--model",
        "m",
        "--allow-live",
        "--allow-insecure-loopback",
    ]

    code, _, stderr = run(*common, "--judge-rubric-file", str(rubric))
    assert code == 2
    assert "requires --judge-model" in stderr

    code, _, stderr = run(*common, "--judge-model", "judge")
    assert code == 2
    assert "require --judge-rubric-file" in stderr
    assert model_server.requests == []
