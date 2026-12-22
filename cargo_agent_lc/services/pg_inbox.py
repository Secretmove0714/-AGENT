"""Use the same PostgreSQL snapshot for permissions, counts and visible page."""
from .approval_inbox_service import INTENT_LABELS
import json


def inbox_page(store, identity, scope, warehouse, q, page, page_size):
    size = max(1, min(int(page_size), 100))
    page = max(int(page), 1)
    predicates = {
        "pending_for_me": "status='pending' AND actionable",
        "pending_all": "status='pending'",
        "unassigned": "status='pending' AND assignment_mode='any'",
        "processed": "status IN ('approved','rejected','failed')",
        "all": "TRUE",
    }
    for status in ("approved", "rejected", "failed", "review", "processing"):
        predicates[status] = "status='" + status + "'"
    conditions = ["whs <@ %s::text[]"]
    params = [identity.user_id or "", identity.display_name, identity.user_id or "",
              list(identity.effective_warehouses)]
    if warehouse and warehouse.strip():
        conditions.append("%s=ANY(whs)")
        params.append(warehouse.strip().upper())
    if q and q.strip():
        conditions.append("""strpos(lower(concat_ws(' ',ticket_id,payload->>'operator',
            payload->>'operator_id',payload->>'intent',%s::jsonb->>(payload->>'intent'),
            product,assigned_approver_name,payload->>'tool',payload#>>'{slots,sku}')), %s)>0""")
        params.extend([json.dumps(INTENT_LABELS), q.strip().lower()])
    counts = ", ".join(f"count(*) FILTER (WHERE {v})" for v in predicates.values())
    base = """
        WITH source AS (
          SELECT a.*, c.name AS product,
            array_remove(CASE WHEN payload->>'intent'='transfer' THEN
              ARRAY[upper(payload#>>'{slots,from_wh}'),upper(payload#>>'{slots,to_wh}')]
              ELSE ARRAY[upper(payload#>>'{slots,warehouse}')] END, NULL) AS whs,
            ((payload->>'operator_id') IS DISTINCT FROM %s AND
             (payload->>'operator') IS DISTINCT FROM %s AND
             (assignment_mode='any' OR assigned_approver_id=%s)) AS actionable
          FROM approvals a LEFT JOIN sku_catalog c ON c.sku=a.payload#>>'{slots,sku}'
        ), visible AS (SELECT * FROM source WHERE """ + " AND ".join(conditions) + ") "
    with store.pool.connection() as conn, conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        summary = dict(zip(predicates, conn.execute(base + "SELECT " + counts +
                                                  " FROM visible", params).fetchone()))
        total = summary[scope]
        summary.pop("all")
        query = ("SELECT to_jsonb(v)-'whs'-'actionable'-'product' FROM visible v WHERE "
                 + predicates[scope] + " ORDER BY created_at DESC,ticket_id DESC LIMIT %s OFFSET %s")
        items = [row[0] for row in conn.execute(base + query, [*params, size, (page-1)*size])]
    return dict(scope=scope, summary=summary, total=total, page=page, page_size=size,
                pages=max(1, (total+size-1)//size), items=items)
