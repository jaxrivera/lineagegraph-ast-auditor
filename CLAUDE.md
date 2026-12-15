# CLAUDE.md — LineageGraph AST Auditor

## Project Mission
Maintain and expand a zero-dependency static-analysis lineage engine that parses Python data engineering scripts via the ast module, builds a directed dependency graph, detects circular dependencies, and computes downstream blast radiuses.

## Engineering Rules for Claude Code
1. Strict TDD Loop: Always add or update test cases in tests/test_lineage_ast.py before modifying src/ast_lineage.py. Run pytest -v after every edit.
2. Graph Safety Invariants: Any graph builder method must explicitly detect and raise CircularLineageError if a transformation creates a self-loop or multi-hop cycle.
3. Pure Static Analysis: Never execute (eval/exec) scanned pipeline files; inspect code strictly via ast.NodeVisitor.

## Standard Commands
- Run test suite: pytest -v
- Run demo audit: python3 src/ast_lineage.py
