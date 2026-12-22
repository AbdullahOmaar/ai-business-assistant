"""SQLAlchemy models package (3A-921 B2).

Formerly a single app/models.py; the classes now live in per-domain
modules and are all re-exported here, so `from app.models import X`
works exactly as before and Alembic sees the same metadata.
"""
from app.models.assistant import (
    AssistantConfirmationOptOut,
    AssistantConversation,
    AssistantMessage,
    AssistantProposal,
    WhatsAppLink,
    WhatsAppLinkCode,
    WhatsAppMessage,
)
from app.models.base import Base, MembershipRole, membership_role_type
from app.models.byok import ByokKey, ModelTierModel
from app.models.catalog import (
    Product,
    StockCountLine,
    StockCountSession,
    StockMovement,
    StockMovementIdempotency,
    StockTransfer,
    Supplier,
)
from app.models.durable import (
    DurableRun,
    ModelLifecyclePolicy,
    ModelRoutingPolicy,
)
from app.models.finance import (
    CashboxClosing,
    CashboxEntry,
    Expense,
    PricingRule,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseReceiptIdempotency,
    RecurringInvoiceSchedule,
)
from app.models.identity import (
    Business,
    BusinessInvitation,
    BusinessMembership,
    Department,
    PlatformAdminAuditEvent,
    PlatformRoleGrant,
    Team,
)
from app.models.ledger import JournalEntry, JournalLine, LedgerAccount, LedgerPeriodLock
from app.models.odoo import OdooLink, OdooWriteProposal
from app.models.platform_plans import (
    PlatformPlan,
    PlatformPlanAssignment,
    PlatformPlanAuditEvent,
    PlatformPlanFeature,
    PlatformPlanLimit,
    PlatformTenantFeatureOverride,
    PlatformTenantLimitOverride,
)
from app.models.people import (
    AttendanceLink,
    AttendanceRecord,
    BusinessShift,
    Employee,
    LeaveRequest,
    PayrollPayment,
    PayrollRecord,
)
from app.models.sales import (
    CreditNote,
    Customer,
    CustomerOrder,
    CustomerOrderLine,
    Invoice,
    InvoiceLine,
    Payment,
    PaymentAllocation,
    SalesReturn,
    SalesReturnLine,
)
from app.models.tenant_identity import TenantIdentityProfile
from app.models.tenant_copy import TenantCopyOperation
from app.models.durable_queue import DurableQueueJob, DurableQueueStep
from app.whatsapp_billing import WhatsAppCreditAccount, WhatsAppCreditEvent, WhatsAppMessageReservation, WhatsAppUsageCounter
from app.models.system import (
    AuditEvent,
    BusinessSetting,
    DemoRateLimitCounter,
    ImportIdempotency,
    ImportJob,
    Notification,
)

__all__ = [
    "AssistantConfirmationOptOut",
    "AssistantConversation",
    "AssistantMessage",
    "AssistantProposal",
    "AttendanceLink",
    "AttendanceRecord",
    "AuditEvent",
    "Base",
    "Business",
    "BusinessInvitation",
    "BusinessMembership",
    "BusinessSetting",
    "BusinessShift",
    "ByokKey",
    "CashboxClosing",
    "CashboxEntry",
    "CreditNote",
    "Customer",
    "CustomerOrder",
    "CustomerOrderLine",
    "DemoRateLimitCounter",
    "Department",
    "ImportIdempotency",
    "DurableRun",
    "Employee",
    "Expense",
    "ImportJob",
    "Invoice",
    "InvoiceLine",
    "JournalEntry",
    "JournalLine",
    "LeaveRequest",
    "LedgerAccount",
    "LedgerPeriodLock",
    "MembershipRole",
    "ModelLifecyclePolicy",
    "ModelRoutingPolicy",
    "ModelTierModel",
    "Notification",
    "OdooLink",
    "OdooWriteProposal",
    "Payment",
    "PaymentAllocation",
    "PayrollPayment",
    "PayrollRecord",
    "PlatformAdminAuditEvent",
    "PlatformPlan",
    "PlatformPlanAssignment",
    "PlatformPlanAuditEvent",
    "PlatformPlanFeature",
    "PlatformPlanLimit",
    "PlatformTenantFeatureOverride",
    "PlatformTenantLimitOverride",
    "PlatformRoleGrant",
    "PricingRule",
    "Product",
    "PurchaseOrder",
    "PurchaseOrderLine",
    "PurchaseReceiptIdempotency",
    "RecurringInvoiceSchedule",
    "SalesReturn",
    "SalesReturnLine",
    "StockCountLine",
    "StockCountSession",
    "StockMovement",
    "StockMovementIdempotency",
    "StockTransfer",
    "Supplier",
    "Team",
    "TenantIdentityProfile",
    "TenantCopyOperation",
    "DurableQueueJob",
    "DurableQueueStep",
    "WhatsAppCreditAccount",
    "WhatsAppCreditEvent",
    "WhatsAppMessageReservation",
    "WhatsAppUsageCounter",
    "WhatsAppLink",
    "WhatsAppLinkCode",
    "WhatsAppMessage",
    "membership_role_type",
]