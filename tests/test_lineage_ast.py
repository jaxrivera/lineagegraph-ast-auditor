import pytest
from src.ast_lineage import LineageGraphAuditor, CircularLineageError

def test_ast_multi_hop_blast_radius():
    auditor = LineageGraphAuditor()
    auditor.register_python_source('df = read_table("bronze.events")\nwrite_table("silver.sessions")')
    auditor.register_python_source('df = read_table("silver.sessions")\nwrite_table("gold.churn_features")')

    assert auditor.compute_blast_radius("bronze.events") == ["gold.churn_features", "silver.sessions"]
    assert auditor.compute_blast_radius("gold.churn_features") == []

def test_circular_dependency_raises_error():
    auditor = LineageGraphAuditor()
    auditor.register_python_source('df = read_table("table_a")\nwrite_table("table_b")')
    with pytest.raises(CircularLineageError):
        auditor.register_python_source('df = read_table("table_b")\nwrite_table("table_a")')
