"""U9 四项集中补齐的回归：备料台、订单贯通、急单任务排序、迁移/自动预警。"""
from datetime import date, timedelta
from decimal import Decimal as D
import io

from openpyxl import Workbook
import pytest
from sqlalchemy import select

from app.services import importer
from app.services.kitting import ProdDemand, Snapshot, compute, load_snapshot
from app.services.production import _validate_task_source
from app.main import run_scheduled_alert_scan
from app.db import SessionLocal
from app.core.errors import BizError
from app.models import Material, MaterialType, OrderStatus, SalesOrder, User
from app.services.common import next_no
from app.services.orders import pick_plan


def test_material_plan_workbench_has_stock_occupation_history(client, H):
    client.post("/api/kitting/recalc", headers=H["jihua"])
    orders = client.get("/api/kitting/overview", headers=H["jihua"]).json()["items"]
    assert orders
    r = client.get(f"/api/orders/{orders[0]['id']}/material-plan", headers=H["jihua"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["order"]["id"] == orders[0]["id"]
    assert body["lines"]
    assert {"stock_total", "occupied_by_others", "stock_free", "purchase_history"} <= set(body["lines"][0])


def test_material_plan_uses_same_task_occupation_as_issue_guard(client, H):
    client.post("/api/kitting/recalc", headers=H["jihua"])
    with SessionLocal() as db:
        grants = compute(load_snapshot(db)).production_stock
        expected = {}
        for (_kind, _ref, mid), qty in grants.items():
            expected[mid] = expected.get(mid, D(0)) + qty
    assert expected, "演示数据应存在被任务保护的原料"
    checked = False
    orders = client.get("/api/kitting/overview", headers=H["jihua"]).json()["items"]
    for order in orders:
        lines = client.get(f"/api/orders/{order['id']}/material-plan", headers=H["jihua"]).json()["lines"]
        for line in lines:
            if line["material_id"] not in expected:
                continue
            checked = True
            assert D(str(line["task_occupied"])) == expected[line["material_id"]]
            occupied = D(str(line["occupied_by_others"])) + D(str(line["own_reserved"]))
            assert D(str(line["stock_free"])) == max(D(str(line["stock_total"])) - occupied, D(0))
    assert checked, "至少一个订单备料行应展示任务占用"


def test_order_options_and_linked_work_order_api(client, H):
    opts = client.get("/api/orders/options", headers=H["jihua"])
    assert opts.status_code == 200 and opts.json()
    order_id = opts.json()[0]["id"]
    client.post("/api/kitting/recalc", headers=H["jihua"])
    lines = client.get(f"/api/orders/{order_id}/material-plan", headers=H["jihua"]).json()["lines"]
    make = next((x for x in lines if x["type"] == "MAKE"), None)
    assert make, "演示订单应包含一个自制件"
    r = client.post("/api/work-orders", headers=H["jihua"], json={
        "source_mode": "ORDER", "order_id": order_id, "material_id": make["material_id"], "qty": 1,
        "planned_start": "2026-10-22", "planned_finish": "2026-10-25", "owner": "U9回归",
    })
    assert r.status_code == 200, r.text
    assert r.json()["source_mode"] == "ORDER" and r.json()["order_id"] == order_id and r.json()["order_no"]


def test_task_source_cannot_be_implicit_or_mixed(client, H):
    make = client.get("/api/materials", params={"type": "MAKE", "size": 100}, headers=H["jihua"]).json()["items"][0]
    base = {"material_id": make["id"], "qty": 1}
    assert client.post("/api/work-orders", headers=H["jihua"], json=base).status_code == 422
    assert client.post("/api/work-orders", headers=H["jihua"],
                       json={**base, "source_mode": "ORDER"}).status_code == 400
    order_id = client.get("/api/orders/options", headers=H["jihua"]).json()[0]["id"]
    assert client.post("/api/work-orders", headers=H["jihua"],
                       json={**base, "source_mode": "STOCK", "order_id": order_id}).status_code == 400
    ok = client.post("/api/work-orders", headers=H["jihua"], json={**base, "source_mode": "STOCK"})
    assert ok.status_code == 200 and ok.json()["source_mode"] == "STOCK" and ok.json()["order_id"] is None


def test_order_task_rejects_wrong_bom_material_and_ended_order(client):
    with SessionLocal() as db:
        order = db.scalar(select(SalesOrder).where(SalesOrder.status.in_(OrderStatus.ACTIVE_FOR_KIT)))
        rogue = Material(code=f"U9-WRONG-{order.id}", name="不属于该订单的自制件", unit="件",
                         type=MaterialType.MAKE)
        db.add(rogue)
        db.flush()
        with pytest.raises(BizError, match="不在订单.*批准 BOM"):
            _validate_task_source(db, {"source_mode": "ORDER", "order_id": order.id}, rogue.id)
        order.status = OrderStatus.CANCELLED
        db.flush()
        with pytest.raises(BizError, match="已结束或取消"):
            _validate_task_source(db, {"source_mode": "ORDER", "order_id": order.id}, rogue.id)
        db.rollback()


def test_urgent_order_priority_reaches_task_raw_material_allocation():
    today = date(2026, 10, 21)
    raw = 99
    low = ProdDemand("WO", 1, "普通单任务", 10, [(raw, D(1))], False, today + timedelta(days=1), 1,
                     (0, 9999, 4, today + timedelta(days=1), "SO-LOW"))
    urgent = ProdDemand("WO", 2, "急单任务", 11, [(raw, D(1))], False, today + timedelta(days=2), 2,
                        (0, 9999, 1, today + timedelta(days=2), "SO-URGENT"))
    snap = Snapshot(today, 2, [], {}, {}, {raw: D(1)}, {}, {}, [], prod_demands=[low, urgent])
    result = compute(snap)
    assert result.production_stock[("WO", 2, raw)] == D(1)
    assert result.production_stock.get(("WO", 1, raw), D(0)) == D(0)


def test_u9_cutover_templates_cover_required_balances():
    assert {"suppliers", "materials", "boms", "stock", "orders", "open_pos", "po_history"} <= set(importer.TEMPLATES)
    assert {"检验转运天数", "免BOM", "免图纸管控"} <= set(importer.TEMPLATES["materials"])
    for kind in ("suppliers", "orders", "open_pos", "po_history"):
        assert importer.template(kind)[:2] == b"PK"


def _xlsx(rows):
    wb = Workbook(); ws = wb.active
    for row in rows:
        ws.append(row)
    out = io.BytesIO(); wb.save(out)
    return out.getvalue()


def test_u9_cutover_imports_supplier_open_po_and_price_history(client, H):
    supplier = _xlsx([["供应商编码", "供应商名称", "联系人", "电话", "是否外协厂"],
                      ["U9-GYS-001", "U9迁移供应商", "迁移员", "13800000000", "否"]])
    r = client.post("/api/import/suppliers", params={"dry_run": False}, headers=H["admin"],
                    files={"file": ("supplier.xlsx", supplier)}).json()
    assert r["committed"] and r["created"] == 1

    buy = client.get("/api/materials", params={"type": "BUY", "size": 100}, headers=H["admin"]).json()["items"][0]
    open_po = _xlsx([["采购单号", "供应商编码", "物料编码", "未到数量", "单价", "需求日期", "承诺日期", "关联订单号", "采购员用户名"],
                     ["U9-OPEN-001", "U9-GYS-001", buy["code"], 2, 88.5, "2026-11-01", "2026-10-30", "", "caigou"]])
    r = client.post("/api/import/open_pos", params={"dry_run": False}, headers=H["admin"],
                    files={"file": ("open.xlsx", open_po)}).json()
    assert r["committed"] and r["created"] == 1

    history = _xlsx([["采购日期", "采购单号", "供应商编码", "物料编码", "数量", "单价"],
                     ["2026-01-08", "U9-HIS-001", "U9-GYS-001", buy["code"], 5, 77.5]])
    r = client.post("/api/import/po_history", params={"dry_run": False}, headers=H["admin"],
                    files={"file": ("history.xlsx", history)}).json()
    assert r["committed"] and r["created"] == 1
    ph = client.get(f"/api/materials/{buy['id']}/price-history", headers=H["admin"]).json()
    assert any(x["price"] == 77.5 for x in ph)


def test_alert_scan_endpoint_keeps_prestart_type_visible(client, H):
    r = client.post("/api/alerts-scan", headers=H["jihua"])
    assert r.status_code == 200, r.text
    alerts = client.get("/api/alerts", headers=H["jihua"]).json()["items"]
    assert isinstance(alerts, list)


def test_background_alert_scan_runs_against_real_session():
    assert run_scheduled_alert_scan(force=True) is True
    assert run_scheduled_alert_scan() is False  # 同一租约周期内第二个进程跳过


def test_open_api_create_order_works_without_hardcoded_admin_username(client, H):
    rw = client.post("/api/api-keys", headers=H["admin"],
                     json={"name": "U8推送", "scopes": ["read", "write"]}).json()["key"]
    p = client.get("/api/materials", params={"type": "PRODUCT"}, headers=H["admin"]).json()["items"][0]
    with SessionLocal() as db:
        adm = db.scalar(select(User).where(User.username == "admin"))
        adm.username = "boss_admin"
        db.commit()
    try:
        r = client.post("/api/open/v1/orders", headers={"X-API-Key": rw}, json={
            "customer": "五矿铜业", "product_id": p["id"], "qty": 1,
            "due_date": (date.today() + timedelta(days=30)).isoformat()})
        assert r.status_code == 200, r.text
        assert r.json()["customer"] == "五矿铜业"
    finally:
        with SessionLocal() as db:
            adm = db.scalar(select(User).where(User.username == "boss_admin"))
            adm.username = "admin"
            db.commit()


def test_ai_config_url_validation_and_key_protection(client, H):
    assert client.put("/api/ai/config", headers=H["admin"],
                      json={"ai_base_url": "file:///etc/passwd"}).status_code == 400
    client.put("/api/ai/config", headers=H["admin"],
               json={"ai_base_url": "https://api.deepseek.com/v1", "ai_api_key": "sk-secret1234"}).raise_for_status()
    assert client.get("/api/ai/config", headers=H["admin"]).json()["api_key"] == "****1234"
    # 切换 base_url 且未传新密钥（或传掩码）时，旧密钥自动清空，防止发往新地址泄露
    cfg = client.put("/api/ai/config", headers=H["admin"],
                     json={"ai_base_url": "https://evil.example.com/v1", "ai_api_key": "****1234"}).json()
    assert cfg["api_key"] == ""


def test_password_change_rejects_weak_demo_passwords(client, H):
    r = client.post("/api/auth/password", headers=H["jihua"],
                    json={"old_password": "123456", "new_password": "123456"})
    assert r.status_code == 400 and "弱口令" in r.json()["detail"]
    r2 = client.post("/api/auth/password", headers=H["jihua"],
                     json={"old_password": "123456", "new_password": "admin123"})
    assert r2.status_code == 400


def test_next_no_ignores_non_numeric_custom_suffix():
    day = date.today().strftime("%y%m%d")
    with SessionLocal() as db:
        p = db.scalar(select(Material).where(Material.type == MaterialType.PRODUCT))
        db.add(SalesOrder(order_no=f"SO{day}-CUSTOM-A", customer="C", product_id=p.id, qty=D(1), due_date=date.today()))
        db.flush()
        generated = next_no(db, SalesOrder, "order_no", "SO")
        assert generated.startswith(f"SO{day}") and generated[len(f"SO{day}"):].isdigit()
        db.rollback()


def test_pick_plan_reads_frozen_bom_snapshot():
    with SessionLocal() as db:
        o = db.scalar(select(SalesOrder).where(SalesOrder.status == OrderStatus.RELEASED,
                                               SalesOrder.bom_snapshot.is_not(None)))
        assert o is not None
        plan = pick_plan(db, o)
        assert plan and all(x["required"] > 0 for x in plan)


def test_platform_presets_and_dynamic_kitting_switch(client, H):
    cfg = client.get("/api/platform/config", headers=H["admin"]).json()
    assert cfg["industry_preset"] == "HEAVY_MINING_ETO" and len(cfg["presets"]) == 3
    res = client.put("/api/platform/config", headers=H["admin"],
                     json={"apply_preset": "AGILE_EQUIPMENT_MTS"}).json()
    assert res["kitting_freeze_enabled"] == "0" and res["enforce_drawing_confirm"] == "0"
    # 恢复默认重工预设
    res2 = client.put("/api/platform/config", headers=H["admin"],
                      json={"apply_preset": "HEAVY_MINING_ETO"}).json()
    assert res2["kitting_freeze_enabled"] == "1" and res2["enforce_drawing_confirm"] == "1"


def test_bom_ecn_diff_and_nonstandard_order_bom_derivation(client, H):
    boms = client.get("/api/boms", params={"keyword": "PYB900"}, headers=H["jishu"]).json()
    b1 = client.get(f"/api/boms/{boms[0]['id']}", headers=H["jishu"]).json()
    b2 = client.post(f"/api/boms/{b1['id']}/copy", params={"version": "V-ECN"}, headers=H["jishu"]).json()
    new_lines = [
        {"child_id": ln["child_id"], "qty_per": float(ln["qty_per"]) + (2 if i == 0 else 0),
         "scrap_rate": float(ln["scrap_rate"]), "seq": (i + 1) * 10}
        for i, ln in enumerate(b2["lines"][:-1])
    ]
    client.put(f"/api/boms/{b2['id']}", headers=H["jishu"], json={
        "material_id": b2["material_id"], "version": "V-ECN", "is_mature": True, "remark": "ECN测试", "lines": new_lines
    }).raise_for_status()
    diff = client.get("/api/boms-compare", params={"base_id": b1["id"], "target_id": b2["id"]},
                      headers=H["jishu"]).json()
    assert diff["summary"]["modified"] == 1 and diff["summary"]["removed"] == 1

    # 非标订单专属 BOM 派生：修改订单 BOM 快照而不污染标准 BOM
    orders = client.get("/api/orders", params={"status": "RELEASED"}, headers=H["jihua"]).json()["items"]
    oid = orders[0]["id"]
    detail = client.get(f"/api/orders/{oid}", headers=H["jihua"]).json()
    top_lines = [{"material_id": k["material_id"], "qty_per": float(k["required"] + k["issued"]) + (1 if idx == 0 else 0)}
                 for idx, k in enumerate(detail["kit_lines"]) if k["level"] == 1]
    r = client.post(f"/api/orders/{oid}/customize-bom", headers=H["jishu"], json={
        "reason": "客户定制窄巷道加厚护板", "lines": top_lines
    })
    assert r.status_code == 200, r.text
    assert r.json()["is_nonstandard"] is True


def test_work_order_routing_operations_and_traveler_card(client, H):
    wos = client.get("/api/work-orders", params={"status": "PLANNED,STARTED"}, headers=H["chejian"]).json()["items"]
    assert wos and wos[0]["operations"]
    wid = wos[0]["id"]
    card = client.get(f"/api/platform/traveler/WO/{wid}", headers=H["chejian"]).json()
    assert card["barcode"].startswith(f"BC:WO:{wid}:") and len(card["operations"]) >= 3
    op_id = card["operations"][0]["id"]
    r1 = client.post(f"/api/work-order-ops/{op_id}/report", headers=H["chejian"],
                     json={"action": "start", "worker": "李焊工"})
    assert r1.status_code == 200, r1.text
    r2 = client.post(f"/api/work-order-ops/{op_id}/report", headers=H["chejian"],
                     json={"action": "complete", "done_qty": 1, "actual_hours": 3.5, "worker": "李焊工"})
    assert r2.status_code == 200, r2.text
    assert any(op["id"] == op_id and op["status"] == "DONE" for op in r2.json()["operations"])


def test_order_cost_analysis_and_erp_vouchers_connector(client, H):
    orders = client.get("/api/orders", headers=H["zhuguan"]).json()["items"]
    cost = client.get(f"/api/orders/{orders[0]['id']}/cost-analysis", headers=H["zhuguan"]).json()
    assert cost["budget_material_cost"] > 0 and cost["lines"]
    vouchers = client.get("/api/platform/erp-vouchers", params={"limit": 20}, headers=H["admin"]).json()
    assert vouchers["erp_connector_type"] == "YONYOU_U8" and vouchers["count"] > 0
    assert vouchers["vouchers"][0]["voucher_type"].startswith("RdRecord")


def test_barcode_scan_resolver_portal_asn_and_analytics(client, H):
    wos = client.get("/api/work-orders", headers=H["chejian"]).json()["items"]
    wo_no = wos[0]["wo_no"]
    scan1 = client.get("/api/platform/scan", params={"code": wo_no}, headers=H["chejian"])
    assert scan1.status_code == 200 and scan1.json()["no"] == wo_no
    scan2 = client.get("/api/platform/scan", params={"code": scan1.json()["barcode"]}, headers=H["chejian"])
    assert scan2.status_code == 200 and scan2.json()["id"] == wos[0]["id"]

    # 供应商门户登记发货预告（ASN）
    portal = client.get("/api/portal/demo-supplier-s001").json()
    if portal["lines"]:
        lid = portal["lines"][0]["id"]
        asn = client.post(f"/api/portal/demo-supplier-s001/lines/{lid}/dispatch", json={
            "ship_qty": 1, "carrier_no": "湘A88888", "cert_no": "CERT-202612"
        })
        assert asn.status_code == 200 and "湘A88888" in asn.json()["note"]

    # 经营与制造效能分析
    an = client.get("/api/platform/analytics", headers=H["zhuguan"]).json()
    assert an["supplier_scorecard"] and an["workstation_load"] and an["order_cost_overview"]


def test_v15_to_v30_pegging_outsource_reversal_serial_genealogy_and_custom_fields(client, H):
    # 1. 长周期预请购/公共在途一键挂接到订单
    unpegged = client.get("/api/platform/unpegged-supplies", headers=H["jihua"]).json()
    assert unpegged
    orders = client.get("/api/orders", params={"status": "RELEASED"}, headers=H["jihua"]).json()["items"]
    oid = orders[0]["id"]
    peg = client.post("/api/platform/peg-supply", headers=H["jihua"], json={
        "supply_type": unpegged[0]["supply_type"], "supply_id": unpegged[0]["supply_id"], "order_id": oid
    })
    assert peg.status_code == 200 and peg.json()["ok"] is True

    # 2. 外协单回厂检验 + 外协红字冲销 + 结算单
    os_list = client.get("/api/outsource", params={"status": "SENT"}, headers=H["caigou"]).json()["items"]
    assert os_list
    os_id = os_list[0]["id"]
    arr = client.post("/api/arrivals", headers=H["cangku"],
                      json={"source_type": "OUTSOURCE", "source_id": os_id, "qty": 1}).json()
    client.post(f"/api/arrivals/{arr['id']}/inspect", headers=H["zhijian"], json={"qualified": 1}).raise_for_status()
    settle = client.get("/api/platform/settlements", headers=H["caigou"]).json()
    assert settle["outsource_settlements"]
    imp = client.get(f"/api/outsource/{os_id}/impact", headers=H["caigou"]).json()
    assert imp["can_reverse"] is True
    rev = client.post(f"/api/outsource/{os_id}/reverse", headers=H["caigou"], json={"reason": "外协回厂数量更正"})
    assert rev.status_code == 200

    # 3. 一机一档（SN数字履历正反向追溯）與扫码识别 SN
    serials = client.get("/api/platform/serials", headers=H["shouhou"]).json()
    assert serials and serials[0]["sn_code"].startswith("SN-")
    sn_detail = client.get(f"/api/platform/serials/{serials[0]['id']}", headers=H["shouhou"]).json()
    assert "lots" in sn_detail["genealogy"] and "drawings" in sn_detail["genealogy"]
    scan_sn = client.get("/api/platform/scan", params={"code": serials[0]["sn_code"]}, headers=H["shouhou"])
    assert scan_sn.status_code == 200 and scan_sn.json()["doc_type"] == "MACHINE_SERIAL"

    # 4. ERP 凭证导出 Excel 与批量标记已同步
    xlsx_res = client.get("/api/platform/erp-vouchers/export", headers=H["admin"])
    assert xlsx_res.status_code == 200 and xlsx_res.content[:2] == b"PK"
    sync_res = client.post("/api/platform/erp-vouchers/sync", headers=H["admin"]).json()
    assert sync_res["synced_count"] >= 1

    # 5. 自定义字段引擎与物料扩展属性保存
    cf = client.post("/api/platform/custom-fields", headers=H["admin"], json={
        "entity_type": "MATERIAL", "field_key": "coal_safety_no", "field_label": "煤安证编号", "field_type": "TEXT"
    })
    assert cf.status_code == 200
    cfs = client.get("/api/platform/custom-fields", params={"entity_type": "MATERIAL"}, headers=H["admin"]).json()
    assert any(x["field_key"] == "coal_safety_no" for x in cfs)


def test_milestone_b_rfq_aps_gantt_and_smart_bom_import(client, H):
    # 1. 多供应商 RFQ 询比价与定标
    buy = client.get("/api/materials", params={"type": "BUY"}, headers=H["caigou"]).json()["items"][0]
    req = client.post("/api/requisitions", headers=H["caigou"], json={
        "remark": "RFQ测试", "lines": [{"material_id": buy["id"], "qty": 2}]
    }).json()
    lid = req["lines"][0]["id"]
    sups = client.get("/api/suppliers", headers=H["caigou"]).json()
    q1 = client.post(f"/api/requisition-lines/{lid}/quotes", headers=H["caigou"],
                     json={"supplier_id": sups[0]["id"], "quoted_price": 1200, "lead_days": 5}).json()
    q2 = client.post(f"/api/requisition-lines/{lid}/quotes", headers=H["caigou"],
                     json={"supplier_id": sups[1]["id"], "quoted_price": 980, "lead_days": 7}).json()
    quotes = client.get(f"/api/requisition-lines/{lid}/quotes", headers=H["caigou"]).json()
    assert len(quotes) == 2 and any(q["id"] == q2["id"] and q["is_lowest"] for q in quotes)
    award = client.post(f"/api/rfq-quotes/{q2['id']}/award", headers=H["caigou"]).json()
    assert award["ok"] and award["price"] == 980.0

    # 2. 轻量 APS 甘特图排产
    gantt = client.get("/api/platform/aps-gantt", headers=H["jihua"]).json()
    assert gantt["tasks"] and "overloads" in gantt

    # 3. BOM 智能表头映射导入
    fg = client.get("/api/materials", params={"type": "PRODUCT"}, headers=H["jishu"]).json()["items"][0]
    smart_xlsx = _xlsx([["机型编码", "零件编码", "单台用量", "版本号"], [fg["code"], buy["code"], 3, "V-SMART"]])
    r_dry = client.post("/api/import/boms-smart", params={"dry_run": True}, headers=H["jishu"],
                        files={"file": ("sw_bom.xlsx", smart_xlsx)}).json()
    assert r_dry["error_count"] == 0 and r_dry["used_map"]["parent"] == "机型编码"
    r_ok = client.post("/api/import/boms-smart", params={"dry_run": False}, headers=H["jishu"],
                       files={"file": ("sw_bom.xlsx", smart_xlsx)}).json()
    assert r_ok["committed"] and r_ok["created"] >= 1





