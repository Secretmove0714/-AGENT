"""演示用商品主数据与初始库存。

内存版和 PostgreSQL 版共用这里的数据，避免两套 seed 随时间漂移。
库存行格式：(sku, warehouse, batch, qty, days_to_expiry)。
"""
from __future__ import annotations

BASE_CATALOG: tuple[tuple[str, str, str, float, str, tuple[str, ...]], ...] = (
    ("SKU-1001", "全脂牛奶 250ml×24", "箱", 68.0, "乳制品",
     ("全脂牛奶", "牛奶", "鲜奶")),
    ("SKU-1002", "低脂酸奶 100g×12", "箱", 54.0, "乳制品",
     ("低脂酸奶", "酸奶")),
    ("SKU-1003", "抽纸 3层×24", "箱", 42.0, "纸品",
     ("抽纸", "纸巾", "面巾纸")),
    ("SKU-1004", "洗衣液 2kg×6", "箱", 96.0, "日化",
     ("洗衣液", "洗衣")),
    ("SKU-1005", "苏打饼干 400g×12", "箱", 58.0, "休闲食品",
     ("苏打饼干", "饼干")),
    ("SKU-1006", "天然矿泉水 550ml×24", "箱", 36.0, "饮料",
     ("矿泉水", "饮用水", "瓶装水")),
    ("SKU-1007", "红烧牛肉面 12桶", "箱", 48.0, "方便食品",
     ("红烧牛肉面", "方便面", "泡面", "牛肉面")),
    ("SKU-1008", "烘焙咖啡豆 1kg", "箱", 128.0, "饮品原料",
     ("咖啡豆", "咖啡")),
    ("SKU-1009", "柠檬洗洁精 1.5kg×8", "箱", 72.0, "日化",
     ("洗洁精", "洗涤剂")),
    ("SKU-1010", "USB-C 数据线 1m×20", "箱", 160.0, "数码配件",
     ("数据线", "USB-C", "type-c")),
    ("SKU-1011", "A4 复印纸 500张×5包", "箱", 135.0, "办公用品",
     ("A4纸", "复印纸", "打印纸")),
    ("SKU-1012", "一次性手套 100只×10盒", "箱", 88.0, "劳保用品",
     ("一次性手套", "手套", "丁腈手套")),
    ("SKU-1013", "即食燕麦片 1kg×8", "箱", 76.0, "谷物食品",
     ("燕麦片", "麦片", "燕麦")),
    ("SKU-1014", "特级初榨橄榄油 1L×6", "箱", 228.0, "粮油调味",
     ("橄榄油", "食用油")),
    ("SKU-1015", "酿造生抽酱油 1.9L×6", "箱", 96.0, "粮油调味",
     ("生抽", "酱油")),
    ("SKU-1016", "白砂糖 1kg×10", "箱", 62.0, "粮油调味",
     ("白砂糖", "白糖", "砂糖")),
    ("SKU-1017", "无糖绿茶饮料 500ml×15", "箱", 45.0, "饮料",
     ("绿茶饮料", "绿茶")),
    ("SKU-1018", "青柠气泡水 480ml×24", "箱", 58.0, "饮料",
     ("气泡水", "苏打水")),
    ("SKU-1019", "番茄意面酱 400g×12", "箱", 84.0, "粮油调味",
     ("意面酱", "番茄酱")),
    ("SKU-1020", "黑巧克力 100g×24", "箱", 168.0, "休闲食品",
     ("黑巧克力", "巧克力")),
    ("SKU-1021", "每日坚果 30g×20", "箱", 118.0, "休闲食品",
     ("每日坚果", "坚果")),
    ("SKU-1022", "速溶燕麦咖啡 18g×24", "箱", 92.0, "饮品原料",
     ("速溶咖啡", "燕麦咖啡")),
    ("SKU-1023", "蜂蜜柚子茶 1kg×6", "箱", 138.0, "饮品原料",
     ("柚子茶", "蜂蜜茶")),
    ("SKU-1024", "纯净水 5L×4", "箱", 32.0, "饮料",
     ("纯净水", "大桶水")),
    ("SKU-1025", "菌菇自热米饭 12盒", "箱", 108.0, "方便食品",
     ("自热米饭", "自热饭")),
    ("SKU-1026", "原味火腿肠 50g×40", "箱", 96.0, "方便食品",
     ("火腿肠", "香肠")),
    ("SKU-1027", "衣物柔顺剂 2kg×6", "箱", 78.0, "日化",
     ("柔顺剂", "衣物护理")),
    ("SKU-1028", "厨房油污清洁剂 500ml×12", "箱", 88.0, "日化",
     ("油污清洁剂", "厨房清洁剂")),
    ("SKU-1029", "含氟牙膏 120g×24", "箱", 72.0, "个护用品",
     ("含氟牙膏", "牙膏")),
    ("SKU-1030", "清爽洗发水 750ml×12", "箱", 168.0, "个护用品",
     ("洗发水", "洗发露")),
    ("SKU-1031", "植物香皂 100g×36", "箱", 60.0, "个护用品",
     ("香皂", "肥皂")),
    ("SKU-1032", "加厚垃圾袋 50L×10卷", "箱", 56.0, "日化",
     ("垃圾袋", "清洁袋")),
    ("SKU-1033", "一次性纸杯 200ml×40", "箱", 48.0, "纸品",
     ("纸杯", "一次性杯子")),
    ("SKU-1034", "厨房吸油纸 2卷×12", "箱", 72.0, "纸品",
     ("厨房纸", "吸油纸")),
    ("SKU-1035", "黑色签字笔 0.5mm×100", "箱", 110.0, "办公用品",
     ("签字笔", "中性笔", "黑笔")),
    ("SKU-1036", "透明文件袋 A4×50", "箱", 85.0, "办公用品",
     ("文件袋", "透明袋")),
    ("SKU-1037", "标准订书机 12个", "箱", 96.0, "办公用品",
     ("订书机", "订书器")),
    ("SKU-1038", "白板笔 10支×20", "箱", 95.0, "办公用品",
     ("白板笔", "马克笔")),
    ("SKU-1039", "65W 氮化镓充电器 20个", "箱", 420.0, "数码配件",
     ("充电器", "氮化镓充电器")),
    ("SKU-1040", "静音无线鼠标 20个", "箱", 360.0, "数码配件",
     ("无线鼠标", "鼠标")),
    ("SKU-1041", "七合一 USB 扩展坞 10个", "箱", 380.0, "数码配件",
     ("扩展坞", "USB扩展坞")),
    ("SKU-1042", "4K HDMI 线 2m×20", "箱", 220.0, "数码配件",
     ("HDMI线", "高清线")),
    ("SKU-1043", "一次性防护口罩 50只×20", "箱", 180.0, "劳保用品",
     ("防护口罩", "口罩")),
    ("SKU-1044", "高亮反光背心 50件", "箱", 95.0, "劳保用品",
     ("反光背心", "安全背心")),
    ("SKU-1045", "耐磨工作手套 120双", "箱", 168.0, "劳保用品",
     ("工作手套", "耐磨手套")),
    ("SKU-1046", "缓冲气泡膜 50m×12", "箱", 86.0, "包装耗材",
     ("气泡膜", "缓冲膜")),
    ("SKU-1047", "封箱胶带 48mm×36", "箱", 72.0, "包装耗材",
     ("封箱胶带", "透明胶带")),
    ("SKU-1048", "可降解购物袋 30个×20", "箱", 64.0, "包装耗材",
     ("购物袋", "环保袋")),
)


