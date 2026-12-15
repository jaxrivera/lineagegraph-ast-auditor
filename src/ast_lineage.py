import ast
from collections import deque
from pydantic import BaseModel

class CircularLineageError(Exception):
    """Raised when static AST analysis detects a cycle in table dependencies."""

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
    def __init__(self):
        self.adjacency: dict[str, set[str]] = {}

    def register_python_source(self, source_code: str) -> ScriptLineageEdge:
        tree = ast.parse(source_code)
        visitor = PipelineASTVisitor()
        visitor.visit(tree)

        for src in visitor.reads:
            self.adjacency.setdefault(src, set())
            for tgt in visitor.writes:
                self.adjacency.setdefault(tgt, set())
                self.adjacency[src].add(tgt)

        self._assert_acyclic()
        return ScriptLineageEdge(source_tables=visitor.reads, target_tables=visitor.writes)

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

if __name__ == "__main__":
    auditor = LineageGraphAuditor()
    job_1 = """
df = spark.read_table("bronze.raw_clicks")
df.write_table("silver.clean_clicks")
"""
    job_2 = """
df = spark.read_table("silver.clean_clicks")
df.write_table("gold.ml_feature_store")
"""
    auditor.register_python_source(job_1)
    auditor.register_python_source(job_2)
    print("Blast radius for 'bronze.raw_clicks':", auditor.compute_blast_radius("bronze.raw_clicks"))
