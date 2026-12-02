"""Part 5 — Build a knowledge graph in three layers.

  (a) deterministic  free, exact, from crawl metadata (no LLM):
        Page -IN_SECTION-> Section        Page -NEXT-> Page        Page -LINKS_TO-> Page
        Page -MENTIONS-> Symbol           Symbol -MEMBER_OF-> Object (Chart.load -> Chart)
  (b) llm            ontology-constrained triple extraction, one call per page (strong model):
        only ENTITY_TYPES and RELATIONS below are accepted; every triple must carry an evidence
        quote that really occurs in the page (cheap anti-hallucination check)
  (c) derived        computed from (a)+(b): Entity -MENTIONED_IN-> Page, Page -RELATED-> Page
  (stretch) similar  Entity -SIMILAR_TO-> Entity of the same type that co-occur on the same pages

    python -m kb.graph_build --no-llm      # layer (a) only, instant
    python -m kb.graph_build               # all layers (~110 strong calls, cached)

Outputs: out/graph.json (node-link), out/graph.graphml (Gephi/yEd), out/triples.jsonl.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict

import networkx as nx

from . import config, llm
from .crawl import load_pages

ENTITY_TYPES = ["Feature", "Method", "Option", "Event", "Library", "Mode", "Component", "Value"]
RELATIONS = {
    "REQUIRES": "X needs Y to work (dependency, prerequisite, call order)",
    "CONFIGURED_BY": "X is controlled or enabled by option/method Y",
    "DEFAULT_IS": "the default value or behaviour of X is Y",
    "ALTERNATIVE_TO": "Y can be used instead of X",
    "REPLACED_BY": "X was removed or deprecated and Y replaces it",
    "INCOMPATIBLE_WITH": "X does not work together with Y, or is ignored while Y is active",
    "IGNORES": "X does not take Y into account",
    "PART_OF": "X is a sub-feature or component of Y",
}
TRIPLE_FILE = config.OUT / "triples.jsonl"

EXTRACT_SYSTEM = f"""You extract a knowledge graph from one page of the Graph Nexus JavaScript SDK docs.
Allowed entity types: {", ".join(ENTITY_TYPES)}.
Allowed relations (use ONLY these):
{chr(10).join(f"- {r}: {d}" for r, d in RELATIONS.items())}
Reply with a JSON array and nothing else. Each item:
{{"head": "...", "head_type": "...", "relation": "...", "tail": "...", "tail_type": "...",
  "evidence": "<verbatim quote from the page, at most 25 words>"}}