_BASE_SEED_LINES: tuple[tuple[str, str, str, int, int], ...] = (
    ("SKU-1001", "WH-A", "M2409", 320, 9),
    ("SKU-1001", "WH-A", "M2410", 500, 45),
    ("SKU-1001", "WH-B", "M2410", 120, 40),
    ("SKU-1002", "WH-A", "Y2411", 90, 5),
    ("SKU-1002", "WH-B", "Y2412", 60, 60),
    ("SKU-1003", "WH-A", "P2408", 800, 720),
    ("SKU-1003", "WH-B", "P2409", 150, 700),
    ("SKU-1004", "WH-A", "L2407", 150, 540),
    ("SKU-1005", "WH-A", "B2601", 240, 180),
    ("SKU-1005", "WH-B", "B2602", 160, 240),
    ("SKU-1006", "WH-A", "W2601", 900, 365),
    ("SKU-1006", "WH-B", "W2602", 720, 420),
    ("SKU-1006", "WH-C", "W2603", 1200, 500),
    ("SKU-1007", "WH-A", "N2601", 360, 75),
    ("SKU-1007", "WH-B", "N2602", 300, 120),
    ("SKU-1008", "WH-A", "C2601", 80, 210),
    ("SKU-1008", "WH-B", "C2602", 45, 260),
    ("SKU-1009", "WH-A", "D2601", 220, 540),
    ("SKU-1009", "WH-C", "D2602", 180, 620),
    ("SKU-1010", "WH-A", "U2601", 320, 720),
    ("SKU-1010", "WH-B", "U2602", 260, 720),
    ("SKU-1010", "WH-C", "U2603", 200, 720),
    ("SKU-1011", "WH-A", "A2601", 480, 900),
    ("SKU-1011", "WH-B", "A2602", 360, 850),
    ("SKU-1011", "WH-C", "A2603", 300, 820),
    ("SKU-1012", "WH-A", "G2601", 180, 600),
    ("SKU-1012", "WH-B", "G2602", 150, 540),
)


