from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from lkml_lineage.project import Project, load_project

SAMPLE = Path(__file__).parent / "fixtures" / "sample_project"
Files = dict[str, str]
MakeProject = Callable[[Files], Path]


@pytest.fixture
def make_project(tmp_path: Path) -> MakeProject:
    def make(files: Files) -> Path:
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return tmp_path

    return make


def included(project: Project, model: str = "m") -> list[str]:
    (found,) = (m for m in project.models if m.name == model)
    return list(found.files)


def problems(project: Project) -> list[tuple[str, str, int]]:
    return [(d.code, d.file, d.line) for d in project.diagnostics]


def test_sample_project_models_see_different_files() -> None:
    project = load_project(SAMPLE)
    assert [m.name for m in project.models] == ["marketing", "sales"]
    assert included(project, "sales") == [
        "views/audit_columns.view.lkml",
        "views/orders.view.lkml",
        "views/customers.view.lkml",
        "views/employees.view.lkml",
        "explores/orders.explore.lkml",
        "dashboards/daily_sales.dashboard.lookml",
        "models/sales.model.lkml",
    ]
    assert included(project, "marketing") == [
        "views/audit_columns.view.lkml",
        "views/orders.view.lkml",
        "views/marketing_customers.view.lkml",
        "refinements/orders_marketing.lkml",
        "models/marketing.model.lkml",
    ]
    assert problems(project) == [("LKML-I002", "views/suppliers.view.lkml", 1)]


def test_loading_twice_gives_the_same_result() -> None:
    assert load_project(SAMPLE) == load_project(SAMPLE)


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("/a.view", ["a.view.lkml"]),
        ("/a.view.lkml", ["a.view.lkml"]),
        ("x/b.view", ["models/x/b.view.lkml"]),
        ("./x/b.view", ["models/x/b.view.lkml"]),
        ("../a.view", ["a.view.lkml"]),
        ("/*.view", ["a.view.lkml"]),
        ("/*/b.view", ["views/b.view.lkml"]),
        ("/views/**/*.view", ["views/b.view.lkml", "views/deep/er/c.view.lkml"]),
        ("/**/b.view", ["models/x/b.view.lkml", "views/b.view.lkml"]),
        ("/**/er/c.view", ["views/deep/er/c.view.lkml"]),
        ("/views/b.*", ["views/b.explore.lkml", "views/b.view.lkml"]),
        ("/views/b.*.lkml", ["views/b.explore.lkml", "views/b.view.lkml"]),
        ("/*.dashboard", ["d.dashboard.lookml"]),
    ],
)
def test_include_paths_from_the_looker_docs(
    make_project: MakeProject, pattern: str, expected: list[str]
) -> None:
    root = make_project(
        {
            "models/m.model.lkml": f'include: "{pattern}"',
            "models/x/b.view.lkml": "",
            "a.view.lkml": "",
            "views/b.view.lkml": "",
            "views/b.explore.lkml": "",
            "views/deep/er/c.view.lkml": "",
            "d.dashboard.lookml": "",
        }
    )
    assert included(load_project(root)) == [*expected, "models/m.model.lkml"]


@pytest.mark.parametrize(
    "pattern",
    [
        "/missing.view",
        "/A.view",  # paths are case sensitive
        "/a",  # only .lkml and .lookml may be left out
        "../../a.view",  # outside the project
        "/x**/a.view",
        "//shared",
        "//shared/a.view",  # not in the manifest
        "",
    ],
)
def test_includes_that_cannot_be_resolved(make_project: MakeProject, pattern: str) -> None:
    root = make_project(
        {"models/m.model.lkml": f'\ninclude: "{pattern}"', "a.view.lkml": "view: a {}"}
    )
    assert problems(load_project(root)) == [
        ("LKML-I002", "a.view.lkml", 1),
        ("LKML-E002", "models/m.model.lkml", 2),
    ]


def test_include_must_be_a_single_string(make_project: MakeProject) -> None:
    root = make_project({"m.model.lkml": 'include: ["a.view"]'})
    assert problems(load_project(root)) == [("LKML-E002", "m.model.lkml", 1)]


def test_a_file_is_collected_once_at_its_first_place(make_project: MakeProject) -> None:
    root = make_project(
        {
            "m.model.lkml": 'include: "b.view"\ninclude: "a.view"\ninclude: "/*.view"',
            "a.view.lkml": "",
            "b.view.lkml": 'include: "c.view"',
            "c.view.lkml": "",
        }
    )
    assert included(load_project(root)) == [
        "c.view.lkml",
        "b.view.lkml",
        "a.view.lkml",
        "m.model.lkml",
    ]


def test_direct_cycle_is_reported_once(make_project: MakeProject) -> None:
    root = make_project(
        {
            "m.model.lkml": 'include: "a.view"',
            "n.model.lkml": 'include: "a.view"',
            "a.view.lkml": 'include: "b.view"',
            "b.view.lkml": 'include: "a.view"',
        }
    )
    project = load_project(root)
    assert included(project) == ["b.view.lkml", "a.view.lkml", "m.model.lkml"]
    assert problems(project) == [("LKML-W004", "b.view.lkml", 1)]


def test_many_files_with_wildcards_back_to_each_other(make_project: MakeProject) -> None:
    files = {f"v/{i:04}.view.lkml": 'include: "/v/*.view"' for i in range(1500)}
    project = load_project(make_project({"m.model.lkml": 'include: "/v/*.view"', **files}))
    assert len(included(project)) == 1501
    assert problems(project) == []


def test_models_cannot_include_models(make_project: MakeProject) -> None:
    root = make_project(
        {
            "a.model.lkml": 'include: "/*"',
            "b.model.lkml": "",
            "manifest.lkml": "",
            "manifest_lock.lkml": "",
        }
    )
    project = load_project(root)
    assert included(project, "a") == ["a.model.lkml"]
    assert problems(project) == [("LKML-W006", "a.model.lkml", 1)]


def test_two_models_with_one_name(make_project: MakeProject) -> None:
    root = make_project({"a/m.model.lkml": "", "b/m.model.lkml": ""})
    assert problems(load_project(root)) == [("LKML-E003", "b/m.model.lkml", 1)]


def test_parse_errors_are_reported_even_when_not_included(make_project: MakeProject) -> None:
    root = make_project({"m.model.lkml": "", "a.view.lkml": "view: a {"})
    assert problems(load_project(root)) == [
        ("LKML-E001", "a.view.lkml", 1),
        ("LKML-I002", "a.view.lkml", 1),
    ]


def test_old_yaml_lookml_is_reported(make_project: MakeProject) -> None:
    root = make_project({"m.model.lkml": 'include: "a.view"', "a.view.lookml": "- view: a"})
    assert problems(load_project(root)) == [("LKML-E001", "a.view.lookml", 1)]


def test_hidden_folders_are_skipped(make_project: MakeProject) -> None:
    root = make_project({"m.model.lkml": 'include: "/**/*.view"', ".x/a.view.lkml": "view: a {}"})
    assert problems(load_project(root)) == [("LKML-E002", "m.model.lkml", 1)]