Rules: at most 12 triples, most important first. Use canonical names: API calls as written in the
docs without parentheses (chart.layout, GraphNexus.mode), options by name (selfLinks), features by
their page name (map mode, 3D view, PDF export). Skip anything not stated on the page."""


# -------------------------------------------------------------------- helpers
def canon(name: str) -> str:
    """Normalise an entity name to a node id: 'Chart.layout()' -> 'chart.layout'."""
    name = re.sub(r"[`'\"]", "", name).strip()
    name = re.sub(r"\(.*?\)$", "", name).strip()
    return re.sub(r"\s+", " ", name).lower()


def evidence_ok(evidence: str, page_text: str, min_overlap: float = 0.7) -> bool:
    """True if the quote really comes from the page: exact substring (whitespace/case-insensitive)
    or at least `min_overlap` of its words appear in the page."""
    norm = lambda s: re.sub(r"\s+", " ", s.lower()).strip()
    ev, page = norm(evidence), norm(page_text)
    if len(ev) < 8:
        return False
    if ev in page:
        return True
    words = re.findall(r"[a-z0-9.]+", ev)
    page_words = set(re.findall(r"[a-z0-9.]+", page))
    return bool(words) and sum(w in page_words for w in words) / len(words) >= min_overlap


# ------------------------------------------------------------------ (a) layer
def deterministic_layer(g: nx.MultiDiGraph, pages: list[dict]) -> None:
    """Add Page, Section, Symbol and Object nodes and the five deterministic edge types.

    Node ids: "page:<slug>", "section:<name>", "sym:<Chart.load>", "obj:<Chart>".
    Node attributes: type (Page/Section/Symbol/Object), label; pages also get title and section.
    Edge attributes: relation, layer="deterministic", source=<page slug or "api">.
    Only add NEXT / LINKS_TO edges to pages that exist in `pages`.
    """
    # Part 5 — TODO: nodes + IN_SECTION, NEXT, LINKS_TO, MENTIONS, MEMBER_OF

    # Collect valid page slugs
    valid_slugs = {p["slug"] for p in pages}

    # Track symbols that already have MEMBER_OF edges
    processed_symbols = set()

    # Create all Page nodes first
    for page in pages:
        slug = page["slug"]

        g.add_node(
            f"page:{slug}",
            type="Page",
            label=page["title"],
            title=page["title"],
            section=page["section"]
        )

    # Build deterministic relationships
    for page in pages:
        slug = page["slug"]
        page_id = f"page:{slug}"
        section = page["section"]

        # 1. IN_SECTION
        section_id = f"section:{section}"

        g.add_node(
            section_id,
            type="Section",
            label=section
        )

        g.add_edge(
            page_id,
            section_id,
            relation="IN_SECTION",
            layer="deterministic",
            source=slug
        )

        # 2. NEXT
        next_slug = page.get("next")

        if next_slug in valid_slugs:
            g.add_edge(
                page_id,
                f"page:{next_slug}",
                relation="NEXT",
                layer="deterministic",
                source=slug
            )

        # 3. LINKS_TO
        for link in dict.fromkeys(page.get("links", [])):
            if link in valid_slugs:
                g.add_edge(
                    page_id,
                    f"page:{link}",
                    relation="LINKS_TO",
                    layer="deterministic",
                    source=slug
                )

        # 4. MENTIONS
        for symbol in dict.fromkeys(page.get("symbols", [])):
            symbol_id = f"sym:{symbol}"

            g.add_node(
                symbol_id,
                type="Symbol",
                label=symbol
            )

            g.add_edge(
                page_id,
                symbol_id,
                relation="MENTIONS",
                layer="deterministic",
                source=slug
            )

            # 5. MEMBER_OF
            if "." in symbol and symbol not in processed_symbols:

                object_name = symbol.split(".", 1)[0]
                object_id = f"obj:{object_name}"

                g.add_node(
                    object_id,
                    type="Object",
                    label=object_name
                )

                g.add_edge(
                    symbol_id,
                    object_id,
                    relation="MEMBER_OF",
                    layer="deterministic",
                    source="api"
                )

                processed_symbols.add(symbol)

# ------------------------------------------------------------------ (b) layer
def extract_triples(page: dict) -> list[dict]:
    """Call the strong model with EXTRACT_SYSTEM on one page and return only VALID triples:
    relation in RELATIONS, non-empty head/tail, evidence_ok(...) True. Unknown types become
    "Feature". Add "source": page slug to every triple."""
    # Part 5 — TODO: prompt, parse a JSON array, validate against the ontology + evidence

    # Build extraction prompt
    prompt = f"""
Title: {page["title"]}
Slug: {page["slug"]}

Markdown:
{page["markdown"][:12000]}

