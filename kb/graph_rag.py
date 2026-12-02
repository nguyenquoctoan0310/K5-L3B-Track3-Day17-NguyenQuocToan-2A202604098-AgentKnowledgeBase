"""Part 6 — GraphRAG: answer by walking the knowledge graph, not by ranking chunks.

    seeds     entities/symbols named in the question  +  pages BM25 likes best
    expand    breadth-first walk up to `hops`, skipping structural edges and hub nodes
    textualize  typed facts  "head -[REL]-> tail  (source; evidence)"  + best chunk per reached page

Global/community summaries (Edge et al., 2024) are a stretch goal; this is the *local* variant.

    python -m kb.graph_rag "Can I use the 3D view together with map mode?"
    python -m kb.graph_rag --related "map mode"
"""
from __future__ import annotations

import argparse
import re
from collections import Counter, deque
from functools import lru_cache

from . import llm
from .flat_rag import generate
from .graph_build import canon, load
from .retriever import get_retriever, tokenize

SKIP_RELATIONS = {"IN_SECTION", "NEXT", "MEMBER_OF"}   # structural: they connect everything to everything
HUB_DEGREE = 40                                        # do not expand *through* nodes busier than this
MAX_FACTS = 40
MAX_PAGES = 6


@lru_cache(maxsize=1)
def graph():
    return load()


def _label(g, n: str) -> str:
    return g.nodes[n].get("label", n)


# --------------------------------------------------------------------------- seeds
def seeds(question: str, g=None, k_pages: int = 3) -> list[str]:
    """Return seed node ids for the question, most specific first, no duplicates:
      1. every Symbol / Entity node whose canonical label occurs in the question
         (match whole words; for single-word labels require length >= 4 to avoid noise),
      2. the pages of the top-`k_pages` BM25 chunks for the question ("page:<slug>").
    """
    g = g or graph()
    # Part 6 — TODO: label match in the question + BM25 page seeds

    if g is None:
        g = graph()

    question_text = canon(question)
    matched = []

    # Step 1: Match Symbol and Entity labels
    for node, data in g.nodes(data=True):

        if not node.startswith(("sym:", "ent:")):
            continue

        label = canon(data.get("label", ""))

        if not label:
            continue

        # Ignore short single-word labels
        if len(label.split()) == 1 and len(label) < 4:
            continue

        # Match whole words, not arbitrary substrings
        pattern = r"(?<!\w)" + re.escape(label) + r"(?!\w)"

        if re.search(pattern, question_text):
            matched.append((node, label))

    # Step 2: Prefer longer, more specific labels
    matched.sort(key=lambda item: len(item[1]), reverse=True)

    result = [node for node, _ in matched]

    # Step 3: Add distinct pages from retrieval
    if k_pages > 0:
        retriever = get_retriever()

        chunks = retriever.search(
            question,
            max(k_pages * 5, 20)
        )

        seen_pages = set()

        for chunk in chunks:

            slug = chunk["slug"]
            page_id = f"page:{slug}"

            if page_id not in g:
                continue

            if slug in seen_pages:
                continue

            result.append(page_id)
            seen_pages.add(slug)

            if len(seen_pages) >= k_pages:
                break

    # Step 4: Remove duplicates while preserving order
    return list(dict.fromkeys(result))

# --------------------------------------------------------------------------- expand
def expand(g, start: list[str], hops: int = 2) -> tuple[set[str], list[tuple]]:
    """Breadth-first walk from the seeds over edges in BOTH directions (g.out_edges and
    g.in_edges), up to `hops` steps. Ignore edges whose relation is in SKIP_RELATIONS.
    A node with total degree > HUB_DEGREE may be reached but is not expanded further
    (seeds are always expanded). Returns (visited nodes, list of traversed edges as
    (u, v, data) tuples, each edge once)."""
    # Part 6 — TODO: BFS over in+out edges with relation filter and hub cut-off

    # Keep only valid seed nodes
    seeds = list(dict.fromkeys(
        node for node in start if node in g
    ))

    seed_set = set(seeds)

    # Initialize BFS
    queue = deque((node, 0) for node in seeds)
    visited = set(seeds)

    edges = []
    seen_edges = set()

    while queue:

        node, depth = queue.popleft()

        # Stop expanding at the maximum depth
        if depth >= hops:
            continue

        # Reach hubs but do not expand through them
        # Seeds are exempt from this rule
        if node not in seed_set and g.degree(node) > HUB_DEGREE:
            continue

        # Traverse incoming and outgoing edges
        neighbours = (
            list(g.out_edges(node, keys=True, data=True))
            + list(g.in_edges(node, keys=True, data=True))
        )

        for u, v, key, data in neighbours:

            # Skip structural relationships
            if data.get("relation") in SKIP_RELATIONS:
                continue

            # Deduplicate edges in MultiDiGraph
            edge_id = (u, v, key)

            if edge_id not in seen_edges:
                seen_edges.add(edge_id)
                edges.append((u, v, data))

            # Identify the opposite endpoint
            other = v if u == node else u

            # Visit each node only once
            if other not in visited:
                visited.add(other)
                queue.append((other, depth + 1))

    return visited, edges

# --------------------------------------------------------------------------- textualize
def _edge_score(d: dict, question_tokens: set[str], g, u, v) -> float:
    """Prefer semantic (llm) edges and edges whose endpoints share words with the question."""
    words = set(tokenize(_label(g, u) + " " + _label(g, v)))
    return {"llm": 3.0, "derived": 1.0}.get(d.get("layer"), 0.5) + len(words & question_tokens)


