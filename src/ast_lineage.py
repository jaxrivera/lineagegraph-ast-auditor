import argparse
import ast
import json
import re
from collections import deque
from pathlib import Path
from pydantic import BaseModel

class CircularLineageError(Exception):
    """Raised when static AST or SQL analysis detects a cycle in table dependencies."""

class ScriptLineageEdge(BaseModel):
    source_tables: list[str]
    target_tables: list[str]

class PipelineASTVisitor(ast.NodeVisitor):
    """Safely extracts read_table(...) and write_table(...) calls from Python AST without executing code."""
    def __init__(self):
        self.reads: list[str] = []
        self.writes: list[str] = []

    def visit_Call(self, node: ast.Call):
        func_name = None
        if isinstance(node.func, ast.Name):
            func_name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            func_name = node.func.attr

        if func_name in {"read_table", "write_table"} and node.args:
            first_arg = node.args[0]
            if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
                if func_name == "read_table":
                    self.reads.append(first_arg.value)
                else:
                    self.writes.append(first_arg.value)
        self.generic_visit(node)

class LineageGraphAuditor:
    CTE_PATTERN = re.compile(r"\bWITH\s+([a-zA-Z0-9_]+)\s+AS\s*\(", re.IGNORECASE)
    MORE_CTE_PATTERN = re.compile(r",\s*([a-zA-Z0-9_]+)\s+AS\s*\(", re.IGNORECASE)
    TARGET_PATTERN = re.compile(
        r"\b(?:CREATE\s+(?:OR\s+REPLACE\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?|INSERT\s+(?:OVERWRITE\s+)?INTO)\s+([a-zA-Z0-9_.]+)",
        re.IGNORECASE,
    )
    SOURCE_PATTERN = re.compile(r"\b(?:FROM|JOIN)\s+([a-zA-Z0-9_.]+)", re.IGNORECASE)

    def __init__(self):
        self.adjacency: dict[str, set[str]] = {}

    def _add_edges(self, sources: list[str], targets: list[str]) -> ScriptLineageEdge:
        for src in sources:
            self.adjacency.setdefault(src, set())
            for tgt in targets:
                self.adjacency.setdefault(tgt, set())
                self.adjacency[src].add(tgt)
        self._assert_acyclic()
        return ScriptLineageEdge(source_tables=sources, target_tables=targets)

    def register_python_source(self, source_code: str) -> ScriptLineageEdge:
        tree = ast.parse(source_code)
        visitor = PipelineASTVisitor()
        visitor.visit(tree)
        return self._add_edges(visitor.reads, visitor.writes)

    def register_sql_query(self, sql: str) -> ScriptLineageEdge:
        """Extracts external source tables (excluding local CTE aliases) and target tables from SQL."""
        cte_names = {m.lower() for m in self.CTE_PATTERN.findall(sql)}
        cte_names.update(m.lower() for m in self.MORE_CTE_PATTERN.findall(sql))

        targets = list(dict.fromkeys(self.TARGET_PATTERN.findall(sql)))
        raw_sources = self.SOURCE_PATTERN.findall(sql)
        sources = list(
            dict.fromkeys(s for s in raw_sources if s.lower() not in cte_names)
        )
        return self._add_edges(sources, targets)

    def _assert_acyclic(self) -> None:
        visited: set[str] = set()
        in_stack: set[str] = set()

        def dfs(node: str):
            visited.add(node)
            in_stack.add(node)
            for neighbor in self.adjacency.get(node, set()):
                if neighbor in in_stack:
                    raise CircularLineageError(f"Cycle detected involving table '{neighbor}'")
                if neighbor not in visited:
                    dfs(neighbor)
            in_stack.remove(node)

        for vertex in list(self.adjacency.keys()):
            if vertex not in visited:
                dfs(vertex)

    def compute_blast_radius(self, modified_table: str) -> list[str]:
        """Returns sorted list of all downstream tables reachable from modified_table."""
        if modified_table not in self.adjacency:
            return []
        impacted: set[str] = set()
        queue = deque(self.adjacency[modified_table])

        while queue:
            curr = queue.popleft()
            if curr not in impacted:
                impacted.add(curr)
                queue.extend(self.adjacency.get(curr, set()))

        return sorted(impacted)

    def to_mermaid(self) -> str:
        """Exports the lineage DAG in Mermaid.js flowchart syntax."""
        lines = ["flowchart LR"]
        for src in sorted(self.adjacency.keys()):
            for tgt in sorted(self.adjacency[src]):
                lines.append(f"    {src} --> {tgt}")
        return "\n".join(lines)

def main():
    parser = argparse.ArgumentParser(description="Static AST & SQL Lineage Auditor")
    parser.add_argument("--scan-dir", type=str, help="Directory of .py/.sql files to scan")
    parser.add_argument("--target-table", type=str, help="Table name to compute blast radius for")
    args = parser.parse_args()

    auditor = LineageGraphAuditor()
    if args.scan_dir:
        base = Path(args.scan_dir)
        for py_file in sorted(base.rglob("*.py")):
            auditor.register_python_source(py_file.read_text(encoding="utf-8"))
        for sql_file in sorted(base.rglob("*.sql")):
            auditor.register_sql_query(sql_file.read_text(encoding="utf-8"))
    else:
        auditor.register_python_source('df = spark.read_table("bronze.raw_clicks")\ndf.write_table("silver.clean_clicks")')
        auditor.register_sql_query("""
            WITH filtered AS (SELECT * FROM silver.clean_clicks)
            CREATE TABLE gold.ml_feature_store AS
            SELECT f.*, u.tier FROM filtered f JOIN bronze.user_dim u ON f.user_id = u.user_id
        """)

    report = {
        "mermaid_dag": auditor.to_mermaid(),
        "target_table": args.target_table or "bronze.raw_clicks",
        "blast_radius": auditor.compute_blast_radius(args.target_table or "bronze.raw_clicks"),
    }
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    main()
