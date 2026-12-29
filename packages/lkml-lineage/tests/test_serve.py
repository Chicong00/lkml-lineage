from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lkml_lineage.cli import main
from lkml_lineage.serve import serve

VIEW = "view: orders {\n  dimension: id {}\n  dimension: twice { sql: ${id} ;; }\n}\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "shop"
    folder.mkdir()
    (folder / "manifest.lkml").write_text('project_name: "shop"\n')
    (folder / "orders.view.lkml").write_text(VIEW)
    (folder / "shop.model.lkml").write_text('include: "*.view"\nexplore: orders {}\n')
    return folder


def message(method: str, params: dict[str, Any] | None = None, number: int | None = 1) -> bytes:
    body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if number is not None:
        body["id"] = number
    data = json.dumps(body).encode()
    return b"Content-Length: %d\r\n\r\n" % len(data) + data


def read(data: bytes) -> list[dict[str, Any]]:
    found = []
    while data:
        header, _, rest = data.partition(b"\r\n\r\n")
        size = int(header.removeprefix(b"Content-Length: "))
        found.append(json.loads(rest[:size]))
        data = rest[size:]
    return found


class Client:
    """Talks to one engine while files change in between."""

    def __init__(self) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-m", "lkml_lineage", "serve", "--stdio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def ask(self, method: str, **params: Any) -> Any:
        assert self.process.stdin and self.process.stdout
        self.process.stdin.write(message(method, params))
        self.process.stdin.flush()
        size = int(self.process.stdout.readline().removeprefix(b"Content-Length: "))
        self.process.stdout.readline()
        answer = json.loads(self.process.stdout.read(size))
        return answer.get("result", answer.get("error"))

    def tell(self, method: str) -> None:
        assert self.process.stdin
        self.process.stdin.write(message(method, number=None))
        self.process.stdin.flush()


@pytest.fixture
def client() -> Any:
    found = Client()
    yield found
    found.process.kill()
    found.process.communicate()


def run(*messages: bytes) -> list[dict[str, Any]]:
    out = io.BytesIO()
    serve(io.BytesIO(b"".join(messages)), out)
    return read(out.getvalue())


def test_initialize() -> None:
    [answer] = run(message("initialize", {"protocol": 1}))
    assert answer["id"] == 1
    assert answer["result"]["protocol"] == 1


def test_other_protocol_is_refused() -> None:
    [answer] = run(message("initialize", {"protocol": 2}))
    assert "protocol" in answer["error"]["message"]


def test_at_and_lineage(root: Path) -> None:
    file = str(root / "orders.view.lkml")
    at, lineage = run(
        message("graph/at", {"file": file, "line": 3}),
        message("graph/lineage", {"id": "model:shop.view:orders.dimension:twice", "up": 1}),
    )
    assert at["result"]["ids"] == ["model:shop.view:orders.dimension:twice"]
    nodes = {n["id"]: n for n in lineage["result"]["nodes"]}
    used = nodes["model:shop.view:orders.dimension:id"]
    assert used["uses"] and not used["used_by"]
    assert used["place"] == {"path": str((root / "orders.view.lkml").resolve()), "line": 2}
    assert lineage["result"]["explores"] == [{"id": "model:shop.explore:orders", "name": "orders"}]


def test_file_without_model_says_so(root: Path) -> None:
    (root / "sub").mkdir()
    file = root / "sub" / "alone.view.lkml"
    file.write_text("view: alone {}\n")
    [answer] = run(message("graph/at", {"file": str(file), "line": 1}))
    assert answer["result"]["ids"] == []
    assert answer["result"]["message"] == "No model includes this file"


def test_errors_do_not_stop_the_engine(root: Path) -> None:
    unknown, wrong, gone, fine = run(
        message("nope"),
        message("graph/at", {"file": 3}),
        message("graph/lineage", {"id": "model:shop"}),
        message("initialize", {"protocol": 1}),
    )
    assert unknown["error"]["code"] == -32601
    assert wrong["error"]["code"] == -32602
    assert gone["error"]["code"] == -32602
    assert "result" in fine


def test_missing_import_is_a_project_error(root: Path) -> None:
    (root / "manifest.lkml").write_text('local_dependency: { project: "other" }\n')
    (root / "shop.model.lkml").write_text('include: "//other/*.view"\n')
    [answer] = run(message("graph/at", {"file": str(root / "shop.model.lkml"), "line": 1}))
    assert answer["error"]["code"] == 1001
    assert "lkml-lineage deps" in answer["error"]["message"]


def test_shutdown_ends_and_a_closed_input_ends(root: Path) -> None:
    assert len(run(message("shutdown"), message("initialize", {"protocol": 1}))) == 1
    assert run() == []


