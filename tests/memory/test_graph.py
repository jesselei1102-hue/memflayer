"""Memory graph index: parse, record, confirm, activate, query, export."""

from __future__ import annotations

from pathlib import Path

import yaml

from memory import (
    activate_graph,
    confirm_graph_item,
    export_graph_markdown,
    load_hot_set,
    parse_graph,
    query_graph,
    record_edge,
    record_entity,
    record_entry,
    select_facts_as_of,
)
from memory.__main__ import main as memory_main

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_GRAPH = ROOT / "template" / "memory" / "graph.yaml"


def test_parse_graph_reads_empty_stub() -> None:
    graph = parse_graph(TEMPLATE_GRAPH)

    assert graph.entities == ()
    assert graph.edges == ()


def test_human_entity_and_edge_are_active(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    path.write_text("entities: []\nedges: []\n", encoding="utf-8")

    entity = record_entity(
        path,
        id="sample-model",
        label="sample model",
        author="human",
        created_at="2026-09-18T00:00:00+00:00",
        tags=("revit", "sample"),
        fact_ids=("sample-length-mm",),
    )
    edge = record_edge(
        path,
        id="e-sample-uses-mm",
        from_id="sample-model",
        to_id="length-unit",
        rel="uses",
        author="human",
        created_at="2026-09-18T00:00:00+00:00",
        note="length unit on this model",
    )

    assert entity.status == "active"
    assert edge.status == "active"
    loaded = parse_graph(path)
    assert loaded.entities == (entity,)
    assert loaded.edges == (edge,)
    on_disk = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert on_disk["edges"][0]["from"] == "sample-model"
    assert on_disk["edges"][0]["to"] == "length-unit"


def test_agent_graph_items_stay_proposed_until_confirmed(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    path.write_text("entities: []\nedges: []\n", encoding="utf-8")
    record_entity(
        path,
        id="client-x",
        label="Client X",
        author="agent",
        created_at="2026-09-18T00:00:00+00:00",
    )

    assert parse_graph(path).entities[0].status == "proposed"
    confirmed = confirm_graph_item(path, kind="entity", id="client-x")
    assert confirmed.status == "active"
    assert parse_graph(path).entities[0].status == "active"


def _seed_three_entities(path: Path) -> None:
    path.write_text("entities: []\nedges: []\n", encoding="utf-8")
    record_entity(
        path,
        id="sample-model",
        label="sample model",
        author="human",
        created_at="2026-09-16T00:00:00+00:00",
        tags=("revit", "sample"),
        fact_ids=("sample-length-mm",),
    )
    record_entity(
        path,
        id="client-x",
        label="Client X",
        author="human",
        created_at="2026-09-17T00:00:00+00:00",
        tags=("client",),
        fact_ids=("client-name",),
    )
    record_entity(
        path,
        id="quota",
        label="Daily quota",
        author="human",
        created_at="2026-09-18T00:00:00+00:00",
        tags=("billing",),
        fact_ids=("daily-quota",),
    )
    record_edge(
        path,
        id="e-client-owns-model",
        from_id="client-x",
        to_id="sample-model",
        rel="owns",
        author="human",
        created_at="2026-09-17T00:00:00+00:00",
    )


def test_activate_graph_ranks_direct_hint_match_above_spread_neighbour(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)

    activation = activate_graph(path, task_hints=("revit",), k=20)

    # sample-model matches the hint directly; client-x is pulled in one hop along
    # e-client-owns-model and must rank below it. quota is unreachable.
    assert [line.entity_id for line in activation.lines] == ["sample-model", "client-x"]
    assert "sample model" in activation.lines[0].line
    assert "sample-length-mm" in activation.lines[0].line
    assert activation.lines[0].hops == 0
    assert activation.lines[1].hops == 1
    assert activation.lines[0].score > activation.lines[1].score
    assert [edge.id for edge in activation.edges] == ["e-client-owns-model"]
    assert activation.truncated is False


def test_activate_graph_without_hops_ignores_edges(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)

    activation = activate_graph(path, task_hints=("revit",), k=20, hops=0)

    assert [line.entity_id for line in activation.lines] == ["sample-model"]


def test_activate_graph_damps_hub_contributions(tmp_path: Path) -> None:
    """A neighbour reached through a hub gets less than one reached directly."""
    path = tmp_path / "graph.yaml"
    path.write_text("entities: []\nedges: []\n", encoding="utf-8")
    stamp = "2026-09-18T00:00:00+00:00"
    record_entity(path, id="seed", label="Seed", author="human", created_at=stamp, tags=("topic",))
    record_entity(path, id="quiet", label="Quiet", author="human", created_at=stamp)
    record_entity(path, id="hub", label="Hub", author="human", created_at=stamp)
    for index in range(5):
        record_entity(
            path, id=f"noise{index}", label=f"Noise {index}", author="human", created_at=stamp
        )
        record_edge(
            path,
            id=f"e-hub-noise{index}",
            from_id="hub",
            to_id=f"noise{index}",
            rel="about",
            author="human",
            created_at=stamp,
        )
    record_edge(
        path, id="e-seed-hub", from_id="seed", to_id="hub", rel="about",
        author="human", created_at=stamp,
    )
    record_edge(
        path, id="e-seed-quiet", from_id="seed", to_id="quiet", rel="about",
        author="human", created_at=stamp,
    )

    # two hops here, to reach the hub's neighbours; the default is one
    activation = activate_graph(path, task_hints=("topic",), k=20, hops=2)
    scores = {line.entity_id: line.score for line in activation.lines}

    assert scores["seed"] == max(scores.values())
    # quiet (degree 1) and hub (degree 6) are both one hop from seed; the hub is damped.
    assert scores["quiet"] > scores["hub"]
    # the hub's own neighbours stay far below the directly linked entity.
    assert scores["noise0"] < scores["quiet"]


def test_activate_graph_warns_on_edges_with_missing_endpoints(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    path.write_text("entities: []\nedges: []\n", encoding="utf-8")
    stamp = "2026-09-18T00:00:00+00:00"
    record_entity(path, id="live", label="Live", author="human", created_at=stamp, tags=("keep",))
    record_edge(
        path,
        id="e-dangling",
        from_id="live",
        to_id="gone",
        rel="uses",
        author="human",
        created_at=stamp,
    )

    activation = activate_graph(path, task_hints=("keep",), k=20)

    assert [line.entity_id for line in activation.lines] == ["live"]
    assert activation.warning is not None
    assert "e-dangling" in activation.warning


def test_activate_graph_includes_incident_edges_among_activated(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)

    activation = activate_graph(path, task_hints=("client", "revit"), k=20)

    assert {line.entity_id for line in activation.lines} == {"sample-model", "client-x"}
    assert [edge.id for edge in activation.edges] == ["e-client-owns-model"]


def test_activate_graph_caps_k(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)

    capped = activate_graph(path, task_hints=("revit", "client", "billing"), k=2)
    assert len(capped.lines) == 2
    assert capped.truncated is True
    assert capped.warning is not None


def test_activate_graph_returns_nothing_when_no_hint_matches(tmp_path: Path) -> None:
    """No more filling K with the newest entities (2026-12-03): in the learning workspace
    every task got the same twenty, XCS236 ones for an XCS229 question."""
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)

    for hints in (("no-such-topic",), ()):
        activation = activate_graph(path, task_hints=hints, k=2)
        assert activation.lines == ()
        assert activation.edges == ()
        assert activation.warning is None


def test_activate_graph_goes_one_hop_by_default(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    path.write_text("entities: []\nedges: []\n", encoding="utf-8")
    for name in ("alpha", "beta", "gamma"):
        record_entity(path, id=name, label=name, author="human",
                      created_at="2026-09-16T00:00:00+00:00")
    for a, b in (("alpha", "beta"), ("beta", "gamma")):
        record_edge(path, id=f"{a}-{b}", from_id=a, to_id=b, rel="next", author="human",
                    created_at="2026-09-16T00:00:00+00:00")

    activation = activate_graph(path, task_hints=("alpha",))

    assert {line.entity_id for line in activation.lines} == {"alpha", "beta"}
    assert [edge.id for edge in activation.edges] == ["alpha-beta"]


def test_activate_graph_matches_linked_fact_text(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)

    activation = activate_graph(
        path, task_hints=("mm",), fact_text={"sample-length-mm": "Length unit is mm."}
    )

    assert activation.lines[0].entity_id == "sample-model"
    assert activation.lines[0].hops == 0
    assert activation.lines[0].matched == ("mm",)
    # the hint is not in any id, label or tag, so without the Fact text nothing matches
    assert activate_graph(path, task_hints=("unit",)).lines == ()


def test_activate_graph_skips_proposed_and_retired(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    path.write_text("entities: []\nedges: []\n", encoding="utf-8")
    record_entity(
        path,
        id="live",
        label="Live entity",
        author="human",
        created_at="2026-09-18T00:00:00+00:00",
        tags=("keep",),
    )
    record_entity(
        path,
        id="draft",
        label="Draft entity",
        author="agent",
        created_at="2026-09-18T00:00:00+00:00",
        tags=("keep",),
    )

    activation = activate_graph(path, task_hints=("keep",), k=20)
    assert [line.entity_id for line in activation.lines] == ["live"]


def test_query_graph_filters_by_tag_fact_rel_and_neighborhood(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)

    by_tag = query_graph(path, tag="revit")
    assert [entity.id for entity in by_tag.entities] == ["sample-model"]

    by_fact = query_graph(path, fact_id="client-name")
    assert [entity.id for entity in by_fact.entities] == ["client-x"]

    by_rel = query_graph(path, rel="owns")
    assert [edge.id for edge in by_rel.edges] == ["e-client-owns-model"]
    assert {entity.id for entity in by_rel.entities} == {"client-x", "sample-model"}

    neighborhood = query_graph(path, entity_id="client-x")
    assert {entity.id for entity in neighborhood.entities} == {"client-x", "sample-model"}
    assert [edge.id for edge in neighborhood.edges] == ["e-client-owns-model"]


def test_export_graph_markdown_writes_mermaid_from_yaml(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)
    destination = tmp_path / "graph.md"

    written = export_graph_markdown(path, destination=destination)

    assert written == destination
    text = destination.read_text(encoding="utf-8")
    assert text.startswith("<!-- generated from memory/graph.yaml; do not edit as truth -->")
    assert "```mermaid" in text
    assert "sample-model" in text
    assert "client-x" in text
    assert "owns" in text
    assert "quota" in text


def test_load_hot_set_includes_graph_activation_when_graph_yaml_present(tmp_path: Path) -> None:
    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    record_entry(
        memory_dir / "sample-length-mm.yaml",
        id="sample-length-mm",
        rule="Length unit is mm.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )
    graph_path = memory_dir / "graph.yaml"
    _seed_three_entities(graph_path)

    hot = load_hot_set(
        memory_dir,
        run_scope="project",
        task_hints=("revit",),
        as_of="2026-09-18T12:00:00+00:00",
    )

    assert [entry.id for entry in hot.facts] == ["sample-length-mm"]
    assert hot.graph_activation is not None
    assert [line.entity_id for line in hot.graph_activation.lines] == ["sample-model", "client-x"]
    assert hot.graph_activation.lines[0].hops == 0
    assert hot.graph_activation.lines[1].hops == 1


def test_load_hot_set_does_not_seed_from_every_loaded_fact(tmp_path: Path) -> None:
    """Every active Fact is loaded, so seeding from them activated every linked entity."""
    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    record_entry(
        memory_dir / "sample-length-mm.yaml",
        id="sample-length-mm",
        rule="Length unit is mm.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )
    _seed_three_entities(memory_dir / "graph.yaml")

    hot = load_hot_set(memory_dir, run_scope="project")
    assert hot.graph_activation is not None
    assert hot.graph_activation.lines == ()

    # the loaded Fact's text still lets a hint find the entity it links to
    hot = load_hot_set(memory_dir, run_scope="project", task_hints=("mm",))
    assert hot.graph_activation.lines[0].entity_id == "sample-model"


def test_export_graph_cli_writes_markdown(tmp_path: Path) -> None:
    path = tmp_path / "graph.yaml"
    _seed_three_entities(path)
    out = tmp_path / "graph.md"

    code = memory_main(["export-graph", str(path), str(out)])

    assert code == 0
    assert out.is_file()
    assert "```mermaid" in out.read_text(encoding="utf-8")



def test_load_hot_set_without_graph_file_has_no_activation(tmp_path: Path) -> None:
    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    record_entry(
        memory_dir / "unit.yaml",
        id="unit-mm",
        rule="Length unit is mm.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )

    hot = load_hot_set(memory_dir, run_scope="project")

    assert hot.graph_activation is None


def test_select_facts_as_of_skips_graph_yaml(tmp_path: Path) -> None:
    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    record_entry(
        memory_dir / "unit.yaml",
        id="unit-mm",
        rule="Length unit is mm.",
        scope="project",
        author="human",
        created_at="2026-09-15T10:00:00+00:00",
        source_run="run-1",
    )
    (memory_dir / "graph.yaml").write_text("entities: []\nedges: []\n", encoding="utf-8")

    selected = select_facts_as_of(
        memory_dir, run_scope="project", as_of="2026-09-18T00:00:00+00:00"
    )
    assert [entry.id for entry in selected.facts] == ["unit-mm"]



