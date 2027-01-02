"""Build the graph of a project (docs/reference/graph.md): nodes, links between them, and problems.

A link points from the thing that needs something to the thing it needs. Everything that cannot
be linked becomes a diagnostic; nothing is guessed.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from lkml_lineage import __version__
from lkml_lineage import looker_rules as rules
from lkml_lineage.definition import Definition, define, define_object
from lkml_lineage.fields import ExploreNames, ViewFields, blocks, explore_names, param, values
from lkml_lineage.liquid import Form
from lkml_lineage.manifest import MANIFEST
from lkml_lineage.model import Diagnostic, Severity
from lkml_lineage.project import Model, Project
from lkml_lineage.references import (
    Reference,
    dynamic_names,
    find_columns,
    find_in_explore_source,
    find_in_sql,
    find_in_tile,
    find_references,
    find_words,
    pairs,
    without_comments,
)
from lkml_lineage.resolve import (
    Origin,
    Resolved,
    ResolvedBlock,
    ResolvedList,
    ResolvedModel,
    ResolvedObject,
    ResolvedParam,
    resolve_model,
)

SCHEMA_VERSION = 1

Attrs = dict[str, Any]

# What a node says about itself. Not a rule of Looker, but our choice
_FLAGS = ("hidden", "primary_key")
_TEXTS = ("interval_trigger", "label", "max_cache_age", "relationship", "type")


@dataclass(frozen=True)
class Node:
    """``locations`` starts with the definition; the others are refinements.

    ``definition`` is only used to compare two graphs, and is not written to the JSON.
    """

    id: str
    kind: str
    name: str
    parent: str | None
    origin: str
    locations: tuple[Origin, ...]
    attrs: Attrs
    definition: Definition = field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    kind: str
    ordinal: int
    resolved: bool
    locations: tuple[Origin, ...]
    attrs: Attrs


@dataclass(frozen=True)
class Graph:
    """Nodes, edges and diagnostics are sorted, so equal projects give equal graphs."""

    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    diagnostics: tuple[Diagnostic, ...]
    has_manifest: bool = False
    # field -> the explores that join its view and leave it out with "fields". Not in the JSON
    left_out: Mapping[str, frozenset[str]] = field(default_factory=dict)


def build_graph(project: Project) -> Graph:
    nodes: dict[str, Node] = {}
    edges: list[Edge] = []
    diagnostics = set(project.diagnostics)
    left_out: dict[str, frozenset[str]] = {}
    builders = [_ModelGraph(project, model) for model in project.models]
    for builder in builders:
        builder.build()
    models = {builder.model.name: builder for builder in builders}
    for builder in builders:  # a tile can query an explore of another model
        builder.build_dashboards(models)
    for builder in builders:
        builder.report_problems()
        nodes.update(builder.nodes)
        edges += builder.edges()
        diagnostics |= builder.diagnostics
        left_out.update(builder.left_out())
    return Graph(
        tuple(nodes[key] for key in sorted(nodes)),
        tuple(sorted(edges, key=lambda e: (e.source, e.kind, e.target, e.ordinal))),
        tuple(sorted(diagnostics, key=lambda d: (d.file, d.line, d.code, d.message))),
        project.has_manifest,
        left_out,
    )


def only_displays(edge: Edge) -> bool:
    """Whether a link only comes from parameters that cannot change a value."""
    via = set(edge.attrs.get("via", ()))
    if edge.attrs.get("in_query"):  # "fields" of a tile, unlike those of an explore
        return False
    return bool(via) and via <= rules.WITHOUT_EFFECT_ON_VALUES | rules.DATAGROUP_PARAMS


def to_json(graph: Graph) -> str:
    """The canonical document: the same project always gives the same text."""
    document = {
        "schema_version": SCHEMA_VERSION,
        "tool_version": __version__,
        "project": {"root": ".", "manifest": MANIFEST if graph.has_manifest else None},
        "nodes": [_node_json(node) for node in graph.nodes],
        "edges": [_edge_json(edge) for edge in graph.edges],
        "diagnostics": [
            {
                "code": d.code,
                "severity": d.severity.value,
                "file": d.file,
                "line": d.line,
                "message": d.message,
            }
            for d in graph.diagnostics
        ],
    }
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _node_json(node: Node) -> dict[str, Any]:
    return {
        "id": node.id,
        "kind": node.kind,
        "name": node.name,
        "parent": node.parent,
        "origin": node.origin,
        "attrs": node.attrs,
        **_locations_json(node.locations),
    }


def _edge_json(edge: Edge) -> dict[str, Any]:
    return {
        "source": edge.source,
        "target": edge.target,
        "kind": edge.kind,
        "ordinal": edge.ordinal,
        "resolved": edge.resolved,
        "attrs": edge.attrs,
        **_locations_json(edge.locations),
    }


def _locations_json(locations: tuple[Origin, ...]) -> dict[str, Any]:
    found = [
        {"file": o.file, "start_line": o.start_line, "end_line": o.end_line} for o in locations
    ]
    result: dict[str, Any] = {"source_location": found[0] if found else None}
    if len(found) > 1:
        result["extra_locations"] = found[1:]
    return result


@dataclass(frozen=True)
class _Answer:
    """What a reference means in one explore. ``target`` is None when nothing was found."""

    target: str | None
    missing: str = ""
    no_field: bool = False  # the view exists, but not the field
    name: str = ""  # only for a column: the field it contains, as written


class _Link:
    """Collects everything known about one edge while the same link is found again."""

    def __init__(self, resolved: bool, ordinal: int) -> None:
        self.resolved = resolved
        self.ordinal = ordinal
        self.locations: set[Origin] = set()
        self.via: set[str] = set()
        self.explores: set[str] | None = set()  # None: in every explore
        self.commented = True
        self.excluded = True
        self.conditional = True
        self.attrs: Attrs = {}


class _ModelGraph:
    def __init__(self, project: Project, model: Model) -> None:
        self.model = model
        self.id = f"model:{model.name}"
        self.resolved: ResolvedModel = resolve_model(project, model)
        self.views = {name: ViewFields(view) for name, view in self.resolved.views.items()}
        self.explores = explore_names(self.resolved, self.views)
        self.nodes: dict[str, Node] = {}
        self.links: dict[tuple[str, str, str], _Link] = {}
        self.diagnostics: set[Diagnostic] = set(self.resolved.diagnostics)
        # One problem can appear in many explores and children: report its line once
        self.problems: dict[tuple[str, str, int, str], set[str]] = defaultdict(set)
        # view -> the explores that use it and the name it has there
        self.uses: dict[str, list[tuple[ExploreNames, str]]] = defaultdict(list)
        # native derived table -> its columns -> the explore fields they contain
        self.columns: dict[str, dict[str, list[_Answer]]] = {}
        self.named: dict[tuple[str, str], list[Reference]] = {}  # see _names_in
        for names in self.explores.values():
            if not names.explore.extension_required:
                for alias, view in names.view_of.items():
                    self.uses[view].append((names, alias))

    def build(self) -> None:
        location = Origin(self.model.name, self.model.file, 1, 1)
        self._node(self.id, "model", self.model.name, None, (location,))
        for name, group in self.resolved.datagroups.items():
            group_id = self._id("datagroup", name)
            attrs = _attrs(group.items)
            self._node(
                *(group_id, "datagroup", name, self.id, group.origins),
                attrs=attrs,
                definition=define(group.items, self.model.name),
            )
        self._caching(self.id, self.resolved.persist_with)
        for repeated in self.resolved.persist_with[1:]:
            message = (
                f"persist_with is set more than once in model '{self.model.name}'. "
                "Looker's documentation does not say which is used, so all are linked"
            )
            self._report("LKML-I003", repeated.origins[-1], message)
        for fields in self.views.values():
            self._view(fields)
        for names in self.explores.values():
            self._explore(names)

    def edges(self) -> list[Edge]:
        result: list[Edge] = []
        for (source, kind, target), link in self.links.items():
            attrs = dict(link.attrs)
            if link.via:
                attrs["via"] = sorted(link.via)
            if link.explores:
                attrs["explores"] = sorted(link.explores)
            if link.via and link.commented:
                attrs["in_sql_comment"] = True
            if link.via and link.excluded:
                attrs["excluded"] = True
            if link.via and link.conditional and kind != "conditional_ref":
                attrs["conditional"] = True
            if link.via and self.nodes[source].kind == "tile":
                attrs["in_query"] = True
            locations = sorted(link.locations, key=lambda o: (o.file, o.start_line, o.end_line))
            result.append(
                Edge(source, target, kind, link.ordinal, link.resolved, tuple(locations), attrs)
            )
        return result

    def left_out(self) -> dict[str, frozenset[str]]:
        """The fields that an explore does not offer, although it joins their view."""
        found: dict[str, set[str]] = defaultdict(set)
        for names in self.explores.values():
            offered: set[str] = set()
            missing: set[str] = set()
            for alias, view in names.view_of.items():
                fields = self.views.get(view)
                if fields is None:
                    continue
                members = [
                    (block.key, name, fields.names_from(block))
                    for name, block in (*fields.written.items(), *fields.groups.items())
                ]
                members += [("dimension", name, {name}) for name in fields.generated]
                for key, name, used_as in members:
                    field_id = self._id("view", view, key, name)
                    # One join of the view that offers the field is enough
                    (offered if names.includes(alias, used_as) else missing).add(field_id)
            for field_id in missing - offered:
                found[field_id].add(self._id("explore", names.explore.name))
        return {key: frozenset(explores) for key, explores in found.items()}

    # --- views and fields ---

    def _view(self, fields: ViewFields) -> None:
        view = fields.view
        view_id = self._id("view", view.name)
        derived = next(iter(blocks(view.items, "derived_table")), None)
        attrs = _attrs((*view.items, *(derived.items if derived else ())))
        kind = "view"
        if derived:
            native = bool(blocks(derived.items, "explore_source"))
            attrs["derived_table_kind"] = "native" if native else "sql"
            keys = {item.key for item in derived.items}
            kind = "pdt" if keys & rules.PERSISTENCE else "view"
        if view.extension_required:
            attrs["extension_required"] = True
        self._node(
            *(view_id, kind, view.name, self.id, view.origins),
            attrs=attrs,
            definition=define_object(view),
        )
        self._link(self.id, "includes", view_id, view.origins[0])
        self._extends(view, view_id, "view")
        self._tables(fields, view_id, derived)

        drills = tuple(item for item in view.items if item.key == "drill_fields")
        for reference in find_references(drills):
            self._view_level_reference(fields, None, view_id, reference)

        members = (fields.written, fields.groups, fields.sets)
        for block in (block for found in members for block in found.values()):
            self._field(fields, block)
        for made in fields.generated.values():
            group = fields.groups[made.group]
            field_id = self._id("view", view.name, "dimension", made.name)
            group_id = self._id("view", view.name, "dimension_group", made.group)
            part = "interval" if param(group.items, "type") == "duration" else "timeframe"
            own = _own(group.origins, view.name)
            self._node(
                field_id,
                "dimension",
                made.name,
                view_id,
                own,
                origin="generated",
                attrs={part: made.part},
            )
            self._link(field_id, "derives_from", group_id, own[0])
        for clash in fields.clashes:
            origin = fields.groups[clash.group].origins[-1]
            message = f"'{clash.name}' is defined twice in '{origin.owner}'"
            self._report("LKML-E004", origin, message)

    def _field(self, fields: ViewFields, block: ResolvedBlock) -> None:
        """A field or a set."""
        view, name = fields.view, block.name or ""
        view_id = self._id("view", view.name)
        field_id = self._id("view", view.name, block.key, name)
        attrs = _attrs(block.items)
        inherited = all(o.owner != view.name for o in block.origins)
        for i, parent in enumerate(view.parents):
            parent_block = self._find_block(parent.name, block)
            if parent_block is None:
                continue
            parent_id = self._id("view", parent.name, block.key, name)
            self._link(field_id, "extends", parent_id, parent.origin, ordinal=i)
            overrides = _overrides(parent_block, block)
            if overrides:
                self.links[field_id, "extends", parent_id].attrs["overrides"] = overrides
            if inherited:
                attrs["inherited_from"] = parent_id  # the last parent wins
        origin = "inherited" if inherited else "defined"
        own = _own(block.origins, view.name)
        self._node(
            *(field_id, block.key, name, view_id, own),
            origin=origin,
            attrs=attrs,
            definition=define(block.items, view.name),
        )
        for reference in find_references(block.items, in_field=True):
            used_by = None if block.key == "set" else block
            self._view_level_reference(fields, used_by, field_id, reference)
        if view.name in self.columns:
            self._reads_columns(self.columns[view.name], field_id, block)

    def _reads_columns(
        self, columns: dict[str, list[_Answer]], field_id: str, block: ResolvedBlock
    ) -> None:
        """Links from a field of a native derived table to the explore fields it contains."""
        found = list(find_columns(block.items))
        name, origin = block.name or "", block.origins[-1]
        if not any(item.key in rules.FIELD_CONTENT for item in block.items):
            own = Reference(name, "column", origin)
            exempt = rules.TYPES_WITHOUT_COLUMN.get(block.key)
            if exempt is not None and param(block.items, "type") not in exempt:
                found.append(own)
            elif block.key == "dimension_group" and name in columns:
                self._unclear(own, "for a dimension_group without sql")
        for reference in found:
            if reference.text not in columns and not self._is_template(field_id):
                where = "in a native derived table that has no column with exactly this name"
                self._unclear(reference, where)
            for answer in columns.get(reference.text, ()):
                self._answer(field_id, reference, answer, answer.name)

    def _find_block(self, view: str, like: ResolvedBlock) -> ResolvedBlock | None:
        fields = self.views[view]
        kinds = {"dimension_group": fields.groups, "set": fields.sets}
        found = kinds.get(like.key, fields.written).get(like.name or "")
        return found if found and found.key == like.key else None

    def _tables(self, fields: ViewFields, view_id: str, derived: ResolvedBlock | None) -> None:
        view = fields.view
        table = next((i for i in view.items if i.key == "sql_table_name"), None)
        if isinstance(table, ResolvedParam):
            self._table(view_id, " ".join(table.value.split()), table.origins[-1])
            if derived:
                self._two_sources(view, table.origins[-1], derived.origins[-1])
            self._table_sql(fields, view_id, find_in_sql(table), "in sql_table_name")
        if derived is None:
            if table is None and not view.extension_required:
                self._table(view_id, view.name, view.origins[0], implicit=True)
            return
        for source in blocks(derived.items, "explore_source"):
            name = source.name or ""
            if name in self.explores:
                target = self._id("explore", name)
                self._link(view_id, "derives_from", target, source.origins[-1])
                self._native(fields, view_id, source, self.explores[name])
            else:
                self._missing(view_id, "derives_from", "explore", name, source.origins[-1])
        self._table_sql(fields, view_id, find_references(derived.items), "inside a derived table")
        self._caching(view_id, derived.items)

    def _native(
        self, fields: ViewFields, view_id: str, source: ResolvedBlock, names: ExploreNames
    ) -> None:
        columns: dict[str, list[_Answer]] = {
            block.name or "": [] for block in blocks(source.items, "column")
        }
        self.columns[fields.view.name] = columns
        for block in blocks(source.items, "column"):
            text = param(block.items, "field") or f"{names.explore.name}.{block.name}"
            alias, _, member = text.rpartition(".")
            # The others are reported below, because their meaning is unclear
            if alias and (alias in names.view_of or alias != names.explore.name):
                reference = Reference(text, block.key, block.origins[-1])
                # The view reports a broken column, so the fields that read it do not
                answer = replace(self._in_explore(names, alias, member, reference), missing="")
                columns[block.name or ""].append(replace(answer, name=text))
        self._derived_columns(source, columns)
        for reference in find_in_explore_source(source):
            alias, _, _ = reference.text.partition(".")
            if (
                reference.via == "column"
                and alias == names.explore.name
                and alias not in names.view_of
            ):
                self._unclear(reference, f"in explore '{alias}', whose view has another name")
            else:
                self._explore_reference(names, view_id, reference, None)
        for bind in blocks(source.items, "bind_filters"):
            field = param(bind.items, "from_field")
            if field:  # Looker's docs: the same as {% condition from_field %}
                reference = Reference(field, bind.key, bind.origins[-1], conditional=True)
                self._view_level_reference(fields, None, view_id, reference)

    def _derived_columns(self, source: ResolvedBlock, columns: dict[str, list[_Answer]]) -> None:
        """A derived_column is calculated from the columns that its SQL names."""
        derived = blocks(source.items, "derived_column")
        others = {block.name for block in derived} - set(columns)
        found: dict[str, list[_Answer]] = {}
        for block in derived:
            for reference in find_references(block.items):
                self._unclear(reference, "in a derived_column")
            sql = next((i for i in block.items if i.key == "sql"), None)
            words = find_words(sql) if isinstance(sql, ResolvedParam) else set()
            found[block.name or ""] = [a for word in sorted(words) for a in columns.get(word, [])]
            for word in sorted(words & (others - {block.name})):
                reference = Reference(word, "derived_column", block.origins[-1])
                self._unclear(reference, "in another derived_column")
        for name, answers in found.items():
            columns.setdefault(name, answers)

    def _caching(self, source: str, items: Iterable[Resolved]) -> None:
        """Links to datagroups. A default for a whole model is linked from the model."""
        for item in items:
            if isinstance(item, ResolvedParam) and item.key in rules.DATAGROUP_PARAMS:
                origin = item.origins[-1]
                if item.value in self.resolved.datagroups:
                    reference = Reference(item.value, item.key, origin)
                    self._add(source, "references", self._id("datagroup", item.value), reference)
                else:
                    self._missing(source, "references", "datagroup", item.value, origin)

    def _table_sql(
        self, fields: ViewFields, view_id: str, references: Iterable[Reference], where: str
    ) -> None:
        for reference in references:
            if reference.form is not Form.LOOKML:
                self._view_level_reference(fields, None, view_id, reference)
            elif not self._table_reference(view_id, "derives_from", reference):
                self._unclear(reference, where)

    def _two_sources(self, view: ResolvedObject, table: Origin, derived: Origin) -> None:
        both = "both sql_table_name and derived_table"
        if table.owner == derived.owner:
            self._report("LKML-E006", table, f"View '{table.owner}' has {both}")
        elif view.name in (table.owner, derived.owner):
            message = (
                f"View '{view.name}' has {both}, one of them through extends. "
                "Looker's documentation does not say which is used"
            )
            own = table if table.owner == view.name else derived
            self._report("LKML-I003", own, message)

    def _table(self, view_id: str, name: str, origin: Origin, implicit: bool = False) -> None:
        table_id = f"table:{name}"
        dynamic = "{%" in name or "{{" in name
        self._node(table_id, "table", name, None, (), attrs={"dynamic": True} if dynamic else {})
        self._link(view_id, "derives_from", table_id, origin)
        if implicit:
            self.links[view_id, "derives_from", table_id].attrs["implicit"] = True

    # --- explores ---

    def _explore(self, names: ExploreNames) -> None:
        explore = names.explore
        explore_id = self._id("explore", explore.name)
        attrs = _attrs(explore.items)
        if explore.extension_required:
            attrs["extension_required"] = True
        self._node(
            *(explore_id, "explore", explore.name, self.id, explore.origins),
            attrs=attrs,
            definition=define_object(explore),
        )
        self._extends(explore, explore_id, "explore")
        self._uses_view(names, explore_id, names.view_of[names.base], explore.origins[0])
        for reference in find_references(explore.items):
            scope = names.base if reference.via in rules.OWN_VIEW_BLOCKS else None
            self._explore_reference(names, explore_id, reference, scope)
        self._caching(explore_id, explore.items)
        for table in blocks(explore.items, "aggregate_table"):
            for stored in blocks(table.items, "materialization"):
                self._materialization(explore_id, stored)
        self._named_joins(names, explore_id, explore.items)

        for name, join in names.joins.items():
            join_id = f"{explore_id}.join:{name}"
            own = _own(join.origins, explore.name)
            inherited = all(o.owner != explore.name for o in join.origins)
            origin = "inherited" if inherited else "defined"
            attrs = _attrs(join.items)
            if "type" in attrs:
                attrs["join_type"] = attrs.pop("type")
            self._node(
                *(join_id, "join", name, explore_id, own),
                origin=origin,
                attrs=attrs,
                definition=define(join.items, explore.name),
            )
            self._link(explore_id, "joins", join_id, own[0])
            self._uses_view(names, join_id, param(join.items, "from") or name, own[0])
            for reference in find_references(join.items):
                if reference.via == "fields":
                    self._join_field(names, join_id, reference, name)
                else:
                    self._explore_reference(names, join_id, reference, None)
            self._join_params(names, join_id, join)

    def _join_field(
        self, names: ExploreNames, join_id: str, reference: Reference, alias: str
    ) -> None:
        view, dot, _ = reference.text.rpartition(".")
        if dot and view != alias:
            message = f"'{reference.text}' is a broken link: a join can only list its own fields"
            self._problem("LKML-W001", reference, message, "")
        else:
            self._explore_reference(names, join_id, reference, alias)

    def _join_params(self, names: ExploreNames, join_id: str, join: ResolvedBlock) -> None:
        for item in join.items:
            origin = item.origins[-1]
            if isinstance(item, ResolvedParam) and item.key == "foreign_key":
                reference = Reference(item.value, item.key, origin)
                self._explore_reference(names, join_id, reference, names.base)
                view = names.view_of[join.name or ""]
                fields = self.views.get(view)
                key = fields.primary_key() if fields else None
                if fields and key:
                    target = self._id("view", view, "dimension", key)
                    self._add(join_id, "references", target, reference)
                elif fields and not self._is_template(join_id):
                    message = f"foreign_key needs a primary key in view '{view}', which has none"
                    self._report("LKML-W001", origin, message)
        self._named_joins(names, join_id, join.items)

    def _named_joins(self, names: ExploreNames, source: str, items: tuple[Resolved, ...]) -> None:
        """``always_join`` of an explore and ``required_joins`` of a join."""
        for item in items:
            if item.key not in rules.JOIN_LISTS or isinstance(item, ResolvedBlock | ResolvedParam):
                continue
            origin = item.origins[-1]
            for name in item.values:
                if name in names.joins:
                    target = f"{self._id('explore', names.explore.name)}.join:{name}"
                    self._add(source, "references", target, Reference(name, item.key, origin))
                elif item.key == "always_join" and name in names.view_of.values():
                    reference = Reference(name, item.key, origin)
                    self._unclear(reference, "in always_join, when the join has another name")
                else:
                    self._missing(source, "references", "join", name, origin)

    def _materialization(self, explore_id: str, block: ResolvedBlock) -> None:
        """When an aggregate table is rebuilt."""
        self._caching(explore_id, block.items)
        for item in block.items:
            if isinstance(item, ResolvedParam) and item.key.startswith("sql"):
                for found in find_in_sql(item):
                    reference = replace(found, via="aggregate_table")
                    if not self._table_reference(explore_id, reference.kind, reference):
                        self._unclear(reference, "in the materialization of an aggregate table")

    def _uses_view(self, names: ExploreNames, source: str, view: str, origin: Origin) -> None:
        if view in self.views:
            self._link(source, "joins", self._id("view", view), origin)
        else:
            self._missing(source, "joins", "view", view, origin)

    def _extends(self, target: ResolvedObject, target_id: str, kind: str) -> None:
        for i, parent in enumerate(target.parents):
            parent_id = self._id(kind, parent.name)
            self._link(target_id, "extends", parent_id, parent.origin, ordinal=i)
        for parent in target.missing:  # already reported
            missing_id = f"{self.id}.unresolved:{kind}:{parent.name}"
            self._node(missing_id, "unresolved", parent.name, self.id, (), origin="unresolved")
            self._link(target_id, "extends", missing_id, parent.origin, resolved=False)

    # --- dashboards ---

    def build_dashboards(self, models: dict[str, _ModelGraph]) -> None:
        """Dashboards, and links to the explores and fields of ``models``."""
        for dashboard in self.resolved.dashboards.values():
            dashboard_id = self._id("dashboard", dashboard.name)
            attrs: Attrs = {"extension_required": True} if dashboard.extension_required else {}
            self._node(
                *(dashboard_id, "dashboard", dashboard.name, self.id, dashboard.origins),
                attrs=attrs | _title(dashboard.items),
                definition=define_object(dashboard),
            )
            self._link(self.id, "includes", dashboard_id, dashboard.origins[0])
            self._extends(dashboard, dashboard_id, "dashboard")
            filters = {b.name or "": b for b in blocks(dashboard.items, "dashboard_filter")}
            tiles = blocks(dashboard.items, "tile")
            for block in (*filters.values(), *tiles):
                self._dashboard_member(dashboard, dashboard_id, block)
            self._combined_filters(dashboard, filters)
            for block in filters.values():
                self._dashboard_filter(models, dashboard_id, block, filters)
            for tile in tiles:
                tile_id = f"{dashboard_id}.tile:{tile.name}"
                self._query(models, tile_id, tile.items, filters)
                for merged in blocks(tile.items, rules.MERGED_QUERIES):
                    queries = [q for q in merged.items if isinstance(q, ResolvedBlock)]
                    for query in queries:
                        self._query(models, tile_id, query.items, filters, rules.MERGED_QUERIES)
                    self._join_fields(queries)

    def _dashboard_member(
        self, dashboard: ResolvedObject, dashboard_id: str, block: ResolvedBlock
    ) -> None:
        """A tile or a filter."""
        member_id = f"{dashboard_id}.{block.key}:{block.name}"
        inherited = all(o.owner != dashboard.name for o in block.origins)
        for i, parent in enumerate(dashboard.parents):
            found = blocks(self.resolved.dashboards[parent.name].items, block.key)
            if any(other.name == block.name for other in found):
                parent_id = self._id("dashboard", parent.name, block.key, block.name or "")
                self._link(member_id, "extends", parent_id, parent.origin, ordinal=i)
        is_tile = block.key == "tile"
        self._node(
            *(member_id, block.key, block.name or "", dashboard_id),
            _own(block.origins, dashboard.name),
            origin="inherited" if inherited else "defined",
            attrs=_attrs(tuple(i for i in block.items if i.key == "type")) | _title(block.items),
            definition=define(
                block.items,
                dashboard.name,
                rules.TILE_QUERY if is_tile else rules.DASHBOARD_FILTER_VALUE,
            ),
        )

    def _combined_filters(
        self, dashboard: ResolvedObject, filters: dict[str, ResolvedBlock]
    ) -> None:
        own = [b for b in filters.values() if b.origins[-1].owner == dashboard.name]
        if own and len(own) < len(filters):
            message = (
                "Looker's documentation does not say how the filters of a dashboard combine with "
                "those of the dashboard it extends. Both are used here"
            )
            self._report("LKML-I003", own[0].origins[-1], message)

    def _dashboard_filter(
        self,
        models: dict[str, _ModelGraph],
        dashboard_id: str,
        block: ResolvedBlock,
        filters: dict[str, ResolvedBlock],
    ) -> None:
        filter_id = f"{dashboard_id}.dashboard_filter:{block.name}"
        for item in block.items:
            if item.key == "listens_to_filters" and isinstance(item, ResolvedList):
                for name in item.values:
                    reference = Reference(name, item.key, item.origins[-1])
                    self._listen(filter_id, reference, filters)
            elif item.key == "field" and isinstance(item, ResolvedParam) and item.value:
                reference = Reference(item.value, "field", item.origins[-1])
                self._query_fields(models, filter_id, block.items, [reference], "field")

    def _query(
        self,
        models: dict[str, _ModelGraph],
        tile_id: str,
        items: tuple[Resolved, ...],
        filters: dict[str, ResolvedBlock],
        via: str = "",
    ) -> None:
        """A tile, or one query of a tile that merges several."""
        own = dynamic_names(items)
        references = [r for r in find_in_tile(items, via) if r.text not in own]
        for item in items:
            if item.key == "listen":
                for pair in pairs(item):
                    reference = Reference(pair.key, via or item.key, pair.origins[-1])
                    self._listen(tile_id, reference, filters)
            elif item.key in rules.UNDOCUMENTED_TILE_PARAMS and _is_filled(item):
                self._unclear(Reference(item.key, item.key, item.origins[-1]), "in a dashboard")
        self._query_fields(models, tile_id, items, references, via)

    def _query_fields(
        self,
        models: dict[str, _ModelGraph],
        source: str,
        items: tuple[Resolved, ...],
        references: list[Reference],
        via: str,
    ) -> None:
        """Links to the explore of a query, and the fields and joins that it uses there."""
        named = next((i for i in items if i.key == "explore"), None)
        if not isinstance(named, ResolvedParam) or not named.value:
            if references and not self._is_template(source):
                self._unclear(references[0], "without an explore")
            return
        explore, origin = named.value, named.origins[-1]
        model = param(items, "model") or self.model.name
        reference = Reference(explore, via or "explore", origin)
        if rules.CONSTANT in model + explore:
            name = model if rules.CONSTANT in model else explore
            message = f"'{name}' is a constant, which is not resolved, so the tile is not linked"
            self._problem("LKML-I001", reference, message, "")
            return
        target = models.get(model)
        names = target.explores.get(explore) if target else None
        if target is None or names is None:
            if not self._is_template(source):
                self._no_explore(source, reference, model, is_model=target is None)
            return
        self._add(source, "references", target._id("explore", explore), reference)
        used = []
        for found in references:
            alias, dot, name = found.text.rpartition(".")
            if not dot or "." in alias:
                self._unclear(found, "in a dashboard, where fields have the form view.field")
                continue
            answer = target._in_explore(names, alias, name, found)
            self._answer(source, found, answer, found.text, found_in={explore})
            used.append((alias, name))
        if via == "field":
            return
        for join, conditional in target._used_joins(names, used).items():
            join_id = target._id("explore", explore, "join", join)
            link = Reference(join, via or "fields", origin, conditional=conditional)
            self._add(source, link.kind, join_id, link)

    def _no_explore(self, source: str, reference: Reference, model: str, *, is_model: bool) -> None:
        what, name = ("model", model) if is_model else ("explore", reference.text)
        target = f"{self.id}.unresolved:{what}:{name}"
        self._node(target, "unresolved", name, self.id, (), origin="unresolved")
        self._add(source, "references", target, reference, resolved=False)
        if is_model:  # it can be in another project of the same Looker instance
            message = f"Model '{model}' is not in this project, so it is not linked"
            self._report("LKML-I001", reference.origin, message)
        else:
            message = f"Explore '{name}' is not in model '{model}'"
            self._report("LKML-W001", reference.origin, message)

    def _listen(self, source: str, reference: Reference, filters: dict[str, ResolvedBlock]) -> None:
        dashboard_id = self.nodes[source].parent
        if reference.text in filters:
            target = f"{dashboard_id}.dashboard_filter:{reference.text}"
            self._add(source, "references", target, reference)
        elif not self._is_template(source):
            self._unclear(reference, "when the dashboard has no filter with that name")

    def _join_fields(self, queries: list[ResolvedBlock]) -> None:
        """They name fields that the merged queries select, which are linked there."""
        selected = {r.text for query in queries for r in find_in_tile(query.items)}
        for query in queries:
            for block in blocks(query.items, "join_fields"):
                for entry in block.items:
                    for item in entry.items if isinstance(entry, ResolvedBlock) else ():
                        if isinstance(item, ResolvedParam) and item.value not in selected:
                            reference = Reference(item.value, "join_fields", item.origins[-1])
                            self._unclear(reference, "in join_fields, when no query selects it")

    def _used_joins(self, names: ExploreNames, used: list[tuple[str, str]]) -> dict[str, bool]:
        """The joins that a query with these fields needs, and whether only through Liquid.

        A join is needed for its own fields, and for fields that ``${view.field}`` in a used field
        or in ``sql_on`` names: DOCS/reference/param-explore-join-required-joins.
        """
        found: dict[str, bool] = {}
        for with_liquid in (False, True):
            waiting, seen = list(used), set[tuple[str, str]]()
            while waiting:
                alias, name = waiting.pop()
                if (alias, name) in seen:
                    continue
                seen.add((alias, name))
                references = list(self._names_in(names.view_of.get(alias, ""), name))
                join = names.joins.get(alias) if alias != names.base else None
                if join and (alias, "") not in seen:
                    seen.add((alias, ""))
                    found.setdefault(alias, with_liquid)
                    waiting += [(j, "") for j in values(join.items, "required_joins")]
                    references += find_references(join.items)
                for reference in references:
                    if reference.form is Form.LOOKML and not reference.in_sql_comment:
                        view, _, field_name = reference.text.rpartition(".")
                        if with_liquid or not reference.conditional:
                            waiting.append((view or alias, field_name))
        return found

    def _names_in(self, view: str, name: str) -> list[Reference]:
        """What the code of a field names, without what it only displays."""
        key, fields = (view, name), self.views.get(view)
        if key not in self.named:
            block = None
            if fields:
                made = fields.generated.get(name)
                block = fields.groups[made.group] if made else fields.written.get(name)
            found = find_references(block.items, in_field=True) if block else ()
            self.named[key] = [r for r in found if r.via not in rules.WITHOUT_EFFECT_ON_VALUES]
        return self.named[key]

    # --- references ---

    def _view_level_reference(
        self, fields: ViewFields, block: ResolvedBlock | None, source: str, reference: Reference
    ) -> None:
        """A reference in a field, or in the table of a view (``block`` is None)."""
        view = fields.view
        if reference.form in (Form.VIEW, Form.VALUE, Form.UNKNOWN):
            self._other_liquid(fields, block, source, reference)
            return
        if self._table_reference(source, reference.kind, reference):
            return
        parts = reference.text.split(".")
        if block and reference.via == "suggest_dimension" and param(block.items, "suggest_explore"):
            self._suggestion(block, source, reference)
            return
        if len(parts) == 1:
            answer = self._lookup(view.name, parts[0], reference)
            if answer.missing.startswith("view "):
                what = "set" if reference.form is Form.SET else "field"
                answer = _Answer(None, f"there is no {what} '{parts[0].removesuffix('*')}'")
            name = f"{view.name}.{parts[0]}"
            self._answer(source, reference, answer, name, found_in={view.name})
            return
        if len(parts) != 2:
            self._problem("LKML-W001", reference, f"'{reference.text}' is not a field name", "")
            return
        self._scoped(fields, block, source, reference, parts[0], parts[1])

    def _other_liquid(
        self, fields: ViewFields, block: ResolvedBlock | None, source: str, reference: Reference
    ) -> None:
        name, view = reference.text, fields.view.name
        if reference.form is Form.VALUE:
            # Looker's docs: a field named "value" is used wherever its view says {{ value }}
            if fields.key_of("value"):
                self._answer(source, reference, self._lookup(view, "value", reference), name)
            return
        aliases = {view}.union(*(explore.view_of for explore, _ in self.uses.get(view, [])))
        # The docs have view._in_query, but not field._in_query
        if reference.form is Form.UNKNOWN or (name not in aliases and fields.key_of(name)):
            self._undocumented(reference)
        else:
            self._scoped(fields, block, source, reference, name, "")

    def _scoped(
        self,
        fields: ViewFields,
        block: ResolvedBlock | None,
        source: str,
        reference: Reference,
        *path: str,
    ) -> None:
        """A name that starts with a view, so its meaning depends on the explore."""
        view, (alias, name) = fields.view, path
        uses = self.uses.get(view.name, [])
        if not uses:
            if alias == view.name:
                answer = self._in_view(alias, name, reference)
                self._answer(source, reference, answer, reference.text)
            elif not view.extension_required:
                message = (
                    f"'{reference.text}' cannot be linked, because no explore uses view "
                    "{places}. The name of a view in a reference depends on the explore"
                )
                self._problem("LKML-I004", reference, message, view.name)
            return
        names = fields.names_from(block) if block else None
        is_set = self.nodes[source].kind == "set"
        answers: dict[_Answer, set[str]] = defaultdict(set)
        for explore, own_alias in uses:
            answer = self._in_explore(explore, alias, name, reference)
            if answer.target or names is None or explore.includes(own_alias, names):
                answers[answer].add(explore.explore.name)
        if is_set and any(answer.target for answer in answers):
            # It only has to work in the explores where the set is used
            answers = {answer: found for answer, found in answers.items() if answer.target}
        everywhere = len(answers) == 1 and len(next(iter(answers.values()))) == len(
            {explore.explore.name for explore, _ in uses}
        )
        for answer, found_in in answers.items():
            only_in = None if everywhere else found_in
            self._answer(
                source, reference, answer, reference.text, only_in=only_in, found_in=found_in
            )

    def _suggestion(self, block: ResolvedBlock, source: str, reference: Reference) -> None:
        """``suggest_dimension`` with ``suggest_explore``: the name belongs to that explore."""
        explore = param(block.items, "suggest_explore") or ""
        alias, _, name = reference.text.rpartition(".")
        if explore not in self.explores:
            self._missing(source, "references", "explore", explore, reference.origin)
        elif not alias:
            self._unclear(reference, "without a view name when suggest_explore is set")
        else:
            answer = self._in_explore(self.explores[explore], alias, name, reference)
            self._answer(source, reference, answer, reference.text, found_in={explore})

    def _explore_reference(
        self, names: ExploreNames, source: str, reference: Reference, scope: str | None
    ) -> None:
        if reference.form is Form.UNKNOWN:
            self._undocumented(reference)
            return
        if reference.form is Form.VALUE or (reference.text == rules.ALL_FIELDS and not scope):
            return
        if reference.form is Form.SET and "." not in reference.text and not scope:
            # In an explore, "view*" is every field of that view
            reference = replace(reference, text=reference.text[:-1], form=Form.WHOLE_VIEW)
        if reference.form in (Form.VIEW, Form.WHOLE_VIEW):
            answer = self._in_explore(names, reference.text, "", reference)
            found_in = {names.explore.name}
            self._answer(source, reference, answer, reference.text, found_in=found_in)
            return
        if self._table_reference(source, reference.kind, reference):
            return
        alias, _, name = reference.text.rpartition(".")
        alias = alias or scope or ""
        if not alias:
            self._unclear(reference, "without a view name in an explore")
            return
        answer = self._in_explore(names, alias, name, reference)
        self._answer(source, reference, answer, f"{alias}.{name}", found_in={names.explore.name})

    def _in_explore(
        self, names: ExploreNames, alias: str, name: str, reference: Reference
    ) -> _Answer:
        # A view's own name does not work when it is joined under another one
        view = names.view_of.get(alias)
        if view is None:
            return _Answer(None, f"there is no view or join named '{alias}'")
        if view not in self.views:
            return _Answer(None)  # already reported at the join
        return self._in_view(view, name, reference)

    def _in_view(self, view: str, name: str, reference: Reference) -> _Answer:
        if reference.form in (Form.VIEW, Form.WHOLE_VIEW):
            return _Answer(self._id("view", view))
        return self._lookup(view, name, reference)

    def _lookup(self, view: str, name: str, reference: Reference) -> _Answer:
        fields = self.views[view]
        if reference.form is Form.SET:
            return self._lookup_set(fields, name, reference)
        key = fields.key_of(name)
        if key:
            return _Answer(self._id("view", view, key, name))
        if name in fields.groups:
            if reference.via == "order_by_field":
                return _Answer(self._id("view", view, "dimension_group", name))
            return _Answer(None, f"'{name}' is a dimension group, so it needs a timeframe")
        if fields.is_unclear(name):
            self._unclear(reference, "for this dimension group")
            return _Answer(None)
        return _Answer(None, f"view '{view}' has no field '{name}'", no_field=True)

    def _lookup_set(self, fields: ViewFields, name: str, reference: Reference) -> _Answer:
        view, set_name = fields.view.name, name.removesuffix("*")
        if name == rules.ALL_FIELDS:
            self._unclear(reference, "outside the fields of an explore")
            return _Answer(None)
        if set_name in fields.sets:
            return _Answer(self._id("view", view, "set", set_name))
        return _Answer(None, f"view '{view}' has no set '{set_name}'")

    def _table_reference(self, source: str, kind: str, reference: Reference) -> bool:
        view, _, last = reference.text.rpartition(".")
        if last != rules.SQL_TABLE_NAME or not view:
            return False
        if view in self.views:
            self._add(source, kind, self._id("view", view), reference)
        elif reference.in_sql_comment:
            self._unclear(reference, "in a SQL comment")
        else:
            self._missing(source, kind, "view", view, reference.origin)
        return True

    def _answer(  # noqa: PLR0913
        self,
        source: str,
        reference: Reference,
        answer: _Answer,
        name: str,
        *,
        only_in: set[str] | None = None,
        found_in: Iterable[str] = (),
    ) -> None:
        """Add the link, or an unresolved link and its problem."""
        if answer.target:
            # {{ id._value }} in the field "id" is about the field itself, and it can list itself
            about_itself = reference.is_liquid or reference.via == "drill_fields"
            if answer.target != source or not about_itself:
                self._add(source, reference.kind, answer.target, reference, only_in)
            return
        if self._is_template(source):
            return
        lookml = not reference.is_liquid
        if lookml and reference.in_sql_comment and answer.missing:
            self._unclear(reference, "in a SQL comment")
            return
        whole = {Form.VIEW: "view", Form.WHOLE_VIEW: "view", Form.SET: "set"}
        what = whole.get(reference.form, "field")
        target = f"{self.id}.unresolved:{what}:{name}"
        self._node(target, "unresolved", name, self.id, (), origin="unresolved")
        self._add(source, reference.kind, target, reference, only_in, resolved=False)
        if not answer.missing:
            return
        # In Liquid, Looker is only known to warn about view.field._in_query without the field
        broken = lookml or (reference.form is Form.IN_QUERY and answer.no_field)
        code = "LKML-W001" if broken else "LKML-I001"
        problem = "is a broken link" if broken else "in Liquid cannot be linked"
        message = f"'{reference.text}' {problem}: {answer.missing}"
        places = sorted(found_in)
        if not places:
            self._problem(code, reference, message, "")
        for place in places:
            self._problem(code, reference, message + " in {places}", place)

    def _add(  # noqa: PLR0913
        self,
        source: str,
        kind: str,
        target: str,
        reference: Reference,
        only_in: set[str] | None = None,
        *,
        resolved: bool = True,
    ) -> None:
        self._link(source, kind, target, reference.origin, resolved=resolved)
        link = self.links[source, kind, target]
        link.via.add(reference.via)
        link.commented = link.commented and reference.in_sql_comment
        link.excluded = link.excluded and reference.excluded
        link.conditional = link.conditional and reference.kind == "conditional_ref"
        if only_in is None:
            link.explores = None
        elif link.explores is not None:
            link.explores |= only_in

    # --- building blocks ---

    def _id(self, *parts: str) -> str:
        """``_id("view", "a", "dimension", "b")`` -> ``model:m.view:a.dimension:b``"""
        pairs = zip(parts[::2], parts[1::2], strict=True)
        return ".".join([self.id, *(f"{kind}:{name}" for kind, name in pairs)])

    def _node(  # noqa: PLR0913
        self,
        node_id: str,
        kind: str,
        name: str,
        parent: str | None,
        locations: tuple[Origin, ...],
        *,
        origin: str = "defined",
        attrs: Attrs | None = None,
        definition: Definition | None = None,
    ) -> None:
        node = Node(node_id, kind, name, parent, origin, locations, attrs or {}, definition or {})
        self.nodes.setdefault(node_id, node)

    def _link(  # noqa: PLR0913
        self,
        source: str,
        kind: str,
        target: str,
        origin: Origin,
        *,
        ordinal: int = 0,
        resolved: bool = True,
    ) -> None:
        link = self.links.setdefault((source, kind, target), _Link(resolved, ordinal))
        link.locations.add(origin)

    def _is_template(self, node_id: str) -> bool:
        """Whether a node is in an ``extension: required`` object, which may be incomplete."""
        node = self.nodes[node_id]
        while node.parent and node.parent != self.id:
            node = self.nodes[node.parent]
        return bool(node.attrs.get("extension_required"))

    def _missing(self, source: str, kind: str, what: str, name: str, origin: Origin) -> None:
        if self._is_template(source):
            return
        target = f"{self.id}.unresolved:{what}:{name}"
        self._node(target, "unresolved", name, self.id, (), origin="unresolved")
        self._link(source, kind, target, origin, resolved=False)
        message = f"{what.capitalize()} '{name}' is not in model '{self.model.name}'"
        self._report("LKML-W001", origin, message)

    def _undocumented(self, reference: Reference) -> None:
        message = (
            f"'{reference.text}' in Liquid is not a form that Looker's documentation describes, "
            "so it is not linked"
        )
        self._problem("LKML-I001", reference, message, "")

    def _unclear(self, reference: Reference, where: str) -> None:
        message = (
            f"Looker's documentation does not say what '{reference.text}' means {where}, "
            "so it is not linked"
        )
        self._problem("LKML-I003", reference, message, "")

    def _problem(self, code: str, reference: Reference, message: str, place: str) -> None:
        origin = reference.origin
        self.problems[code, origin.file, origin.start_line, message].add(place)

    def report_problems(self) -> None:
        for (code, file, line, message), places in self.problems.items():
            origin = Origin("", file, line, line)
            self._report(code, origin, message.replace("{places}", _some(sorted(places))))

    def _report(self, code: str, origin: Origin, message: str) -> None:
        severity = {"E": Severity.ERROR, "W": Severity.WARNING, "I": Severity.INFO}[code[5]]
        self.diagnostics.add(Diagnostic(code, severity, origin.file, origin.start_line, message))


def _some(names: list[str], limit: int = 5) -> str:
    shown = ", ".join(f"'{name}'" for name in names[:limit])
    return shown + (f" and {len(names) - limit} more" if len(names) > limit else "")


def _own(origins: tuple[Origin, ...], owner: str) -> tuple[Origin, ...]:
    """The places inside the object itself, or the winning inherited one."""
    return tuple(o for o in origins if o.owner == owner) or origins[-1:]


def _attrs(items: tuple[Resolved, ...]) -> Attrs:
    attrs: Attrs = {}
    sql: list[tuple[str, str]] = []
    for item in items:
        if not isinstance(item, ResolvedParam):
            continue
        if item.key in _FLAGS:
            attrs[item.key] = item.value == "yes"
        elif item.key in _TEXTS:
            attrs[item.key] = item.value
        elif item.key.startswith("sql"):
            sql.append((item.key, without_comments(item.value)))
    if sql:
        text = json.dumps(sorted(sql))
        attrs["sql_hash"] = hashlib.sha256(text.encode()).hexdigest()[:16]
    return attrs


def _title(items: tuple[Resolved, ...]) -> Attrs:
    title = param(items, "title")
    return {"label": title} if title else {}


def _is_filled(item: Resolved) -> bool:
    if isinstance(item, ResolvedBlock):
        return bool(item.items)
    return bool(item.value if isinstance(item, ResolvedParam) else item.values)


def _overrides(parent: ResolvedBlock, child: ResolvedBlock) -> list[str]:
    """Parameters whose value in the child no longer contains the parent's."""
    keys = {item.key for item in child.items}
    found: list[str] = []
    for key in sorted(keys):
        old = [i for i in parent.items if i.key == key]
        new = [i for i in child.items if i.key == key]
        kept = {o for item in new for o in item.origins}
        if new != old and (not old or any(not set(i.origins) <= kept for i in old)):
            found.append(key)
    return found