def test_changed_file(root: Path, client: Client) -> None:
    file = root / "orders.view.lkml"
    assert client.ask("graph/at", file=str(file), line=2)["ids"][0].endswith("dimension:id")
    file.write_text(VIEW.replace("dimension: id", "dimension: key"))
    client.tell("workspace/filesChanged")
    assert client.ask("graph/at", file=str(file), line=2)["ids"][0].endswith("dimension:key")


def test_file_that_cannot_be_read_keeps_its_last_version(root: Path, client: Client) -> None:
    file = root / "orders.view.lkml"
    client.ask("graph/at", file=str(file), line=2)
    for _ in range(2):  # it stays, however often it is saved
        file.write_text("view: orders {\n  dimension: id {\n")
        client.tell("workspace/filesChanged")
        answer = client.ask("graph/at", file=str(file), line=2)
        assert answer["ids"] == ["model:shop.view:orders.dimension:id"]
        assert answer["unreadable"] == ["orders.view.lkml"]
    file.write_text(VIEW)
    client.tell("workspace/filesChanged")
    assert client.ask("graph/at", file=str(file), line=2)["unreadable"] == []


def test_imported_file_opens_at_its_real_path_and_stays_in_the_project(
    root: Path, tmp_path: Path, client: Client
) -> None:
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    (other / "base.view.lkml").write_text("view: base { dimension: id {} }\n")
    (root / "manifest.lkml").write_text('local_dependency: { project: "other" }\n')
    (root / "shop.model.lkml").write_text(
        'include: "*.view"\ninclude: "//other/*.view"\nexplore: base {}\n'
    )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "lkml_lineage",
            "deps",
            "-p",
            str(root),
            "--local",
            f"other={other}",
        ],
        check=True,
        capture_output=True,
    )
    client.ask("graph/at", file=str(root / "shop.model.lkml"), line=3)
    found = client.ask("graph/lineage", id="model:shop.explore:base")
    place = next(n["place"] for n in found["nodes"] if n["name"] == "base" and n["kind"] == "view")
    assert place == {"path": str((other / "base.view.lkml").resolve()), "line": 1}
    assert client.ask("graph/at", file=place["path"], line=1)["ids"] == [
        "model:shop.view:base.dimension:id"
    ]


def test_open_shows_the_other_fields(root: Path) -> None:
    at = message("graph/at", {"file": str(root / "orders.view.lkml"), "line": 2})
    ask = {"id": "model:shop.view:orders", "up": 0, "down": 0}
    _, closed, opened, wrong = run(
        at,
        message("graph/lineage", ask),
        message("graph/lineage", {**ask, "open": ["model:shop.view:orders"]}),
        message("graph/lineage", {**ask, "open": "orders"}),
    )
    assert [(n["name"], n["hidden"]) for n in closed["result"]["nodes"]] == [("orders", 2)]
    assert [n["name"] for n in opened["result"]["nodes"]] == ["orders", "id", "twice"]
    assert wrong["error"]["code"] == -32602


def git(root: Path, *args: str) -> None:
    who = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *who, *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(root: Path) -> Path:
    more = "  measure: total { type: sum sql: ${twice} ;; drill_fields: [id] }\n}\n"
    (root / "orders.view.lkml").write_text(VIEW.removesuffix("}\n") + more)
    (root / "other.model.lkml").write_text('include: "*.view"\n')
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "start")
    return root


def ask_changes(client: Client, root: Path, **params: Any) -> Any:
    return client.ask("graph/changes", file=str(root / "orders.view.lkml"), **params)


def states_of(answer: Any) -> dict[str, tuple[str | None, str | None]]:
    return {n["name"]: (n["change"], n["severity"]) for n in answer["nodes"]}


def test_changes_of_the_files_on_disk(repo: Path, client: Client) -> None:
    before = ask_changes(client, repo)
    assert (before["base"], before["branches"], before["message"]) == ("main", ["main"], None)
    assert before["nodes"] == [] and before["changed"] == 0

    file = repo / "orders.view.lkml"
    file.write_text(file.read_text().replace("sql: ${id} ;;", "sql: ${id} + 1 ;;"))
    client.tell("workspace/filesChanged")
    after = ask_changes(client, repo)
    assert after["summary"] == "1 changed, 0 broken links, 1 affected"
    assert states_of(after) == {
        "orders": (None, None),
        "twice": ("modified", None),
        "total": (None, "affected"),
    }
    [arrow] = after["arrows"]
    assert arrow["source"].endswith("total") and arrow["target"].endswith("twice")
    assert arrow["kinds"] == ["references"]
    # Each model is shown by itself, and the explore is the one of this model
    assert [m["name"] for m in after["models"]] == ["other", "shop"]
    shop = ask_changes(client, repo, model="model:shop")
    assert shop["model"] == "model:shop"
    assert [e["name"] for e in shop["explores"]] == ["orders"] and not after["explores"]
    assert after["statuses"] == shop["statuses"] and len(after["statuses"]) == 4


