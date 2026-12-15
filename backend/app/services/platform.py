"""通用离散制造与非标装备协同平台引擎（Platform Engine）。

将标杆企业（如湖南一二矿山科技）的定制能力抽象为可复用的通用制造平台模块：
  1. 租户/工厂配置中心与行业预设包（非标重工 ETO、通用机械 MTO、机电装配 MTS）
  2. BOM 多版本差异对比（ECN Diff）与非标订单专属 BOM 派生（Baseline → Order BOM）
  3. 工序级车间流转卡（Routing Operations）、扫码防呆校验与工时统计（借鉴 ktg-mes）
  4. 单机实时材料与外协成本透视（BOM 标准预算 vs 实领批次成本 + 外协加工费 + 异常损耗）
  5. 外部财务 ERP（用友 U8/U9、金蝶云星空）标准出入库单据连接器导出
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.errors import BizError
from ..models import (Arrival, Bom, BomLine, CustomFieldDef, Drawing, DrawingVersion, IncomingException,
                      MachineSerial, Material, MaterialType, OrderIssue, OrderStatus, OutsourceOrder,
                      PickLine, PickList, PurchaseOrder, PurchaseOrderLine, RequisitionLine, RfqQuote, Role,
                      SalesOrder, Setting, ShipmentPlan, StockLot, StockTxn, Supplier, TxnType, User,
                      WorkOrder, WorkOrderOperation, ZERO, now)
from .common import D, audit, dumps, get_or_404
from .drawings import required_drawings

# ------------------------------------------------------------------ 1. 平台配置中心与行业预设包

PLATFORM_DEFAULTS = {
    "tenant_company": "湖南一二矿山科技有限公司",
    "tenant_brand": "U9 生产协同平台",
    "industry_preset": "HEAVY_MINING_ETO",
    "kitting_freeze_enabled": "1",        # 1=冻结已分配预占防抖动，0=全动态按优先级重排
    "enforce_drawing_confirm": "1",       # 1=开工/发外协强制校验受控图纸确认
    "enforce_op_complete_before_report": "0",  # 1=自制报工前要求末道工序完工
    "erp_connector_type": "YONYOU_U8",    # YONYOU_U8 / YONYOU_U9 / KINGDEE_K3 / STANDALONE
    "im_webhook_url": "",                 # V2.0 企业微信/钉钉/飞书机器人 Webhook 地址
    "im_webhook_enabled": "0",            # 1=开启 CRITICAL 预警与图纸 Hold 实时群推送
    "mask_customer_roles": "WORKSHOP",    # V3.0 角色级客户名脱敏（逗号分隔角色码）
    "hide_price_roles": "WORKSHOP,QUALITY",  # V3.0 角色级采购/外协单价隐藏（逗号分隔角色码）
    "default_routing_template": json.dumps([
        {"seq": 10, "op_code": "OP10", "op_name": "数控下料与坡口", "workstation": "下料跨", "std_hours": 4},
        {"seq": 20, "op_code": "OP20", "op_name": "结构拼焊与探伤", "workstation": "重型焊接跨", "std_hours": 12},
        {"seq": 30, "op_code": "OP30", "op_name": "退火去应力与喷砂", "workstation": "热处理/表面跨", "std_hours": 6},
        {"seq": 40, "op_code": "OP40", "op_name": "龙门镗铣精加工", "workstation": "精密机加跨", "std_hours": 10},
        {"seq": 50, "op_code": "OP50", "op_name": "终检与防锈涂装", "workstation": "质检涂装区", "std_hours": 3},
    ], ensure_ascii=False),
}

INDUSTRY_PRESETS = {
    "HEAVY_MINING_ETO": {
        "code": "HEAVY_MINING_ETO",
        "name": "重型矿山与工程装备（按单非标 ETO）",
        "description": "适用于天井钻机、掘进机、非标重装：开启预占冻结防抖、受控图纸强准入、支持非标订单专属 BOM 派生与五道重工机加焊接工序。",
        "settings": {
            "kitting_freeze_enabled": "1",
            "enforce_drawing_confirm": "1",
            "enforce_op_complete_before_report": "0",
            "erp_connector_type": "YONYOU_U8",
            "default_routing_template": PLATFORM_DEFAULTS["default_routing_template"],
        },
    },
    "GENERAL_MACHINERY_MTO": {
        "code": "GENERAL_MACHINERY_MTO",
        "name": "通用机械与泵阀减速机（按单装配 MTO）",
        "description": "适用于标准机型选配生产：开启预占冻结、受控图纸准入，采用三道机加装配标准工序模板。",
        "settings": {
            "kitting_freeze_enabled": "1",
            "enforce_drawing_confirm": "1",
            "enforce_op_complete_before_report": "1",
            "erp_connector_type": "KINGDEE_K3",
            "default_routing_template": json.dumps([
                {"seq": 10, "op_code": "OP10", "op_name": "毛坯车削加工", "workstation": "数控车床组", "std_hours": 3},
                {"seq": 20, "op_code": "OP20", "op_name": "磨削与齿轮啮合检", "workstation": "精加工组", "std_hours": 4},
                {"seq": 30, "op_code": "OP30", "op_name": "部装与气密测试", "workstation": "部装线", "std_hours": 2},
            ], ensure_ascii=False),
        },
    },
    "AGILE_EQUIPMENT_MTS": {
        "code": "AGILE_EQUIPMENT_MTS",
        "name": "轻型机电与标准产线（敏捷备库 MTS）",
        "description": "适用于短交期快周转制造：每次重算按纯优先级动态重排库存，简化图纸门禁。",
        "settings": {
            "kitting_freeze_enabled": "0",
            "enforce_drawing_confirm": "0",
            "enforce_op_complete_before_report": "0",
            "erp_connector_type": "STANDALONE",
            "default_routing_template": json.dumps([
                {"seq": 10, "op_code": "OP10", "op_name": "钣金折弯成形", "workstation": "钣金工段", "std_hours": 2},
                {"seq": 20, "op_code": "OP20", "op_name": "电气接线与点检", "workstation": "电装工段", "std_hours": 2},
            ], ensure_ascii=False),
        },
    },
}


def get_platform_config(db: Session) -> dict:
    out = {}
    for k, default in PLATFORM_DEFAULTS.items():
        row = db.get(Setting, k)
        val = row.value if row and row.value != "" else default
        if k == "default_routing_template":
            try:
                out[k] = json.loads(val)
            except ValueError:
                out[k] = json.loads(default)
        else:
            out[k] = val
    out["presets"] = list(INDUSTRY_PRESETS.values())
    return out


def save_platform_config(db: Session, user: User, data: dict) -> dict:
    preset_code = data.get("apply_preset")
    if preset_code:
        preset = INDUSTRY_PRESETS.get(preset_code)
        if not preset:
            raise BizError("未知的行业预设模板")
        data = {**data, "industry_preset": preset_code, **preset["settings"]}
    for k in PLATFORM_DEFAULTS:
        if k in data and data[k] is not None:
            v = data[k]
            if k == "default_routing_template" and not isinstance(v, str):
                v = json.dumps(v, ensure_ascii=False)
            row = db.get(Setting, k)
            if row:
                row.value = str(v)
            else:
                db.add(Setting(key=k, value=str(v)))
    db.flush()
    audit(db, user.id, "PLATFORM_CONFIG", "Setting", None, {k: data.get(k) for k in PLATFORM_DEFAULTS if k in data})
    return get_platform_config(db)


# ------------------------------------------------------------------ 2. BOM 多版本 ECN 差异对比 & 非标订单 BOM 派生

def compare_boms(db: Session, base_bom_id: int, target_bom_id: int) -> dict:
    """像 Git Diff 一样对比两个 BOM 版本（或不同机型 BOM）的增删改明细，自动生成 ECN 变更摘要。"""
    b1 = get_or_404(db, Bom, base_bom_id, "基准 BOM")
    b2 = get_or_404(db, Bom, target_bom_id, "目标 BOM")
    map1 = {ln.child_id: ln for ln in b1.lines}
    map2 = {ln.child_id: ln for ln in b2.lines}
    all_cids = sorted(set(map1) | set(map2))
    added, removed, changed, unchanged = [], [], [], []
    for cid in all_cids:
        l1, l2 = map1.get(cid), map2.get(cid)
        m = (l2 or l1).child
        base_info = {"material_id": cid, "code": m.code, "name": m.name, "spec": m.spec,
                     "unit": m.unit, "type": m.type, "drawing_no": m.drawing_no}
        if l1 is None:
            added.append({**base_info, "change": "ADDED", "before_qty": ZERO, "after_qty": D(l2.qty_per),
                          "before_scrap": ZERO, "after_scrap": D(l2.scrap_rate), "delta_qty": D(l2.qty_per)})
        elif l2 is None:
            removed.append({**base_info, "change": "REMOVED", "before_qty": D(l1.qty_per), "after_qty": ZERO,
                            "before_scrap": D(l1.scrap_rate), "after_scrap": ZERO, "delta_qty": -D(l1.qty_per)})
        else:
            q1, q2 = D(l1.qty_per), D(l2.qty_per)
            s1, s2 = D(l1.scrap_rate), D(l2.scrap_rate)
            if q1 != q2 or s1 != s2:
                changed.append({**base_info, "change": "MODIFIED", "before_qty": q1, "after_qty": q2,
                                "before_scrap": s1, "after_scrap": s2, "delta_qty": q2 - q1})
            else:
                unchanged.append({**base_info, "change": "UNCHANGED", "before_qty": q1, "after_qty": q2,
                                  "before_scrap": s1, "after_scrap": s2, "delta_qty": ZERO})
    return {
        "base": {"id": b1.id, "material": f"{b1.material.code} {b1.material.name}", "version": b1.version},
        "target": {"id": b2.id, "material": f"{b2.material.code} {b2.material.name}", "version": b2.version},
        "summary": {"added": len(added), "removed": len(removed), "modified": len(changed), "unchanged": len(unchanged)},
        "diff": added + removed + changed,
        "all_lines": added + removed + changed + unchanged,
    }


def customize_order_bom(db: Session, user: User, order_id: int, lines: list[dict], reason: str) -> dict:
    """非标订单专属 BOM 派生（EBOM → Order BOM）：
    在标准机型 BOM 基础上，仅针对当前非标订单增删改局部子件，更新该订单的冻结 BOM 树，不影响标准机型主 BOM。"""
    if not reason.strip():
        raise BizError("非标订单 BOM 变更必须填写技改/定制原因")
    o = get_or_404(db, SalesOrder, order_id, "销售订单")
    if o.status not in (OrderStatus.PLANNED, OrderStatus.RELEASED):
        raise BizError("只有已录入或已下达（未开始总装）的订单可调整专属 BOM")
    if not lines:
        raise BizError("专属 BOM 至少保留一行子件")
    seen = set()
    new_top: list[list] = []
    for item in lines:
        cid = int(item["material_id"])
        qty_per = D(item["qty_per"])
        scrap = D(item.get("scrap_rate", 0))
        if cid == o.product_id:
            raise BizError("子件不能是整机自身")
        if cid in seen:
            raise BizError("同一订单 BOM 中子件不能重复")
        if qty_per <= 0:
            raise BizError("单位用量必须大于 0")
        get_or_404(db, Material, cid, "子件物料")
        seen.add(cid)
        new_top.append([cid, str(qty_per * (1 + scrap))])

    # 读取或初始化订单 BOM 树，并补齐新增自制/外协子件的下级展开
    from .orders import active_bom, bom_snapshot
    if o.bom_snapshot:
        tree = json.loads(o.bom_snapshot)
    else:
        top_bom = db.get(Bom, o.bom_id) if o.bom_id else active_bom(db, o.product_id)
        tree = bom_snapshot(db, top_bom) if top_bom else {}
    before_top = tree.get(str(o.product_id), [])
    tree[str(o.product_id)] = new_top
    stack = [cid for cid, _ in new_top]
    while stack:
        mid = stack.pop()
        if str(mid) in tree:
            continue
        b = active_bom(db, mid)
        tree[str(mid)] = [[ln.child_id, str(D(ln.qty_per) * (1 + D(ln.scrap_rate)))] for ln in b.lines] if b else []
        if b:
            stack.extend(ln.child_id for ln in b.lines)
    o.bom_snapshot = json.dumps(tree, ensure_ascii=False)
    o.is_nonstandard = True
    audit(db, user.id, "ORDER_BOM_CUSTOMIZE", "SalesOrder", o.id,
          {"reason": reason, "before": before_top, "after": new_top})
    return {"order_id": o.id, "order_no": o.order_no, "is_nonstandard": o.is_nonstandard, "top_count": len(new_top)}


# ------------------------------------------------------------------ 3. 工序级流转卡与车间扫码防呆

def init_wo_operations(db: Session, wo_id: int, operations: list[dict] | None = None) -> list[WorkOrderOperation]:
    """为自制加工任务初始化工序路线（未传则按平台配置的默认工序模板生成）。"""
    w = get_or_404(db, WorkOrder, wo_id, "自制任务")
    if w.operations:
        return w.operations
    tpl = operations if operations is not None else get_platform_config(db)["default_routing_template"]
    for i, item in enumerate(tpl, 1):
        w.operations.append(WorkOrderOperation(
            seq=int(item.get("seq") or i * 10),
            op_code=str(item.get("op_code") or f"OP{i * 10}"),
            op_name=str(item["op_name"]),
            workstation=str(item.get("workstation") or ""),
            std_hours=D(item.get("std_hours", 0)),
        ))
    db.flush()
    return w.operations


def report_wo_operation(db: Session, user: User, op_id: int, action: str, done_qty: Decimal | None = None,
                        actual_hours: Decimal | None = None, worker: str = "", remark: str = "") -> WorkOrderOperation:
    """工序级开工/报工：同时联动校验受控图纸是否因重大变更被 Hold。"""
    op = get_or_404(db, WorkOrderOperation, op_id, "工序")
    w = op.work_order
    if w.status in ("CANCELLED", "DONE"):
        raise BizError("所属自制任务已结束或取消")
    from .drawings import assert_not_held
    assert_not_held(db, "WORK_ORDER", w.id)
    ts = now()
    if action == "start":
        op.status = "WORKING"
        op.started_at = op.started_at or ts
        if worker:
            op.worker = worker
    elif action == "complete":
        q = D(done_qty) if done_qty is not None else D(w.qty)
        if q <= 0 or q > D(w.qty):
            raise BizError(f"工序完工数量应在 0 ~ {D(w.qty):g} 之间")
        op.done_qty = q
        if actual_hours is not None:
            op.actual_hours = D(actual_hours)
        if worker:
            op.worker = worker
        if remark:
            op.remark = remark
        op.started_at = op.started_at or ts
        op.completed_at = ts
        op.status = "DONE"
    else:
        raise BizError("未知的工序动作")
    audit(db, user.id, f"WO_OP_{action.upper()}", "WorkOrderOperation", op.id,
          {"wo_no": w.wo_no, "op": op.op_name, "qty": op.done_qty, "hours": op.actual_hours})
    db.flush()
    return op


def traveler_card(db: Session, doc_type: str, doc_id: int) -> dict:
    """一物一码车间流转卡（支持扫码枪/手机扫码核对图纸版本、暂停红警、工序进度与领料明细）。"""
    doc_type = doc_type.upper()
    if doc_type in ("WO", "WORK_ORDER"):
        w = get_or_404(db, WorkOrder, doc_id, "自制任务")
        if not w.operations:
            init_wo_operations(db, w.id)
        dwgs = required_drawings(db, "WORK_ORDER", w.id)
        held = any(d["hold"] for d in dwgs)
        return {
            "barcode": f"BC:WO:{w.id}:{w.wo_no}",
            "doc_type": "WORK_ORDER",
            "id": w.id,
            "no": w.wo_no,
            "title": f"自制加工流转卡 · {w.wo_no}",
            "material": f"{w.material.code} {w.material.name}",
            "drawing_no": w.material.drawing_no,
            "qty": D(w.qty),
            "done_qty": D(w.done_qty),
            "status": w.status,
            "order_no": w.order.order_no if w.order else "备库生产",
            "planned_finish": w.planned_finish,
            "hold_alert": held,
            "drawings": dwgs,
            "operations": [
                {"id": op.id, "seq": op.seq, "op_code": op.op_code, "op_name": op.op_name,
                 "workstation": op.workstation, "std_hours": D(op.std_hours), "actual_hours": D(op.actual_hours),
                 "done_qty": D(op.done_qty), "status": op.status, "worker": op.worker,
                 "completed_at": op.completed_at}
                for op in w.operations
            ],
        }
    if doc_type in ("SO", "SALES_ORDER", "ORDER"):
        o = get_or_404(db, SalesOrder, doc_id, "销售订单")
        dwgs = required_drawings(db, "SALES_ORDER", o.id)
        return {
            "barcode": f"BC:SO:{o.id}:{o.order_no}",
            "doc_type": "SALES_ORDER",
            "id": o.id,
            "no": o.order_no,
            "title": f"整机总装流转卡 · {o.order_no}",
            "customer": o.customer,
            "material": f"{o.product.code} {o.product.name}",
            "qty": D(o.qty),
            "status": o.status,
            "station": o.station,
            "due_date": o.due_date,
            "hold_alert": any(d["hold"] for d in dwgs),
            "drawings": dwgs,
        }
    if doc_type in ("PK", "PICK"):
        p = get_or_404(db, PickList, doc_id, "领料单")
        return {
            "barcode": f"BC:PK:{p.id}:{p.pick_no}",
            "doc_type": "PICK",
            "id": p.id,
            "no": p.pick_no,
            "title": f"车间领料流转单 · {p.pick_no}",
            "status": p.status,
            "lines": [{"code": ln.material.code, "name": ln.material.name, "qty": D(ln.qty), "unit": ln.material.unit}
                      for ln in p.lines],
        }
    raise BizError("不支持的流转卡类型")


# ------------------------------------------------------------------ 4. 单机实时材料与外协成本核算

def _latest_unit_price(db: Session, material_id: int) -> Decimal:
    """获取物料标准参考单价：优先取最近采购成交价 → 外协单价 → 库存批次均价。"""
    po_price = db.scalar(
        select(PurchaseOrderLine.price).join(PurchaseOrder)
        .where(PurchaseOrderLine.material_id == material_id, PurchaseOrder.status.in_(["APPROVED", "CLOSED"]),
               PurchaseOrderLine.price > 0)
        .order_by(PurchaseOrder.order_date.desc(), PurchaseOrderLine.id.desc()).limit(1)
    )
    if po_price and D(po_price) > 0:
        return D(po_price)
    os_price = db.scalar(
        select(OutsourceOrder.price).where(OutsourceOrder.material_id == material_id, OutsourceOrder.price > 0)
        .order_by(OutsourceOrder.id.desc()).limit(1)
    )
    if os_price and D(os_price) > 0:
        return D(os_price)
    lot_cost = db.scalar(
        select(func.avg(StockLot.unit_cost)).where(StockLot.material_id == material_id, StockLot.unit_cost > 0)
    )
    return D(lot_cost or 0)


def order_cost_analysis(db: Session, order_id: int) -> dict:
    """单机材料与外协实时成本透视：
    对比【冻结 BOM 预算成本】与【已过账领料实际批次成本 + 关联外协加工费】，实时反映单机毛利与超耗。"""
    o = get_or_404(db, SalesOrder, order_id, "销售订单")
    from .orders import pick_plan
    plan = pick_plan(db, o)

    # 汇总该订单过账领料单中实际扣减的批次成本
    actual_by_mat: dict[int, Decimal] = {}
    picks = db.scalars(select(PickList).where(PickList.order_id == o.id, PickList.status == "POSTED")).all()
    for pk in picks:
        for ln in pk.lines:
            net_qty = max(D(ln.qty) - D(ln.returned_qty), ZERO)
            if net_qty <= 0:
                continue
            lots = json.loads(ln.lots or "[]")
            cost_sum = ZERO
            accounted = ZERO
            for ent in lots:
                lot = db.get(StockLot, ent.get("lot_id"))
                take = max(D(ent.get("qty", 0)) - D(ent.get("returned", 0)), ZERO)
                if lot and take > 0:
                    cost_sum += take * D(lot.unit_cost)
                    accounted += take
            if accounted < net_qty:
                cost_sum += (net_qty - accounted) * _latest_unit_price(db, ln.material_id)
            actual_by_mat[ln.material_id] = actual_by_mat.get(ln.material_id, ZERO) + cost_sum

    # 关联该订单的外协单费用与自制工时
    os_orders = db.scalars(select(OutsourceOrder).where(
        OutsourceOrder.order_id == o.id, OutsourceOrder.status != "CANCELLED")).all()
    outsource_cost = sum((D(x.qty) * D(x.price) for x in os_orders), ZERO)

    wos = db.scalars(select(WorkOrder).where(WorkOrder.order_id == o.id, WorkOrder.status != "CANCELLED")).all()
    std_hours = ZERO
    actual_hours = ZERO
    for w in wos:
        for op in w.operations:
            std_hours += D(op.std_hours)
            actual_hours += D(op.actual_hours)

    lines_out = []
    budget_total = ZERO
    actual_mat_total = ZERO
    for p in plan:
        mid = p["material_id"]
        ref_price = _latest_unit_price(db, mid)
        budget_amt = (D(p["required"]) * ref_price).quantize(Decimal("0.01"))
        actual_amt = actual_by_mat.get(mid, D(p["issued"]) * ref_price).quantize(Decimal("0.01"))
        budget_total += budget_amt
        actual_mat_total += actual_amt
        lines_out.append({
            "material_id": mid,
            "code": p["code"],
            "name": p["name"],
            "unit": p["unit"],
            "required_qty": D(p["required"]),
            "issued_qty": D(p["issued"]),
            "unit_price": ref_price.quantize(Decimal("0.01")),
            "budget_cost": budget_amt,
            "actual_cost": actual_amt,
            "variance": (actual_amt - budget_amt).quantize(Decimal("0.01")),
        })

    total_actual = (actual_mat_total + outsource_cost).quantize(Decimal("0.01"))
    return {
        "order_id": o.id,
        "order_no": o.order_no,
        "customer": o.customer,
        "product": f"{o.product.code} {o.product.name}",
        "qty": D(o.qty),
        "budget_material_cost": budget_total,
        "actual_material_cost": actual_mat_total,
        "outsource_cost": outsource_cost.quantize(Decimal("0.01")),
        "total_actual_cost": total_actual,
        "variance": (total_actual - budget_total).quantize(Decimal("0.01")),
        "work_hours": {"std_hours": std_hours, "actual_hours": actual_hours},
        "lines": lines_out,
    }


# ------------------------------------------------------------------ 5. 用友 U8 / 金蝶 ERP 标准出入库凭证连接器

ERP_VOUCHER_MAP = {
    TxnType.PURCHASE_IN: ("RdRecord01", "采购入库单"),
    TxnType.OUTSOURCE_IN: ("RdRecord01", "委外入库单"),
    TxnType.CONCESSION_IN: ("RdRecord01", "让步接收入库单"),
    TxnType.PRODUCE_IN: ("RdRecord10", "产成品/半成品入库单"),
    TxnType.FINISHED_IN: ("RdRecord10", "整机完工入库单"),
    TxnType.PICK_OUT: ("RdRecord11", "材料出库单"),
    TxnType.PICK_RETURN: ("RdRecord11", "生产退料单（红字）"),
    TxnType.SHIP_OUT: ("RdRecord32", "销售出库单"),
    TxnType.SPARE_SALE_OUT: ("RdRecord32", "售后备件销售出库单"),
    TxnType.SPARE_USE_OUT: ("RdRecord11", "售后维修领料单"),
    TxnType.REVERSAL: ("RdRecord01", "红字冲销单"),
}


def export_erp_vouchers(db: Session, date_from: date | None = None, date_to: date | None = None,
                        limit: int = 200) -> dict:
    """将本系统的库存流水转换为用友 U8 / 金蝶云星空标准库存单据格式，供财务一键对账或 API 同步。"""
    erp_type = get_platform_config(db)["erp_connector_type"]
    q = select(StockTxn).order_by(StockTxn.id.desc()).limit(min(limit, 1000))
    if date_from:
        q = q.where(StockTxn.created_at >= date_from)
    if date_to:
        from datetime import timedelta
        q = q.where(StockTxn.created_at < date_to + timedelta(days=1))
    txns = db.scalars(q).all()
    vouchers = []
    for t in txns:
        v_code, v_name = ERP_VOUCHER_MAP.get(t.txn_type, ("RdRecord08", "其他出入库单"))
        lot = db.get(StockLot, t.lot_id) if t.lot_id else None
        unit_cost = D(lot.unit_cost) if lot else ZERO
        so = db.get(SalesOrder, t.order_id) if t.order_id else None
        vouchers.append({
            "txn_id": t.id,
            "erp_system": erp_type,
            "voucher_type": v_code,
            "voucher_name": v_name,
            "voucher_no": f"U9-{t.id:06d}",
            "biz_date": t.created_at.date().isoformat(),
            "warehouse_code": t.warehouse.code,
            "warehouse_name": t.warehouse.name,
            "material_code": t.material.code,
            "material_name": t.material.name,
            "spec": t.material.spec,
            "unit": t.material.unit,
            "lot_no": lot.lot_no if lot else "",
            "qty": float(t.qty),
            "unit_cost": float(unit_cost),
            "amount": float((abs(D(t.qty)) * unit_cost).quantize(Decimal("0.01"))),
            "order_no": so.order_no if so else "",
            "customer": t.customer or (so.customer if so else ""),
            "ref_doc": f"{t.ref_type}#{t.ref_id}" if t.ref_id else t.ref_id or t.ref_type,
            "erp_sync_status": t.erp_sync_status,
            "erp_voucher_no": t.erp_voucher_no or f"U9-{t.id:06d}",
            "erp_synced_at": t.erp_synced_at,
        })
    return {"erp_connector_type": erp_type, "count": len(vouchers), "vouchers": vouchers}


def mark_erp_vouchers_synced(db: Session, user: User, txn_ids: list[int] | None = None) -> dict:
    """V2.0 批量标记库存出入库凭证已同步至用友 U8 / 金蝶 ERP，防止重复生成财务凭证。"""
    q = select(StockTxn).where(StockTxn.erp_sync_status == "PENDING")
    if txn_ids:
        q = q.where(StockTxn.id.in_(txn_ids))
    rows = db.scalars(q.limit(500)).all()
    ts = now()
    for t in rows:
        t.erp_sync_status = "SYNCED"
        t.erp_voucher_no = t.erp_voucher_no or f"U8-{ts:%y%m%d}-{t.id:05d}"
        t.erp_synced_at = ts
    audit(db, user.id, "ERP_SYNC", "StockTxn", None, {"synced_count": len(rows)})
    db.flush()
    return {"synced_count": len(rows)}


def export_erp_vouchers_excel(db: Session, only_pending: bool = False) -> bytes:
    """V2.0 导出用友 U8 / 金蝶云星空标准出入库单据 Excel 文件。"""
    import io
    from openpyxl import Workbook
    data = export_erp_vouchers(db, limit=1000)
    rows = [v for v in data["vouchers"] if not only_pending or v["erp_sync_status"] == "PENDING"]
    wb = Workbook()
    ws = wb.active
    ws.title = "ERP标准出入库凭证"
    headers = ["ERP系统", "单据类型码", "单据名称", "凭证号", "业务日期", "仓库编码", "仓库名称",
               "物料编码", "物料名称", "规格", "单位", "批次号", "数量", "单价", "金额", "关联订单", "客户", "同步状态"]
    ws.append(headers)
    for v in rows:
        ws.append([
            v["erp_system"], v["voucher_type"], v["voucher_name"], v["voucher_no"], v["biz_date"],
            v["warehouse_code"], v["warehouse_name"], v["material_code"], v["material_name"],
            v["spec"], v["unit"], v["lot_no"], v["qty"], v["unit_cost"], v["amount"],
            v["order_no"], v["customer"], v["erp_sync_status"]
        ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ 6. 车间扫码解析引擎（PDA / 手机 / 工位终端统一入口）

def resolve_barcode(db: Session, code: str) -> dict:
    """解析条码/单号（支持 BC:WO:1:WO... 标准条码，也支持直接输入 WO.../SO.../PK... 单号）。"""
    raw = (code or "").strip().upper()
    if not raw:
        raise BizError("请扫描或输入条码/单号")
    if raw.startswith("BC:"):
        parts = raw.split(":")
        if len(parts) >= 3 and parts[2].isdigit():
            return traveler_card(db, parts[1], int(parts[2]))
    wo = db.scalar(select(WorkOrder).where(WorkOrder.wo_no == raw))
    if wo:
        return traveler_card(db, "WO", wo.id)
    so = db.scalar(select(SalesOrder).where(SalesOrder.order_no == raw))
    if so:
        return traveler_card(db, "SO", so.id)
    pk = db.scalar(select(PickList).where(PickList.pick_no == raw))
    if pk:
        return traveler_card(db, "PK", pk.id)
    lot = db.scalar(select(StockLot).where(StockLot.lot_no == raw))
    if lot:
        return {
            "barcode": f"BC:LOT:{lot.id}:{lot.lot_no}",
            "doc_type": "LOT",
            "id": lot.id,
            "no": lot.lot_no,
            "title": f"物料批次追溯卡 · {lot.lot_no}",
            "material": f"{lot.material.code} {lot.material.name}",
            "warehouse": lot.warehouse.name,
            "qty": D(lot.qty),
            "received_at": lot.received_at,
            "status": "IN_STOCK" if D(lot.qty) > 0 else "DEPLETED",
            "hold_alert": False,
        }
    sn = db.scalar(select(MachineSerial).where(MachineSerial.sn_code == raw))
    if sn:
        return serial_genealogy_detail(db, sn.id)
    raise BizError(f"未找到条码或单号对应的单据：{code}", 404)


# ------------------------------------------------------------------ 7. 供应商门户：外协回厂交期回复 + 采购发运预告（ASN）

def portal_outsource_lines(db: Session, supplier_id: int) -> list[dict]:
    rows = db.scalars(
        select(OutsourceOrder).where(
            OutsourceOrder.supplier_id == supplier_id,
            OutsourceOrder.status.in_(["SENT", "PARTIAL"]),
        ).order_by(OutsourceOrder.expected_return, OutsourceOrder.id)
    ).all()
    return [
        {
            "id": o.id,
            "os_no": o.os_no,
            "code": o.material.code,
            "name": o.material.name,
            "drawing_no": o.drawing_no,
            "qty": D(o.qty),
            "arrived_qty": D(o.arrived_qty),
            "open_qty": o.open_qty,
            "sent_date": o.sent_date,
            "expected_return": o.expected_return,
            "supply_mode": o.supply_mode,
            "remark": o.remark,
        }
        for o in rows if o.open_qty > 0
    ]


def portal_dispatch_notice(db: Session, supplier, line_id: int, ship_qty: Decimal,
                           carrier_no: str = "", cert_no: str = "") -> dict:
    """供应商在门户登记发货预告（车牌/物流单号 + 材质炉号），自动同步到采购行备注并触发仓库待收货预警。"""
    ln = get_or_404(db, PurchaseOrderLine, line_id, "采购行")
    if ln.po.supplier_id != supplier.id:
        raise BizError("无权操作该订单", 403)
    ship_qty = D(ship_qty)
    if ship_qty <= 0 or ship_qty > ln.open_qty:
        raise BizError(f"发货数量应在 0 ~ {ln.open_qty:g} 之间")
    info = f"【已发运 {ship_qty:g}{ln.material.unit}】"
    if carrier_no:
        info += f" 物流/车牌:{carrier_no}"
    if cert_no:
        info += f" 材质/炉批号:{cert_no}"
    ln.supplier_note = (info + " " + (ln.supplier_note or ""))[:300]
    from .alerts import raise_alert
    from ..models import Role
    raise_alert(
        db, "ASN_DISPATCH", f"ASN:{ln.id}:{date.today().isoformat()}",
        f"供应商发运预告：{supplier.name} 发出 {ln.material.name} {ship_qty:g}{ln.material.unit}",
        info, "INFO", Role.WAREHOUSE, "PO", ln.po_id
    )
    return {"ok": True, "note": ln.supplier_note}


# ------------------------------------------------------------------ 8. 平台级制造运营与供应商绩效分析（Executive Analytics）

def analytics_summary(db: Session) -> dict:
    """多维度制造运营中心（对标 ERPNext / Odoo Manufacturing Analytics）：
    1. 供应商准时率、合格率、采购额排行
    2. 车间各班组/工位工序定额工时 vs 实耗工时效率
    3. 在制整机订单预算成本 vs 实际成本总览
    """
    from . import purchase as pu_svc
    suppliers = db.scalars(select(pu_svc.Supplier).where(pu_svc.Supplier.is_active.is_(True))).all()
    sup_rows = []
    for s in suppliers:
        po_lines = db.scalars(
            select(PurchaseOrderLine).join(PurchaseOrder).where(
                PurchaseOrder.supplier_id == s.id, PurchaseOrder.status.in_(["APPROVED", "CLOSED"])
            )
        ).all()
        arrivals = db.scalars(select(Arrival).where(Arrival.supplier_id == s.id, Arrival.status == "INSPECTED")).all()
        total_amount = sum((D(l.qty) * D(l.price) for l in po_lines), ZERO)
        on_time = sum(1 for l in po_lines if not l.promised_date or not l.need_date or l.promised_date <= l.need_date)
        on_time_rate = round(on_time / len(po_lines), 4) if po_lines else 1.0
        total_arr = sum((D(a.qty) for a in arrivals), ZERO)
        qual_arr = sum((D(a.qualified_qty) for a in arrivals), ZERO)
        pass_rate = round(float(qual_arr / total_arr), 4) if total_arr > 0 else 1.0
        sup_rows.append({
            "supplier_id": s.id,
            "code": s.code,
            "name": s.name,
            "is_outsourcer": s.is_outsourcer,
            "po_lines": len(po_lines),
            "total_amount": float(total_amount.quantize(Decimal("0.01"))),
            "on_time_rate": on_time_rate,
            "quality_pass_rate": pass_rate,
        })
    sup_rows.sort(key=lambda x: x["total_amount"], reverse=True)

    # 车间工位负荷与工序达成
    ops = db.scalars(select(WorkOrderOperation)).all()
    ws_map: dict[str, dict] = {}
    for op in ops:
        k = op.workstation or "未分配工位"
        st = ws_map.setdefault(k, {"workstation": k, "total_ops": 0, "done_ops": 0, "std_hours": ZERO, "actual_hours": ZERO})
        st["total_ops"] += 1
        if op.status == "DONE":
            st["done_ops"] += 1
        st["std_hours"] += D(op.std_hours)
        st["actual_hours"] += D(op.actual_hours)
    workstations = [
        {
            **v,
            "std_hours": float(v["std_hours"]),
            "actual_hours": float(v["actual_hours"]),
            "completion_rate": round(v["done_ops"] / v["total_ops"], 4) if v["total_ops"] else 0,
        }
        for v in ws_map.values()
    ]

    # 在制与已完工订单成本汇总
    orders = db.scalars(select(SalesOrder).where(SalesOrder.status.in_(
        [OrderStatus.RELEASED, OrderStatus.ASSEMBLING, OrderStatus.COMPLETED]))).all()
    order_costs = [order_cost_analysis(db, o.id) for o in orders[:20]]
    return {
        "tenant": get_platform_config(db)["tenant_company"],
        "supplier_scorecard": sup_rows,
        "workstation_load": workstations,
        "order_cost_overview": [
            {
                "order_id": c["order_id"],
                "order_no": c["order_no"],
                "customer": c["customer"],
                "product": c["product"],
                "budget_cost": float(c["budget_material_cost"]),
                "actual_cost": float(c["total_actual_cost"]),
                "variance": float(c["variance"]),
            }
            for c in order_costs
        ],
    }


# ------------------------------------------------------------------ 9. V1.5 长周期件预请购/公共在途 → 订单下达后一键挂接 (Pegging)

def unpegged_supplies(db: Session, material_id: int | None = None) -> list[dict]:
    """列出所有尚未绑定具体销售订单（order_id IS NULL）的在途采购行、请购行、自制任务、外协单。"""
    out = []
    q_po = select(PurchaseOrderLine).join(PurchaseOrder).where(
        PurchaseOrder.status == "APPROVED",
        PurchaseOrderLine.status.in_(["OPEN", "PARTIAL"]),
        PurchaseOrderLine.order_id.is_(None),
    )
    if material_id:
        q_po = q_po.where(PurchaseOrderLine.material_id == material_id)
    for ln in db.scalars(q_po).all():
        if ln.open_qty > 0:
            out.append({
                "supply_type": "PO_LINE",
                "supply_id": ln.id,
                "doc_no": f"{ln.po.po_no}-{ln.line_no}",
                "material_id": ln.material_id,
                "code": ln.material.code,
                "name": ln.material.name,
                "qty": float(ln.open_qty),
                "date": ln.promised_date or ln.need_date,
                "supplier": ln.po.supplier.name,
            })
    q_req = select(RequisitionLine).join(RequisitionLine.req).where(
        RequisitionLine.order_id.is_(None),
        RequisitionLine.po_line_id.is_(None),
    )
    if material_id:
        q_req = q_req.where(RequisitionLine.material_id == material_id)
    for rl in db.scalars(q_req).all():
        if rl.req.status in ("DRAFT", "CONFIRMED"):
            out.append({
                "supply_type": "REQ_LINE",
                "supply_id": rl.id,
                "doc_no": rl.req.req_no,
                "material_id": rl.material_id,
                "code": rl.material.code,
                "name": rl.material.name,
                "qty": float(rl.qty),
                "date": rl.need_date,
                "supplier": "",
            })
    return out


def peg_supply_to_order(db: Session, user: User, supply_type: str, supply_id: int, order_id: int) -> dict:
    """将提前备料的长周期预请购行或未结采购行挂接到指定整机订单（专属供应保护）。"""
    o = get_or_404(db, SalesOrder, order_id, "销售订单")
    if o.status not in OrderStatus.ACTIVE_FOR_KIT:
        raise BizError("目标订单不在生产期")
    if supply_type == "PO_LINE":
        ln = get_or_404(db, PurchaseOrderLine, supply_id, "采购行")
        ln.order_id = o.id
        doc_no = f"{ln.po.po_no}-{ln.line_no}"
    elif supply_type == "REQ_LINE":
        rl = get_or_404(db, RequisitionLine, supply_id, "请购行")
        rl.order_id = o.id
        doc_no = rl.req.req_no
    else:
        raise BizError("不支持的挂接单据类型")
    audit(db, user.id, "PEG_SUPPLY", supply_type, supply_id, {"order_no": o.order_no, "doc_no": doc_no})
    db.flush()
    return {"ok": True, "order_no": o.order_no, "doc_no": doc_no}


# ------------------------------------------------------------------ 10. V1.5 外协单行级影响分析与红字冲销 + 外协/工时对账结算单

def outsource_impact(db: Session, os_id: int) -> dict:
    """外协单回厂冲销前的影响分析（与采购行红字冲销对标）。"""
    from .purchase import _derived_lots, _lot_inflow, _lot_net_consumed
    os_doc = get_or_404(db, OutsourceOrder, os_id, "外协单")
    arrivals = db.scalars(select(Arrival).where(
        Arrival.source_type == "OUTSOURCE", Arrival.source_line_id == os_doc.id, Arrival.status != "REVERSED"
    )).all()
    items, blockers = [], []
    for a in arrivals:
        items.append({"type": "外协回厂单", "no": a.arrival_no, "qty": a.qty, "status": a.status})
        if a.lot_id:
            lot = db.get(StockLot, a.lot_id)
            consumed = D(a.qualified_qty) - D(lot.qty) if lot else D(a.qualified_qty)
            items.append({"type": "入库批次", "no": lot.lot_no if lot else "-", "qty": a.qualified_qty,
                          "remain": lot.qty if lot else 0})
            if consumed > 0:
                blockers.append(f"外协入库批次 {lot.lot_no if lot else '-'} 已被领用 {consumed:g}，需先退料")
        for e in db.scalars(select(IncomingException).where(IncomingException.arrival_id == a.id)).all():
            items.append({"type": "来料异常单", "no": e.exc_no, "qty": e.qty, "status": e.status})
            if e.status != "CLOSED":
                blockers.append(f"来料异常单 {e.exc_no} 未关闭")
    derived = _derived_lots(db, arrivals)
    for lot, e in derived:
        consumed = _lot_net_consumed(db, lot.id, lot.qty)
        if consumed > 0:
            blockers.append(f"异常单 {e.exc_no} 派生批次 {lot.lot_no} 已被领用 {consumed:g}")
    can_rev = (D(os_doc.arrived_qty) > 0 or D(os_doc.received_qty) > 0) and not blockers
    return {"os_id": os_doc.id, "os_no": os_doc.os_no, "items": items, "blockers": blockers, "can_reverse": can_rev}


def reverse_outsource(db: Session, user: User, os_id: int, reason: str) -> dict:
    """外协单红字冲销：冲回回厂合格入库批次，恢复外协单为 SENT 已发出待回厂状态。"""
    if not reason.strip():
        raise BizError("外协冲销必须填写原因")
    from .inventory import fifo_out
    from .purchase import _derived_lots
    os_doc = db.scalar(select(OutsourceOrder).where(OutsourceOrder.id == os_id).with_for_update())
    if not os_doc:
        raise BizError("外协单不存在", 404)
    imp = outsource_impact(db, os_id)
    if not imp["can_reverse"]:
        raise BizError("无法冲销外协单：" + ("；".join(imp["blockers"]) or "当前无回厂记录"))
    arrivals = db.scalars(select(Arrival).where(
        Arrival.source_type == "OUTSOURCE", Arrival.source_line_id == os_doc.id, Arrival.status != "REVERSED"
    ).with_for_update()).all()
    for a in arrivals:
        if a.lot_id:
            lot = db.scalar(select(StockLot).where(StockLot.id == a.lot_id).with_for_update())
            if lot and D(lot.qty) > 0:
                fifo_out(db, material_id=lot.material_id, warehouse_id=lot.warehouse_id, qty=D(lot.qty),
                         txn_type=TxnType.REVERSAL, ref_type="OUTSOURCE", ref_id=os_doc.id, user_id=user.id,
                         remark=f"外协冲销：{reason}", lot_id=lot.id)
        a.status = "REVERSED"
    for lot, e in _derived_lots(db, arrivals, lock=True):
        if D(lot.qty) > 0:
            fifo_out(db, material_id=lot.material_id, warehouse_id=lot.warehouse_id, qty=D(lot.qty),
                     txn_type=TxnType.REVERSAL, ref_type="OUTSOURCE", ref_id=os_doc.id, user_id=user.id,
                     remark=f"外协异常批次冲销：{reason}", lot_id=lot.id)
    os_doc.arrived_qty, os_doc.received_qty = ZERO, ZERO
    os_doc.status = "SENT"
    audit(db, user.id, "REVERSE_OUTSOURCE", "OutsourceOrder", os_doc.id, {"reason": reason})
    db.flush()
    return imp


def settlement_statements(db: Session) -> dict:
    """生成《外协厂商加工费对账结算单》与《车间工人计件工时结算单》。"""
    os_rows = db.scalars(select(OutsourceOrder).where(OutsourceOrder.received_qty > 0)).all()
    by_sup: dict[int, dict] = {}
    for o in os_rows:
        st = by_sup.setdefault(o.supplier_id, {
            "supplier_id": o.supplier_id, "supplier": o.supplier.name,
            "order_count": 0, "received_qty": ZERO, "payable_amount": ZERO, "items": []
        })
        amt = (D(o.received_qty) * D(o.price)).quantize(Decimal("0.01"))
        st["order_count"] += 1
        st["received_qty"] += D(o.received_qty)
        st["payable_amount"] += amt
        st["items"].append({
            "os_no": o.os_no, "code": o.material.code, "name": o.material.name,
            "received_qty": float(o.received_qty), "price": float(o.price), "amount": float(amt)
        })

    ops = db.scalars(select(WorkOrderOperation).where(WorkOrderOperation.status == "DONE")).all()
    by_worker: dict[str, dict] = {}
    for op in ops:
        wk = op.worker or "未署名班组"
        w_st = by_worker.setdefault(wk, {"worker": wk, "op_count": 0, "done_qty": ZERO, "std_hours": ZERO, "actual_hours": ZERO})
        w_st["op_count"] += 1
        w_st["done_qty"] += D(op.done_qty)
        w_st["std_hours"] += D(op.std_hours)
        w_st["actual_hours"] += D(op.actual_hours)
    return {
        "outsource_settlements": [
            {**v, "received_qty": float(v["received_qty"]), "payable_amount": float(v["payable_amount"])}
            for v in by_sup.values()
        ],
        "worker_piecework": [
            {**v, "done_qty": float(v["done_qty"]), "std_hours": float(v["std_hours"]), "actual_hours": float(v["actual_hours"])}
            for v in by_worker.values()
        ],
    }


# ------------------------------------------------------------------ 11. V2.0 一机一档（整机序列号 SN 质量与批次正反向追溯）

def ensure_machine_serials(db: Session, order: SalesOrder) -> list[MachineSerial]:
    """整机完工入库时，按台数自动生成出厂唯一序列号（SN）数字履历档案，冻结用料批次、供应商、外协与受控图纸版本。"""
    existing = db.scalars(select(MachineSerial).where(MachineSerial.order_id == order.id).order_by(MachineSerial.id)).all()
    if existing:
        return existing

    # 采集该订单所有过账领料批次与供应商来源
    lot_records = []
    picks = db.scalars(select(PickList).where(PickList.order_id == order.id, PickList.status == "POSTED")).all()
    for pk in picks:
        for ln in pk.lines:
            for ent in json.loads(ln.lots or "[]"):
                lot = db.get(StockLot, ent.get("lot_id"))
                sup = db.get(Supplier, lot.supplier_id) if lot and lot.supplier_id else None
                lot_records.append({
                    "material_id": ln.material_id,
                    "code": ln.material.code,
                    "name": ln.material.name,
                    "drawing_no": ln.material.drawing_no,
                    "lot_id": lot.id if lot else ent.get("lot_id"),
                    "lot_no": ent.get("lot_no", ""),
                    "qty": ent.get("qty", 0),
                    "supplier": sup.name if sup else (lot.source_type if lot else ""),
                })

    dwgs = [
        {"drawing_no": d["drawing_no"], "material": d["material"], "version": d["version"]}
        for d in required_drawings(db, "SALES_ORDER", order.id)
    ]
    wos = [
        {"wo_no": w.wo_no, "code": w.material.code, "name": w.material.name, "done_qty": float(w.done_qty)}
        for w in db.scalars(select(WorkOrder).where(WorkOrder.order_id == order.id)).all()
    ]
    genealogy = {"lots": lot_records, "drawings": dwgs, "work_orders": wos}

    from datetime import timedelta
    count = max(int(D(order.qty)), 1)
    created = []
    for idx in range(1, count + 1):
        sn_code = f"SN-{order.product.code.replace('CP-', '')}-{order.order_no[-6:]}-{idx:02d}"
        if db.scalar(select(MachineSerial).where(MachineSerial.sn_code == sn_code)):
            sn_code = f"{sn_code}-{order.id}"
        ms = MachineSerial(
            sn_code=sn_code,
            order_id=order.id,
            product_id=order.product_id,
            customer=order.customer,
            status="SHIPPED" if order.status == OrderStatus.SHIPPED else "IN_STOCK",
            manufactured_date=date.today(),
            warranty_until=date.today() + timedelta(days=365),
            genealogy_json=json.dumps(genealogy, ensure_ascii=False),
        )
        db.add(ms)
        created.append(ms)
    db.flush()
    return created


def list_machine_serials(db: Session, keyword: str = "", lot_no: str = "") -> list[dict]:
    """正向查序列号（输入 SN 查全套零件批次/图纸版本）+ 反向批次召回追溯（输入问题批次号 lot_no 查装在了哪几台出厂整机上）。"""
    q = select(MachineSerial).order_by(MachineSerial.id.desc())
    rows = db.scalars(q).all()
    out = []
    for ms in rows:
        gen = json.loads(ms.genealogy_json or "{}")
        if keyword:
            kw = keyword.strip().upper()
            if kw not in ms.sn_code.upper() and kw not in ms.customer.upper() and kw not in ms.order.order_no.upper():
                continue
        if lot_no:
            ln_kw = lot_no.strip().upper()
            if not any(ln_kw in str(x.get("lot_no", "")).upper() or ln_kw in str(x.get("code", "")).upper()
                       for x in gen.get("lots", [])):
                continue
        out.append({
            "id": ms.id,
            "sn_code": ms.sn_code,
            "order_id": ms.order_id,
            "order_no": ms.order.order_no,
            "product": f"{ms.product.code} {ms.product.name}",
            "customer": ms.customer,
            "status": ms.status,
            "manufactured_date": ms.manufactured_date,
            "warranty_until": ms.warranty_until,
            "lot_count": len(gen.get("lots", [])),
            "drawing_count": len(gen.get("drawings", [])),
            "genealogy": gen,
        })
    return out


def serial_genealogy_detail(db: Session, sn_id: int) -> dict:
    ms = get_or_404(db, MachineSerial, sn_id, "整机序列号档案")
    gen = json.loads(ms.genealogy_json or "{}")
    return {
        "barcode": f"BC:SN:{ms.id}:{ms.sn_code}",
        "doc_type": "MACHINE_SERIAL",
        "id": ms.id,
        "no": ms.sn_code,
        "sn_code": ms.sn_code,
        "title": f"一机一档出厂数字履历 · {ms.sn_code}",
        "order_no": ms.order.order_no,
        "customer": ms.customer,
        "material": f"{ms.product.code} {ms.product.name}",
        "status": ms.status,
        "manufactured_date": ms.manufactured_date,
        "warranty_until": ms.warranty_until,
        "hold_alert": False,
        "genealogy": gen,
    }


# ------------------------------------------------------------------ 12. V3.0 自定义字段引擎 (Custom Fields)

def list_custom_fields(db: Session, entity_type: str = "") -> list[dict]:
    q = select(CustomFieldDef).where(CustomFieldDef.is_active.is_(True))
    if entity_type:
        q = q.where(CustomFieldDef.entity_type == entity_type.upper())
    return [
        {
            "id": f.id, "entity_type": f.entity_type, "field_key": f.field_key,
            "field_label": f.field_label, "field_type": f.field_type,
            "options": [x.strip() for x in f.options.split(",") if x.strip()],
            "required": f.required,
        }
        for f in db.scalars(q.order_by(CustomFieldDef.id)).all()
    ]


def save_custom_field(db: Session, user: User, data: dict) -> dict:
    et = str(data.get("entity_type") or "").upper()
    if et not in ("MATERIAL", "SALES_ORDER", "WORK_ORDER"):
        raise BizError("自定义字段目标实体必须是 MATERIAL / SALES_ORDER / WORK_ORDER")
    fk = str(data.get("field_key") or "").strip()
    fl = str(data.get("field_label") or "").strip()
    if not fk or not fl:
        raise BizError("字段英文键名和中文名称必填")
    row = db.scalar(select(CustomFieldDef).where(CustomFieldDef.entity_type == et, CustomFieldDef.field_key == fk))
    if row is None:
        row = CustomFieldDef(entity_type=et, field_key=fk, field_label=fl)
        db.add(row)
    row.field_label = fl
    row.field_type = str(data.get("field_type") or "TEXT").upper()
    row.options = str(data.get("options") or "")
    row.required = bool(data.get("required"))
    row.is_active = True
    db.flush()
    audit(db, user.id, "CUSTOM_FIELD", "CustomFieldDef", row.id, {"entity_type": et, "field_key": fk})
    return list_custom_fields(db, et)[-1]


# ------------------------------------------------------------------ 13. 里程碑 B：多供应商 RFQ 询比价与定标

def add_rfq_quote(db: Session, user: User, req_line_id: int, supplier_id: int, quoted_price: Decimal,
                  lead_days: int = 7, remark: str = "") -> dict:
    ln = get_or_404(db, RequisitionLine, req_line_id, "请购行")
    sup = get_or_404(db, Supplier, supplier_id, "供应商")
    q = RfqQuote(req_line_id=ln.id, supplier_id=sup.id, quoted_price=D(quoted_price),
                 lead_days=int(lead_days), remark=remark[:200])
    db.add(q)
    db.flush()
    audit(db, user.id, "RFQ_QUOTE", "RfqQuote", q.id, {"supplier": sup.name, "price": quoted_price})
    return {"id": q.id, "supplier": sup.name, "quoted_price": float(q.quoted_price), "lead_days": q.lead_days, "status": q.status}


def list_rfq_quotes(db: Session, req_line_id: int) -> list[dict]:
    rows = db.scalars(select(RfqQuote).where(RfqQuote.req_line_id == req_line_id).order_by(RfqQuote.quoted_price, RfqQuote.lead_days)).all()
    best_price = min((D(r.quoted_price) for r in rows if D(r.quoted_price) > 0), default=ZERO)
    return [
        {
            "id": r.id, "req_line_id": r.req_line_id, "supplier_id": r.supplier_id, "supplier": r.supplier.name,
            "quoted_price": float(r.quoted_price), "lead_days": r.lead_days, "status": r.status,
            "remark": r.remark, "is_lowest": best_price > 0 and D(r.quoted_price) == best_price,
        }
        for r in rows
    ]


def award_rfq_quote(db: Session, user: User, quote_id: int) -> dict:
    """定标：选中最优报价，自动回写请购行的供应商与单价，并把同请购行其他报价标记为 REJECTED。"""
    q = get_or_404(db, RfqQuote, quote_id, "报价记录")
    ln = q.req_line
    if ln.req.status not in ("DRAFT", "CONFIRMED"):
        raise BizError("请购单已转采购，不能重新定标")
    for peer in db.scalars(select(RfqQuote).where(RfqQuote.req_line_id == ln.id)).all():
        peer.status = "AWARDED" if peer.id == q.id else "REJECTED"
    ln.supplier_id = q.supplier_id
    ln.price = D(q.quoted_price)
    audit(db, user.id, "RFQ_AWARD", "RfqQuote", q.id, {"req_line_id": ln.id, "supplier": q.supplier.name, "price": q.quoted_price})
    db.flush()
    return {"ok": True, "supplier": q.supplier.name, "price": float(q.quoted_price)}


# ------------------------------------------------------------------ 14. 里程碑 B：轻量 APS 工位有限产能甘特图

def aps_gantt_schedule(db: Session, daily_capacity_hours: float = 16.0) -> dict:
    """按自制工单工序与工位每日可用产能（默认 16h/天），生成车间 APS 负荷与排程甘特图数据。"""
    wos = db.scalars(select(WorkOrder).where(WorkOrder.status.in_(["PLANNED", "STARTED"]))
                     .order_by(WorkOrder.planned_finish, WorkOrder.id)).all()
    tasks = []
    ws_daily: dict[tuple[str, str], float] = {}
    today = date.today()
    for w in wos:
        if not w.operations:
            init_wo_operations(db, w.id)
        start_d = w.planned_start or today
        end_d = w.planned_finish or start_d
        span_days = max((end_d - start_d).days + 1, 1)
        total_std = sum((float(op.std_hours) for op in w.operations), 0.0) or 8.0
        for op in w.operations:
            ws_name = op.workstation or "通用工位"
            hrs = float(op.std_hours or 2)
            day_key = (ws_name, start_d.isoformat())
            ws_daily[day_key] = ws_daily.get(day_key, 0.0) + hrs
        tasks.append({
            "wo_id": w.id, "wo_no": w.wo_no, "material": f"{w.material.code} {w.material.name}",
            "order_no": w.order.order_no if w.order else "备库",
            "status": w.status, "start": start_d.isoformat(), "end": end_d.isoformat(),
            "days": span_days, "total_std_hours": round(total_std, 1),
            "op_count": len(w.operations), "done_ops": sum(1 for op in w.operations if op.status == "DONE"),
        })
    overloads = [
        {"workstation": ws, "date": d_str, "load_hours": round(hrs, 1), "capacity_hours": daily_capacity_hours}
        for (ws, d_str), hrs in ws_daily.items() if hrs > daily_capacity_hours
    ]
    return {"daily_capacity_hours": daily_capacity_hours, "tasks": tasks, "overloads": overloads}


# ------------------------------------------------------------------ 15. 里程碑 B：BOM 智能表头映射导入向导

def smart_bom_import(db: Session, user: User, content: bytes, mapping: dict | None = None, dry_run: bool = True) -> dict:
    """支持工程软件（SolidWorks/AutoCAD）导出的任意表头 Excel，自动推断或按 mapping 映射后导入 BOM。"""
    import io
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:
        raise BizError(f"无法读取 Excel：{e}") from e
    ws = wb.active
    it = ws.iter_rows(values_only=True)
    headers = [str(h).strip() if h is not None else "" for h in next(it, [])]
    if not headers:
        raise BizError("Excel 表头为空")

    def _guess(cands):
        for h in headers:
            if any(c in h for c in cands):
                return h
        return ""

    auto_map = {
        "parent": _guess(["父件", "机型", "装配体", "总成"]),
        "child": _guess(["子件", "物料编码", "零件编码", "代号"]),
        "qty": _guess(["用量", "数量", "单台"]),
        "version": _guess(["版本"]),
        "stage": _guess(["工位", "阶段", "分组"]),
    }
    col_map = {**auto_map, **(mapping or {})}
    raw_rows = [r for r in it if r and any(v not in (None, "") for v in r)]
    if dry_run and not (col_map.get("parent") and col_map.get("child") and col_map.get("qty")):
        return {"headers": headers, "suggested_map": col_map, "preview_count": len(raw_rows), "committed": False}

    # 转换为标准 BOM 模板结构并复用 importer
    from openpyxl import Workbook
    out_wb = Workbook()
    out_ws = out_wb.active
    out_ws.append(["父件编码", "版本", "子件编码", "单位用量", "损耗率", "生效"])
    idx = {h: i for i, h in enumerate(headers)}
    for r in raw_rows:
        p = str(r[idx[col_map["parent"]]] or "").strip() if col_map["parent"] in idx else ""
        c = str(r[idx[col_map["child"]]] or "").strip() if col_map["child"] in idx else ""
        q = r[idx[col_map["qty"]]] if col_map["qty"] in idx else 1
        v = str(r[idx[col_map["version"]]] or "V1").strip() if col_map.get("version") in idx else "V1"
        if p and c:
            out_ws.append([p, v or "V1", c, q or 1, 0, "是"])
    buf = io.BytesIO()
    out_wb.save(buf)
    from . import importer
    res = importer.run(db, user, "boms", buf.getvalue(), dry_run=dry_run)
    return {**res, "headers": headers, "used_map": col_map}