def textualize(g, question: str, nodes: set[str], edges: list[tuple]) -> tuple[str, list[str]]:
    """Turn the subgraph into LLM context. Returns (context text, page slugs used).

    * Facts: keep llm-layer and RELATED/LINKS_TO/MENTIONS edges, rank them with _edge_score,
      keep the top MAX_FACTS, one line each:
          Chart.layout -[REQUIRES]-> chart.load   [graph-nexus-api-chart-layout] "evidence..."
      (llm edges carry an evidence quote; other edges just the source slug).
    * Passages: for the reached pages (page:<slug> nodes), rank them by how many kept facts
      cite them, keep MAX_PAGES, and add the best BM25 chunk *from that page* for the question.
      Format passages as "[slug] text" so generate() can cite them.
    """
    # Part 6 — TODO: rank + format facts, then attach one passage per top page

    # Step 1: Filter useful graph edges
    allowed_relations = {
        "RELATED",
        "LINKS_TO",
        "MENTIONS"
    }

    candidates = [
        (u, v, d)
        for u, v, d in edges
        if d.get("layer") == "llm"
        or d.get("relation") in allowed_relations
    ]

    # Step 2: Rank facts by relevance
    qtok = set(tokenize(question))

    candidates.sort(
        key=lambda edge: _edge_score(
            edge[2],
            qtok,
            g,
            edge[0],
            edge[1]
        ),
        reverse=True
    )

    kept_edges = candidates[:MAX_FACTS]

    # Step 3: Initialize reached-page counts
    reached_pages = {
        node.split(":", 1)[1]
        for node in nodes
        if node.startswith("page:")
    }

    page_counts = Counter({
        slug: 0 for slug in sorted(reached_pages)
    })

    facts = []

    # Step 4: Format facts and count page references
    for u, v, d in kept_edges:

        relation = d.get("relation", "")
        source = d.get("source", "")

        line = (
            f"{_label(g, u)} "
            f"-[{relation}]-> "
            f"{_label(g, v)}"
        )

        if source:
            line += f" [{source}]"

        # Include evidence for semantic edges
        if d.get("layer") == "llm":
            evidence = d.get("evidence", "")

            if evidence:
                line += f' "{evidence}"'

        facts.append(line)

        # Collect distinct pages referenced by this fact
        cited_pages = set()

        if source not in ("", "derived", "api"):
            cited_pages.add(source)

        for node in (u, v):
            if node.startswith("page:"):
                cited_pages.add(node.split(":", 1)[1])

        # Count only pages reached during BFS
        for slug in cited_pages:
            if slug in reached_pages:
                page_counts[slug] += 1

    # Step 5: Rank reached pages
    ranked_pages = [
        slug
        for slug, _ in page_counts.most_common(MAX_PAGES)
    ]

    # Step 6: Calculate BM25 scores once
    retriever = get_retriever()
    scores = retriever.bm25.scores(tokenize(question))

    # Index chunks belonging to selected pages
    page_chunks = {
        slug: [] for slug in ranked_pages
    }

    for i, chunk in enumerate(retriever.chunks):

        slug = chunk["slug"]

        if slug in page_chunks:
            page_chunks[slug].append(i)

    # Step 7: Select the best chunk for each page
    passages = []
    pages = []

    for slug in ranked_pages:

        indices = page_chunks[slug]

        if not indices:
            continue

        best_index = max(
            indices,
            key=lambda i: scores[i]
        )

        chunk = retriever.chunks[best_index]

        passages.append(
            f"[{slug}] {chunk['text']}"
        )

        pages.append(slug)

    # Step 8: Build final context
    context = (
        "Graph facts:\n"
        + "\n".join(facts)
        + "\n\nSupporting passages:\n"
        + "\n\n".join(passages)
    )

    return context, pages

# --------------------------------------------------------------------------- answer
def answer(question: str, hops: int = 2, hybrid: bool = False) -> dict:
    """GraphRAG answer. hybrid=True also appends the flat-RAG top-4 chunks (graph + text)."""
    g = graph()
    start = seeds(question, g)
    nodes, edges = expand(g, start, hops)
    context, pages = textualize(g, question, nodes, edges)
    if hybrid:
        extra = [c for c in get_retriever().search(question, 4) if c["slug"] not in pages]
        context += "\n\n" + "\n\n".join(f"[{c['slug']}] {c['text']}" for c in extra)
        pages += list(dict.fromkeys(c["slug"] for c in extra))
    return {"answer": generate(question, context), "pages": pages, "seeds": start[:10],
            "subgraph": {"nodes": len(nodes), "edges": len(edges)},
            "context_tokens": llm.approx_tokens(context)}


def related(entity: str, g=None) -> list[str]:
    """Every semantic (llm-layer) edge touching an entity, for exploration in class."""
    g = g or graph()
    key = canon(entity)
    nodes = [n for n, d in g.nodes(data=True) if canon(d.get("label", "")) == key]
    out = []
    for n in nodes:
        for u, v, d in list(g.out_edges(n, data=True)) + list(g.in_edges(n, data=True)):
            if d.get("layer") == "llm":
                out.append(f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}  [{d['source']}]")
    return sorted(set(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--related")
    ap.add_argument("--hybrid", action="store_true")
    args = ap.parse_args()
    if args.related:
        print("\n".join(related(args.related)) or "(no semantic edges: did you build with the LLM layer?)")
    else:
        q = " ".join(args.question) or "Can I use the 3D view together with map mode?"
        out = answer(q, hybrid=args.hybrid)
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
        print("seeds:", out["seeds"], "| subgraph:", out["subgraph"])
