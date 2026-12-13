"""The graph and Episode write paths, and the links Facts keep when they change."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from memory import load_hot_set, parse_graph, record_entity
from memory.__main__ import main as memory_main
from memory.graph import repoint_fact_ids
from memory.lifecycle import parse_episode, promote_episode, propose_episode, remember_fact
from memory.lint import lint_workspace
from memory.review import collect_pending

_T1 = datetime(2026, 9, 21, 16, 0, 0, tzinfo=UTC)
_T2 = datetime(2026, 9, 22, 9, 0, 0, tzinfo=UTC)


def _ws(tmp_path: Path) -> Path:
    (tmp_path / "memory" / "episodes").mkdir(parents=True)
    (tmp_path / "Goal.md").write_text("# Goal\n\nGeneral.\n", encoding="utf-8")
    return tmp_path


def _run(ws: Path, *args: str) -> int:
    return memory_main([*args, "--workspace", str(ws)])


def _graph(ws: Path):  # type: ignore[no-untyped-def]
    return parse_graph(ws / "memory" / "graph.yaml")


# --- link (the operator said it) -------------------------------------------


def test_link_creates_both_ends_and_the_edge_active(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)

    assert _run(ws, "link", "Acme", "owns", "Riverside model") == 0

    graph = _graph(ws)
    assert {e.label: e.status for e in graph.entities} == {
        "Acme": "active",
        "Riverside model": "active",
    }
    [edge] = graph.edges
    assert (edge.from_id, edge.rel, edge.to_id, edge.status) == (
        "acme", "owns", "riverside-model", "active",
    )
    assert collect_pending(ws) == ()
    out = capsys.readouterr().out
    assert "linked:" in out and "created: entity:acme" in out


def test_the_linked_things_reach_the_hot_set(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    _run(ws, "link", "Acme", "owns", "Riverside model")

    hot = load_hot_set(ws / "memory", run_scope="project", task_hints=("acme",))

    assert hot.graph_activation is not None
    assert {line.entity_id for line in hot.graph_activation.lines} == {"acme", "riverside-model"}


def test_an_existing_thing_is_found_by_label_not_duplicated(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    _run(ws, "link", "Acme", "owns", "Riverside model")

    _run(ws, "link", "  acme ", "commissioned", "Harbour study")

    assert sorted(e.id for e in _graph(ws).entities) == ["acme", "harbour-study", "riverside-model"]


def test_linking_the_same_thing_twice_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    _run(ws, "link", "Acme", "owns", "Riverside model")
    capsys.readouterr()

    _run(ws, "link", "acme", "owns", "riverside model")

    assert "already linked:" in capsys.readouterr().out
    assert len(_graph(ws).edges) == 1


def test_a_thing_cannot_be_linked_to_itself(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)

    assert _run(ws, "link", "Acme", "owns", "ACME") == 1
    assert "two different things" in capsys.readouterr().err


def test_a_relationship_reads_as_labels_wherever_a_person_judges_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Chinese label's id is a hash; the operator confirms a sentence, not an id."""
    ws = _ws(tmp_path)

    _run(ws, "propose", "edge", "客户甲", "拥有", "河滨模型")
    out = capsys.readouterr().out
    assert "客户甲 拥有 河滨模型" in out and "x-" not in out.split("—", 1)[1].split("\n")[0]

    _run(ws, "review")
    assert "客户甲 拥有 河滨模型" in capsys.readouterr().out


