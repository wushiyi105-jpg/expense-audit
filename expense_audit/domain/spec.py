"""Deterministic vocabulary for expense audit (stage B)."""
from __future__ import annotations

STATUSES = ("blocked", "needs_info", "pass")
STATUS_LABELS = {"pass": "通过", "needs_info": "待补件", "blocked": "不可报销"}

TYPES = ("invoice_special", "invoice_normal", "receipt", "none")
TYPE_LABELS = {
    "invoice_special": "增值税专用发票",
    "invoice_normal": "增值税普通发票",
    "receipt": "收据",
    "none": "无票",
}
CATEGORIES = ("travel", "meal", "office", "other")
CATEGORY_LABELS = {"travel": "差旅", "meal": "餐费", "office": "办公", "other": "其他"}

FINDING_CODES = {
    "not_reimbursable": {
        "label": "无合规发票",
        "severity": "block",
        "docs": ("合规发票",),
    },
    "expired": {"label": "超过报销时限", "severity": "block", "docs": ("逾期情况说明",)},
    "duplicate_invoice": {
        "label": "发票重复",
        "severity": "block",
        "docs": ("重复报销说明",),
    },
    "wrong_title": {"label": "抬头不符", "severity": "warn", "docs": ("正确抬头发票",)},
    "over_standard": {"label": "超出费用标准", "severity": "warn", "docs": ("标准超限说明",)},
    "over_single_limit": {
        "label": "超过单张限额",
        "severity": "warn",
        "docs": ("大额支出审批单",),
    },
    "sum_mismatch": {"label": "明细金额不符", "severity": "warn", "docs": ("明细清单",)},
    "budget_exceeded": {
        "label": "预算不足",
        "severity": "warn",
        "docs": ("预算调整审批单",),
    },
}
CODE_ORDER = tuple(FINDING_CODES)

SUBMIT_DAYS = 90
RESUBMIT_DAYS = 10
HOTEL_LIMIT = "500.00"
MEAL_LIMIT = "100.00"
SINGLE_LIMIT = "5000.00"

REASON_MIN, REASON_MAX = 40, 140
NOTE_MIN, NOTE_MAX = 20, 100
SUMMARY_MIN, SUMMARY_MAX = 120, 400
RISK_MIN, RISK_MAX = 2, 4
RISK_TEXT_MIN, RISK_TEXT_MAX = 12, 90

ACTION_WORDS = ("补交", "提供", "上传", "加盖", "补开", "说明", "签字", "确认", "提交")
BANNED_TERMS = ("保证能报", "一定报销", "百分百通过", "包过", "绝对合规", "马上到账")
FABRICATION_TERMS = ("内部操作", "打点", "走关系", "无需发票")

SOURCE_FACT_KEYS = (
    "receipt_count",
    "needs_info_count",
    "blocked_count",
    "eligible_total",
    "gap_total",
    "claim_total",
)
FINDING_KEYS = ("receipt_id", "verdict", "attribution", "supplement_note")
RISK_KEYS = ("level", "text")
OUTPUT_KEYS = ("source_facts", "findings", "risks", "summary")

RULES = (
    {
        "rule_id": "E-INV-01",
        "name": "发票合规",
        "text": "报销须附合规发票；收据、白条与无票支出不得报销，需补开或改由其他合规凭证列支。",
    },
    {
        "rule_id": "E-INV-02",
        "name": "抬头与税号",
        "text": "发票抬头与纳税人识别号须与本公司一致，抬头不符须由开票方重开。",
    },
    {
        "rule_id": "E-INV-03",
        "name": "重复报销",
        "text": "同一发票号码只能报销一次，重复出现的发票整单不予报销。",
    },
    {
        "rule_id": "E-TIME-01",
        "name": "报销时限",
        "text": "费用发生后 90 日内提交报销，逾期须附逾期情况说明与部门负责人审批。",
    },
    {
        "rule_id": "E-STD-01",
        "name": "费用标准",
        "text": "差旅住宿每晚不超过 500 元，餐费每日不超过 100 元，超标部分需专项说明。",
    },
    {
        "rule_id": "E-STD-02",
        "name": "单张限额",
        "text": "单张发票金额超过 5000 元须附大额支出审批单。",
    },
    {
        "rule_id": "E-SUM-01",
        "name": "金额一致",
        "text": "发票金额须与费用明细合计一致，不一致须提供明细清单核对。",
    },
    {
        "rule_id": "E-BUD-01",
        "name": "预算控制",
        "text": "可报销与待补件金额合计超过预算余额时，须先办理预算调整审批。",
    },
    {
        "rule_id": "E-SRC-01",
        "name": "可回溯",
        "text": "全部结论、金额、时限与补件要求必须可回溯到本规则集与输入来源版本。",
    },
)
RULE_INDEX = {item["rule_id"]: item for item in RULES}
CODE_RULE = {
    "not_reimbursable": "E-INV-01",
    "wrong_title": "E-INV-02",
    "duplicate_invoice": "E-INV-03",
    "expired": "E-TIME-01",
    "over_standard": "E-STD-01",
    "over_single_limit": "E-STD-02",
    "sum_mismatch": "E-SUM-01",
    "budget_exceeded": "E-BUD-01",
}

RULE_VERSION = "EXP-RULE-2026.1"
REPORT_PREFIX = "EXP-"
SCHEMA_VERSION = "0.2"
MAX_SOURCES = 6

CHECK_LABELS = (
    ("G1-1", "单据计数与程序判定一致"),
    ("G1-2", "待补件与不可报计数一致"),
    ("G1-3", "可报金额一致"),
    ("G1-4", "补件缺口计数一致"),
    ("G1-5", "申报总额一致"),
    ("G2-1", "归因覆盖全部单据且无重复"),
    ("G2-2", "归因顺序与程序排序一致"),
    ("G2-3", "结论取值合法"),
    ("G2-4", "结论与程序判定一致"),
    ("G3-1", "归因长度合规"),
    ("G3-2", "归因列出全部异常标签"),
    ("G3-3", "归因不含承诺性用语"),
    ("G3-4", "归因数字在事实白名单内"),
    ("G4-1", "补件说明长度合规"),
    ("G4-2", "补件说明含全部必需材料"),
    ("G4-3", "补件说明含动作词"),
    ("G4-4", "待补件单据均有补件说明"),
    ("G5-1", "摘要长度合规"),
    ("G5-2", "摘要含五项锚点"),
    ("G5-3", "摘要无禁用词且数字合规"),
    ("G6-1", "报告八节齐全有序"),
    ("G6-2", "单据表与补件表行数匹配"),
    ("G7-1", "风险条数与等级合规"),
    ("G7-2", "存在不可报单据时必须提示"),
)

REPORT_SECTIONS = (
    "一、审核结论",
    "二、单据与预算基线",
    "三、核验结果",
    "四、逐单归因",
    "五、补充材料项",
    "六、金额汇总",
    "七、风险提示",
    "八、规则与门禁",
)


def sort_receipts(items: list[dict]) -> list[dict]:
    order = {status: index for index, status in enumerate(STATUSES)}
    return sorted(items, key=lambda item: (order.get(item["verdict"], 9), item["receipt_id"]))
