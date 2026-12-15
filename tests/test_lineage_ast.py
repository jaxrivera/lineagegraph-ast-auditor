import pytest
from src.ast_lineage import LineageGraphAuditor, CircularLineageError

def test_ast_multi_hop_blast_radius():
    auditor = LineageGraphAuditor()
    auditor.register_python_source('df = read_table("bronze.events")\nwrite_table("silver.sessions")')
    auditor.register_python_source('df = read_table("silver.sessions")\nwrite_table("gold.churn_features")')

    assert auditor.compute_blast_radius("bronze.events") == ["gold.churn_features", "silver.sessions"]
    assert auditor.compute_blast_radius("gold.churn_features") == []

def test_sql_cte_exclusion_and_cross_language_lineage():
    auditor = LineageGraphAuditor()
    auditor.register_python_source('df = read_table("bronze.raw_orders")\nwrite_table("silver.orders")')
    sql = """
    WITH recent_orders AS (
        SELECT * FROM silver.orders
    )
    CREATE TABLE gold.customer_ltv AS
    SELECT r.user_id, d.segment
    FROM recent_orders r
    JOIN bronze.customer_dim d ON r.user_id = d.user_id
    """
    edge = auditor.register_sql_query(sql)
    # Local CTE 'recent_orders' must NOT pollute external source tables
    assert edge.source_tables == ["silver.orders", "bronze.customer_dim"]
    assert edge.target_tables == ["gold.customer_ltv"]
    assert auditor.compute_blast_radius("bronze.raw_orders") == ["gold.customer_ltv", "silver.orders"]
    assert "silver.orders --> gold.customer_ltv" in auditor.to_mermaid()

def test_circular_dependency_raises_error():
    auditor = LineageGraphAuditor()
    auditor.register_python_source('df = read_table("table_a")\nwrite_table("table_b")')
    with pytest.raises(CircularLineageError):
        auditor.register_sql_query("CREATE TABLE table_a AS SELECT * FROM table_b")