def test_deleted_field_shows_every_broken_link(repo: Path, client: Client) -> None:
    file = repo / "orders.view.lkml"
    file.write_text(file.read_text().replace("  dimension: id {}\n", ""))
    answer = ask_changes(client, repo)
    nodes = {n["name"]: n for n in answer["nodes"]}
    assert (nodes["id"]["change"], nodes["id"]["place"]) == ("deleted", None)
    assert nodes["id"]["was"] == "orders.view.lkml:2"
    # total only drills into it, and is also affected through twice
    assert nodes["twice"]["severity"] == nodes["total"]["severity"] == "broken"
    arrows = {(a["source"].split(":")[-1], a["target"].split(":")[-1]): a for a in answer["arrows"]}
    assert not arrows["twice", "id"]["resolved"]
    assert arrows["total", "id"]["only_displays"]
    assert arrows["total", "twice"]["resolved"]


def test_link_to_a_name_that_never_existed(repo: Path, client: Client) -> None:
    file = repo / "orders.view.lkml"
    file.write_text(file.read_text().replace("sql: ${id} ;;", "sql: ${no_such} ;;"))
    nodes = {n["name"]: n for n in ask_changes(client, repo)["nodes"]}
    [missing] = [n for n in nodes.values() if n["kind"] == "unresolved"]
    assert "no_such" in missing["name"] and missing["change"] is None


def test_file_that_cannot_be_read_has_no_changes(repo: Path, client: Client) -> None:
    file = repo / "orders.view.lkml"
    file.write_text(file.read_text() + "view: x {\n")
    answer = ask_changes(client, repo)
    assert answer["unreadable"] == ["orders.view.lkml"] and answer["nodes"] == []


def test_ignored_files_do_not_count(repo: Path, client: Client) -> None:
    (repo / ".gitignore").write_text("local.view.lkml\n")
    (repo / "local.view.lkml").write_text("view: local { dimension: a {} }\n")
    assert ask_changes(client, repo)["nodes"] == []


def test_problems_with_the_base_can_be_solved_by_choosing(repo: Path, client: Client) -> None:
    answer = ask_changes(client, repo, base="gone")
    assert "gone" in answer["message"] and answer["branches"] == ["main"]
    git(repo, "branch", "-m", "trunk")
    answer = ask_changes(client, repo)
    assert "Choose" in answer["message"] and answer["base"] is None
    assert ask_changes(client, repo, base="trunk")["message"] is None


def test_default_base_is_what_git_knows(repo: Path, client: Client) -> None:
    git(repo, "update-ref", "refs/remotes/origin/develop", "HEAD")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
    answer = ask_changes(client, repo)
    assert (answer["base"], answer["branches"]) == ("origin/develop", ["main", "origin/develop"])


def test_changes_without_git(root: Path, client: Client) -> None:
    assert "not in a git repository" in ask_changes(client, root)["message"]


def test_search(repo: Path, client: Client) -> None:
    def labels(text: str) -> list[str]:
        file = str(repo / "orders.view.lkml")
        found = client.ask("graph/search", file=file, text=text)["found"]
        return [f"{f['label']} {f['model']}" for f in found]

    assert labels("orders.TW") == ["orders.twice other", "orders.twice shop"]
    assert labels("measure orders") == ["orders.total other", "orders.total shop"]
    assert labels("id")[0].startswith("orders.id")
    assert labels("orders")[0] == "orders other"
    assert labels(" . ") == labels("nothing") == []


def test_pull_request_text_is_that_of_the_command(
    repo: Path, client: Client, capfdbinary: pytest.CaptureFixture[bytes]
) -> None:
    file = repo / "orders.view.lkml"
    git(repo, "switch", "-q", "-c", "work")
    file.write_text(file.read_text().replace("  dimension: id {}\n", ""))
    git(repo, "commit", "-q", "-am", "remove id")
    ask = {"file": str(file), "base": "main"}
    answer = client.ask("graph/pullRequest", **ask)
    assert answer["uncommitted"] == []
    main(["diff", "-p", str(repo), "--base", "main", "--format", "markdown"])
    assert capfdbinary.readouterr().out.decode() == answer["text"]
    assert "orders.id" in answer["text"] and "```mermaid" in answer["text"]
    file.write_text(VIEW)
    again = client.ask("graph/pullRequest", **ask)
    assert again == {"text": answer["text"], "uncommitted": ["orders.view.lkml"]}
    assert "gone" in client.ask("graph/pullRequest", file=str(file), base="gone")["message"]