Extract the most important relationships.
Use only allowed entity types and relations.
Every triple must include evidence from this page.
Return a JSON array only.
"""

    # Call the strong model
    text = llm.chat(
        prompt,
        system=EXTRACT_SYSTEM,
        tier="strong"
    )

    # Parse JSON safely
    triples = llm.parse_json(text, default=[])

    if not isinstance(triples, list):
        return []

    valid = []

    for triple in triples:

        if not isinstance(triple, dict):
            continue

        relation = triple.get("relation", "")

        # Rule 1: Relation must belong to the ontology
        if not isinstance(relation, str):
            continue

        if relation not in RELATIONS:
            continue

        head = triple.get("head", "")
        tail = triple.get("tail", "")
        evidence = triple.get("evidence", "")

        # Rule 2: Head and tail must be non-empty strings
        if not isinstance(head, str):
            continue

        if not isinstance(tail, str):
            continue

        head = head.strip()
        tail = tail.strip()

        if not head or not tail:
            continue

        # Rule 3: Evidence must come from the page
        if not isinstance(evidence, str):
            continue

        evidence = evidence.strip()

        if not evidence_ok(evidence, page["markdown"]):
            continue

        # Normalize entity types
        head_type = triple.get("head_type", "Feature")
        tail_type = triple.get("tail_type", "Feature")

        if head_type not in ENTITY_TYPES:
            head_type = "Feature"

        if tail_type not in ENTITY_TYPES:
            tail_type = "Feature"

        # Store validated triple
        valid.append({
            "head": head,
            "head_type": head_type,
            "relation": relation,
            "tail": tail,
            "tail_type": tail_type,
            "evidence": evidence,
            "source": page["slug"]
        })

    return valid[:12]

def llm_layer(g: nx.MultiDiGraph, pages: list[dict]) -> list[dict]:
    cached: dict[str, list] = {}
    if TRIPLE_FILE.exists():
        for line in TRIPLE_FILE.read_text().splitlines():
            row = json.loads(line)
            cached.setdefault(row["source"], []).append(row)
        done = set(json.loads((config.OUT / "triples_done.json").read_text())) \
            if (config.OUT / "triples_done.json").exists() else set(cached)
    else:
        done = set()
    todo = [p for p in pages if p["slug"] not in done]
    if todo:
        print(f"  extracting triples from {len(todo)} pages with {config.WORKERS} workers ...")
        with TRIPLE_FILE.open("a") as f:
            for page, triples in zip(todo, llm.imap(extract_triples, todo)):
                cached[page["slug"]] = triples
                done.add(page["slug"])
                for t in triples:
                    f.write(json.dumps(t, ensure_ascii=False) + "\n")
        (config.OUT / "triples_done.json").write_text(json.dumps(sorted(done)))
    symbols = {canon(d["label"]): n for n, d in g.nodes(data=True) if d.get("type") == "Symbol"}
    triples = [t for p in pages for t in cached.get(p["slug"], [])]
    for t in triples:
        ids = []
        for name, typ in ((t["head"], t["head_type"]), (t["tail"], t["tail_type"])):
            key = canon(name)
            node = symbols.get(key) or f"ent:{key}"     # reuse the API symbol node when names match
            if node not in g:
                g.add_node(node, type=typ, label=name)
            ids.append(node)
        g.add_edge(ids[0], ids[1], relation=t["relation"], layer="llm", source=t["source"], evidence=t["evidence"])
    return triples


# ------------------------------------------------------------------ (c) layer
def derived_layer(g: nx.MultiDiGraph, min_shared: int = 2) -> None:
    """Add computed edges:
      * Entity -MENTIONED_IN-> Page for every llm-layer edge (both endpoints -> page:<source>),
        once per (entity, page) pair.
      * Page -RELATED-> Page (both directions) when two pages share >= min_shared Symbol/Entity
        neighbours; attribute weight = number shared.
    Use layer="derived".
    """
    # Part 5 — TODO: MENTIONED_IN from llm edges, RELATED from shared neighbours

    # Step 1: Snapshot LLM edges before modifying the graph
    llm_edges = [
        (u, v, d)
        for u, v, d in g.edges(data=True)
        if d.get("layer") == "llm"
    ]

    # Track existing MENTIONED_IN pairs
    mentioned_pairs = {
        (u, v)
        for u, v, d in g.edges(data=True)
        if d.get("relation") == "MENTIONED_IN"
    }

    # Add MENTIONED_IN from both endpoints
    for u, v, d in llm_edges:

        source = d.get("source")

        if not source:
            continue

        page_id = f"page:{source}"

        if page_id not in g:
            continue

        for entity in (u, v):

            pair = (entity, page_id)

            if pair in mentioned_pairs:
                continue

            g.add_edge(
                entity,
                page_id,
                relation="MENTIONED_IN",
                layer="derived",
                source=source
            )

            mentioned_pairs.add(pair)

    # Step 2: Collect concepts for each page
    concepts = defaultdict(set)

    for u, v, d in g.edges(data=True):

        relation = d.get("relation")

        if relation == "MENTIONS":
            concepts[u].add(v)

        elif relation == "MENTIONED_IN":
            concepts[v].add(u)

    # Step 3: Compare page concept sets
    pages = sorted(concepts)

    related_pairs = {
        (u, v)
        for u, v, d in g.edges(data=True)
        if d.get("relation") == "RELATED"
    }

    for i, a in enumerate(pages):

        for b in pages[i + 1:]:

            weight = len(concepts[a] & concepts[b])

            if weight < min_shared:
                continue

            # RELATED must be bidirectional
            for u, v in ((a, b), (b, a)):

                if (u, v) in related_pairs:
                    continue

                g.add_edge(
                    u,
                    v,
                    relation="RELATED",
                    layer="derived",
                    weight=weight,
                    source="derived"
                )

                related_pairs.add((u, v))

# --------------------------------------------------------- stretch: similar layer
def similar_layer(g: nx.MultiDiGraph, min_jaccard: float = 0.5, min_pages: int = 3) -> int:
    """Stretch goal (not graded by tests): Entity -SIMILAR_TO-> Entity, both directions.

    Two Symbol/Entity nodes of the SAME type are similar when they appear on overlapping sets of
    pages: Jaccard(pages(a), pages(b)) >= min_jaccard, and each appears on >= min_pages pages.
    pages(x) = sources of MENTIONS edges into x  ∪  targets of MENTIONED_IN edges out of x.
    Edge attributes: relation="SIMILAR_TO", layer="similar", weight=round(jaccard, 2), source="similar".
    Returns the number of similar pairs (each pair adds two edges).
    Only runs with `python -m kb.graph_build --similar`, so the default graph stays unchanged.
    """
    # Part 5 — TODO: (stretch) Jaccard of the page sets of same-type concepts


    # Collect pages associated with each concept
    concept_pages = defaultdict(set)

    for u, v, d in g.edges(data=True):

        relation = d.get("relation")

        if relation == "MENTIONS":
            concept_pages[v].add(u)

        elif relation == "MENTIONED_IN":
            concept_pages[u].add(v)

    # Group concepts by entity type
    groups = defaultdict(list)

    allowed_types = set(ENTITY_TYPES) | {"Symbol"}

    for node, pages in concept_pages.items():

        node_type = g.nodes[node].get("type")

        if node_type not in allowed_types:
            continue

        if len(pages) >= min_pages:
            groups[node_type].append(node)

    # Track existing similarity edges
    existing = {
        (u, v)
        for u, v, d in g.edges(data=True)
        if d.get("relation") == "SIMILAR_TO"
    }

    count = 0

    for nodes in groups.values():

        nodes = sorted(nodes)

        for i, a in enumerate(nodes):

            for b in nodes[i + 1:]:

                pages_a = concept_pages[a]
                pages_b = concept_pages[b]

                union = pages_a | pages_b

                if not union:
                    continue

                jaccard = len(pages_a & pages_b) / len(union)

                if jaccard < min_jaccard:
                    continue

                added = False

                for u, v in ((a, b), (b, a)):

                    if (u, v) in existing:
                        continue

                    g.add_edge(
                        u,
                        v,
                        relation="SIMILAR_TO",
                        layer="similar",
                        weight=round(jaccard, 2),
                        source="similar"
                    )

                    existing.add((u, v))
                    added = True

                if added:
                    count += 1

    return count

# ------------------------------------------------------------------- build
def build(use_llm: bool = True, limit: int | None = None,
          similar: bool = False) -> tuple[nx.MultiDiGraph, dict]:
    pages = load_pages()[:limit] if limit else load_pages()
    g = nx.MultiDiGraph()
    llm.reset_usage()
    deterministic_layer(g, pages)
    if use_llm:
        llm_layer(g, pages)
    derived_layer(g)
    if similar:
        similar_layer(g)
    u = llm.reset_usage()
    save(g)
    stats = {"nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
             "node_types": dict(Counter(d.get("type") for _, d in g.nodes(data=True)).most_common()),
             "relations": dict(Counter(d["relation"] for *_, d in g.edges(data=True)).most_common()),
             "calls": u.calls, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
             "llm_seconds": round(u.seconds, 1), "cost_usd": round(u.cost_usd(), 4)}
    if use_llm and not limit:
        from .compile_wiki import _save_index_cost
        if not u.calls:                     # every triple came from out/triples.jsonl: keep the cost that
            prev = _load_index_costs().get("graph", {})          # was paid when they were extracted
            stats.update({k: prev[k] for k in ("calls", "input_tokens", "output_tokens", "llm_seconds", "cost_usd")
                          if k in prev})
        _save_index_cost("graph", stats)
    if limit:
        print(f"  WARNING: out/graph.json now holds only {len(pages)} pages (smoke test, cost not recorded). "
              "Run `python -m kb.graph_build` without --limit before graph_rag or the benchmark.")
    return g, stats


def _load_index_costs() -> dict:
    path = config.OUT / "index_costs.json"
    return json.loads(path.read_text()) if path.exists() else {}


# node-link JSON names the edge endpoints "source"/"target" by default, which would overwrite the
# edge attribute source=<page slug> on save and drop it on load. Store the endpoints under other keys.
_ENDPOINTS = {"source": "from", "target": "to"}


def save(g: nx.MultiDiGraph) -> None:
    data = nx.node_link_data(g, edges="edges", **_ENDPOINTS)
    (config.OUT / "graph.json").write_text(json.dumps(data, ensure_ascii=False))
    flat = nx.MultiDiGraph()
    for n, d in g.nodes(data=True):
        flat.add_node(n, **{k: str(v) for k, v in d.items()})
    for u, v, d in g.edges(data=True):
        flat.add_edge(u, v, **{k: str(v_) for k, v_ in d.items()})
    nx.write_graphml(flat, config.OUT / "graph.graphml")


def load() -> nx.MultiDiGraph:
    path = config.OUT / "graph.json"
    if not path.exists():
        raise SystemExit("out/graph.json missing: run `python -m kb.graph_build` first")
    data = json.loads(path.read_text())
    if data["edges"] and "from" not in data["edges"][0]:
        raise SystemExit("out/graph.json uses the old format, which lost each edge's source page: rerun "
                         "`python -m kb.graph_build` (extracted triples are cached, so no new LLM calls)")
    return nx.node_link_graph(data, directed=True, multigraph=True, edges="edges", **_ENDPOINTS)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true", help="deterministic + derived layers only")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--similar", action="store_true", help="stretch: add SIMILAR_TO edges")
    args = ap.parse_args()
    _, stats = build(use_llm=not args.no_llm, limit=args.limit, similar=args.similar)
    print(json.dumps(stats, indent=2))