def _expanded_seed_lines() -> tuple[tuple[str, str, str, int, int], ...]:
    """为新增 SKU 生成双仓批次，36 个 SKU 合计 26,535 箱。"""
    warehouse_pairs = (
        ("WH-A", "WH-B"),
        ("WH-A", "WH-C"),
        ("WH-B", "WH-C"),
    )
    out: list[tuple[str, str, str, int, int]] = []
    for index, catalog_row in enumerate(BASE_CATALOG[12:]):
        sku = catalog_row[0]
        target_qty = 740 if index == 35 else 737
        wh_a, wh_b = warehouse_pairs[index % len(warehouse_pairs)]
        batch_prefix = f"E{sku[-4:]}"
        exp_days = 180 + (index * 17) % 540
        out.extend((
            (sku, wh_a, f"{batch_prefix}A", 400, exp_days),
            (sku, wh_b, f"{batch_prefix}B", target_qty - 400, exp_days + 30),
        ))
    return tuple(out)


BASE_SEED_LINES: tuple[tuple[str, str, str, int, int], ...] = (
    _BASE_SEED_LINES + _expanded_seed_lines()
)


SCALE_FACTOR = 40


def _scaled_catalog() -> tuple[tuple[str, str, str, float, str, tuple[str, ...]], ...]:
    """将基础商品扩展为 40 个系列，同时保留原 48 个 SKU 编码。"""
    out: list[tuple[str, str, str, float, str, tuple[str, ...]]] = []
    for product_index, row in enumerate(BASE_CATALOG):
        sku, name, unit, price, category, terms = row
        out.append(row)
        for series in range(2, SCALE_FACTOR + 1):
            variant_no = product_index * (SCALE_FACTOR - 1) + series - 2
            variant_sku = f"SKU-{20000 + variant_no:05d}"
            out.append((
                variant_sku,
                f"{name}（系列{series:02d}）",
                unit,
                price,
                category,
                tuple(f"{term}系列{series:02d}" for term in terms)
                + (f"{name}系列{series:02d}",),
            ))
    return tuple(out)


def _scaled_lines() -> tuple[tuple[str, str, str, int, int], ...]:
    """每个商品系列复制基础商品的批次结构，总量严格放大 40 倍。"""
    by_base: dict[str, list[tuple[str, str, str, int, int]]] = {}
    for line in BASE_SEED_LINES:
        by_base.setdefault(line[0], []).append(line)

    out: list[tuple[str, str, str, int, int]] = []
    for product_index, base in enumerate(BASE_CATALOG):
        base_sku = base[0]
        for series in range(1, SCALE_FACTOR + 1):
            if series == 1:
                variant_sku = base_sku
            else:
                variant_no = product_index * (SCALE_FACTOR - 1) + series - 2
                variant_sku = f"SKU-{20000 + variant_no:05d}"
            for _, warehouse, batch, qty, exp_days in by_base.get(base_sku, []):
                variant_batch = batch if series == 1 else f"{batch}-S{series:02d}"
                out.append((variant_sku, warehouse, variant_batch, qty, exp_days))
    return tuple(out)


SEED_CATALOG = _scaled_catalog()
SEED_LINES = _scaled_lines()