def test_chinese_labels_stay_readable_in_the_file_and_get_stable_ids(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    _run(ws, "link", "客户甲", "拥有", "河滨模型")

    text = (ws / "memory" / "graph.yaml").read_text(encoding="utf-8")
    assert "客户甲" in text and "\\u" not in text
    ids = {e.label: e.id for e in _graph(ws).entities}
    assert ids == {"客户甲": "客户甲", "河滨模型": "河滨模型"}
    assert [e.id for e in _graph(ws).edges] == ["客户甲--拥有--河滨模型"]
    _run(ws, "link", "客户甲", "委托", "码头研究")
    assert {e.label: e.id for e in _graph(ws).entities}["客户甲"] == ids["客户甲"]


def test_the_operator_promotes_what_the_agent_proposed(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    _run(ws, "propose", "edge", "Acme", "owns", "Riverside model")
    assert {e.status for e in _graph(ws).entities} == {"proposed"}

    _run(ws, "link", "Acme", "owns", "Riverside model")

    graph = _graph(ws)
    assert {e.status for e in graph.entities} == {"active"}
    assert [e.status for e in graph.edges] == ["active"]


# --- propose (the agent inferred it) ---------------------------------------


def test_a_proposed_edge_and_its_new_ends_all_wait(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    assert _run(ws, "propose", "edge", "Acme", "owns", "Riverside model") == 0

    assert {(p.kind, p.id) for p in collect_pending(ws)} == {
        ("edge", "acme--owns--riverside-model"),
        ("entity", "acme"),
        ("entity", "riverside-model"),
    }
    hot = load_hot_set(ws / "memory", run_scope="project", task_hints=("acme",))
    # Nothing confirmed, so no active entity: the hot set leaves the graph out.
    assert hot.graph_activation is None


def test_confirming_the_proposals_activates_them(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    _run(ws, "propose", "edge", "Acme", "owns", "Riverside model")

    for item in ("entity:acme", "entity:riverside-model", "edge:acme--owns--riverside-model"):
        assert _run(ws, "review", "--confirm", item) == 0

    assert collect_pending(ws) == ()
    hot = load_hot_set(ws / "memory", run_scope="project", task_hints=("acme",))
    assert hot.graph_activation is not None
    assert {line.entity_id for line in hot.graph_activation.lines} == {"acme", "riverside-model"}


def test_the_agent_never_overwrites_what_is_already_on_record(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    _run(ws, "link", "Acme", "owns", "Riverside model")

    _run(ws, "propose", "edge", "Acme", "owns", "Riverside model")
    _run(ws, "propose", "entity", "acme")

    graph = _graph(ws)
    assert [e.status for e in graph.edges] == ["active"]
    assert {e.status for e in graph.entities} == {"active"}


def test_a_rejected_proposal_is_not_proposed_again(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    _run(ws, "propose", "entity", "Acme")
    _run(ws, "review", "--reject", "entity:acme")

    _run(ws, "propose", "entity", "Acme")

    assert collect_pending(ws) == ()


def test_an_entity_may_only_link_facts_that_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    fact = remember_fact(ws / "memory", rule="Acme is the client.", now=_T1).entry

    assert _run(ws, "propose", "entity", "Acme", "--fact", "nope") == 1
    assert "no such Fact" in capsys.readouterr().err
    assert _run(ws, "propose", "entity", "Acme", "--fact", fact.id) == 0
    assert _graph(ws).entity("acme").fact_ids == (fact.id,)  # type: ignore[union-attr]


# --- facts and the links they keep -----------------------------------------


def test_a_replaced_fact_takes_its_links_with_it(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    old = remember_fact(ws / "memory", rule="On lesson 1.", fact_key="progress", now=_T1).entry
    record_entity(
        ws / "memory" / "graph.yaml",
        id="course",
        label="Course",
        author="human",
        created_at="2026-09-21T10:00:00+00:00",
        fact_ids=(old.id,),
    )

    new = remember_fact(ws / "memory", rule="On lesson 2.", fact_key="progress", now=_T2).entry

    assert _graph(ws).entity("course").fact_ids == (new.id,)  # type: ignore[union-attr]
    assert not [f for f in lint_workspace(ws).findings if f.code == "entity-links-retired-fact"]


def test_forgetting_a_fact_unlinks_it(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    fact = remember_fact(ws / "memory", rule="Acme is the client.", now=_T1).entry
    record_entity(
        ws / "memory" / "graph.yaml",
        id="acme",
        label="Acme",
        author="human",
        created_at="2026-09-21T10:00:00+00:00",
        fact_ids=(fact.id,),
    )

    assert _run(ws, "forget", f"fact:{fact.id}") == 0

    assert _graph(ws).entity("acme").fact_ids == ()  # type: ignore[union-attr]


def test_lint_catches_a_link_to_a_retired_fact_that_slipped_through(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    fact = remember_fact(ws / "memory", rule="Acme is the client.", now=_T1).entry
    record_entity(
        ws / "memory" / "graph.yaml",
        id="acme",
        label="Acme",
        author="human",
        created_at="2026-09-21T10:00:00+00:00",
        fact_ids=(fact.id,),
    )
    from memory import parse_entry, retire_entry

    retire_entry(ws / "memory" / f"{fact.id}.yaml")  # bypasses `forget`, as a hand edit would
    assert parse_entry(ws / "memory" / f"{fact.id}.yaml").status == "retired"

    report = lint_workspace(ws)

    [finding] = [f for f in report.findings if f.code == "entity-links-retired-fact"]
    assert finding.group == "hygiene"


def test_repointing_is_a_no_op_without_a_graph(tmp_path: Path) -> None:
    assert repoint_fact_ids(tmp_path / "graph.yaml", {"a": "b"}) == 0


# --- Episodes ---------------------------------------------------------------


def test_an_episode_waits_and_is_never_loaded(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    assert _run(ws, "propose", "episode", "Client changed the deadline to March.") == 0

    [item] = collect_pending(ws)
    assert item.kind == "episode"
    assert load_hot_set(ws / "memory", run_scope="project").facts == ()


def test_the_same_episode_is_not_noted_twice(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    propose_episode(ws / "memory", rule="Client changed the deadline.", now=_T1)

    again = propose_episode(ws / "memory", rule="client changed  the deadline.", now=_T2)

    assert again.existing is True
    assert len(list((ws / "memory" / "episodes").glob("*.yaml"))) == 1


def test_promoting_an_episode_proposes_a_fact_and_marks_it(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    noted = propose_episode(
        ws / "memory", rule="Client changed the deadline.", observed_at="2026-09-20T10:00:00+00:00"
    )

    assert _run(ws, "promote", noted.episode.id, "The deadline is in March.") == 0

    episode = parse_episode(noted.path)
    fact_id = episode.promoted_to
    assert fact_id
    [item] = [p for p in collect_pending(ws) if p.kind == "fact"]
    assert item.id == fact_id
    assert load_hot_set(ws / "memory", run_scope="project").facts == ()  # still not remembered
    memory_main(["review", "--confirm", f"fact:{fact_id}", "--workspace", str(ws)])
    assert [f.rule for f in load_hot_set(ws / "memory", run_scope="project").facts] == [
        "The deadline is in March."
    ]


def test_an_episode_can_only_be_promoted_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    noted = propose_episode(ws / "memory", rule="Client changed the deadline.", now=_T1)
    promote_episode(ws / "memory", noted.episode.id, rule="The deadline is in March.", now=_T1)

    assert _run(ws, "promote", f"episode:{noted.episode.id}", "It moved again.") == 1
    assert "already promoted" in capsys.readouterr().err


def test_promoting_something_unknown_or_retired_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _ws(tmp_path)
    noted = propose_episode(ws / "memory", rule="Client changed the deadline.", now=_T1)
    memory_main(["review", "--reject", f"episode:{noted.episode.id}", "--workspace", str(ws)])

    assert _run(ws, "promote", "episode:nope", "x") == 1
    assert "not found" in capsys.readouterr().err
    assert _run(ws, "promote", noted.episode.id, "x") == 1
    assert "retired" in capsys.readouterr().err


def test_promoting_a_sentence_already_on_record_changes_nothing(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    remember_fact(ws / "memory", rule="The deadline is in March.", now=_T1)
    noted = propose_episode(ws / "memory", rule="Client changed the deadline.", now=_T1)

    result = promote_episode(
        ws / "memory", noted.episode.id, rule="the deadline is in march.", now=_T2
    )

    assert result.existing is True
    assert parse_episode(noted.path).promoted_to is None


# --- files an operator opens ------------------------------------------------


def test_chinese_facts_are_readable_in_the_file(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    _run(
        ws,
        "remember",
        "我第一课 Agent Overview 学完了",
        "--said",
        "我第一课 Agent Overview 学完了",
        "--fact-key",
        "课程进度",
    )

    [path] = list((ws / "memory").glob("*.yaml"))
    text = path.read_text(encoding="utf-8")
    assert "我第一课" in text and "\\u" not in text
    assert path.name.startswith("课程进度-")  # readable, and still only letters, digits, dashes


def test_a_fact_key_can_not_escape_the_memory_directory(tmp_path: Path) -> None:
    ws = _ws(tmp_path)

    _run(ws, "remember", "Anything.", "--said", "Anything.", "--fact-key", "../../evil")

    assert not (tmp_path.parent / "evil.yaml").exists()
    assert len(list((ws / "memory").glob("*.yaml"))) == 1


def test_an_edge_written_with_the_old_ascii_id_is_found_not_duplicated(tmp_path: Path) -> None:
    """0.3.4 and earlier slugged a Chinese relationship to a hash; linking again must find it."""
    from memory.text import legacy_slug

    ws = _ws(tmp_path)
    _run(ws, "link", "客户甲", "拥有", "河滨模型")
    graph_file = ws / "memory" / "graph.yaml"
    old_id = f"客户甲--{legacy_slug('拥有')}--河滨模型"
    graph_file.write_text(
        graph_file.read_text(encoding="utf-8").replace("客户甲--拥有--河滨模型", old_id),
        encoding="utf-8",
    )

    _run(ws, "link", "客户甲", "拥有", "河滨模型")

    assert [e.id for e in _graph(ws).edges] == [old_id]
