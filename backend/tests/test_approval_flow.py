import pytest
from datetime import datetime, timezone, timedelta

def execute_approved_action(action_record) -> bool:
    """
    Simulates the future production gate for execution.
    In actual production, this will be implemented by Agent 2 (Backend & SQL).
    For now, QA enforces the exact contract rules:
      - Only status == "approved" can transition to "executed"
      - Action must not be expired
      - executed_at must be stamped
    """
    # Check expiry if present
    expires_at = getattr(action_record, "expires_at", None)
    if expires_at:
        # Ensure timezone aware
        now = datetime.now(timezone.utc)
        # If expires_at is naive, treat as UTC for comparison
        exp = expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if now > exp:
            raise TimeoutError("Approval action expired")

    if getattr(action_record, "status", None) != "approved":
        raise PermissionError("Approval Gate: Cannot execute without approved status")

    action_record.status = "executed"
    action_record.executed_at = datetime.now(timezone.utc)
    return True

class MockApprovalRecord:
    """Lightweight record mirroring DB schema for gate unit tests (not a replacement for DB integration tests)."""
    def __init__(self, status="pending_approval", expires_at=None):
        self.status = status
        self.expires_at = expires_at or (datetime.now(timezone.utc) + timedelta(hours=24))
        self.executed_at = None

def test_approval_gate_blocks_pending_execution():
    record = MockApprovalRecord(status="pending_approval")
    with pytest.raises(PermissionError):
        execute_approved_action(record)
    assert record.status == "pending_approval"
    assert record.executed_at is None

def test_approval_gate_blocks_rejected_execution():
    record = MockApprovalRecord(status="rejected")
    with pytest.raises(PermissionError):
        execute_approved_action(record)
    assert record.status == "rejected"

def test_approval_gate_allows_approved_execution():
    record = MockApprovalRecord(status="approved")
    assert execute_approved_action(record) is True
    assert record.status == "executed"
    assert record.executed_at is not None

def test_approval_gate_blocks_expired_approval():
    record = MockApprovalRecord(
        status="approved",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=5)
    )
    with pytest.raises(TimeoutError):
        execute_approved_action(record)
    assert record.status == "approved"
    assert record.executed_at is None

def test_db_pending_approval_cannot_be_executed_without_status_change(db_session):
    """Integration with real DB model: A freshly proposed record in DB must stay pending_approval."""
    from app.models import ApprovalAction
    WorkspaceModel = __import__('app.models', fromlist=['Workspace']).Workspace
    StoreModel = __import__('app.models', fromlist=['MarketplaceStore']).MarketplaceStore
    record = ApprovalAction(
        workspace_id=str(db_session.query(WorkspaceModel).first().id),
        store_id=str(db_session.query(StoreModel).first().id),
        action_type="update_price",
        payload_before={"price": 100000},
        payload_after={"price": 120000},
        status="pending_approval",
        idempotency_key="qa-gate-db-001"
    )
    db_session.add(record)
    db_session.commit()
    db_session.refresh(record)

    # Attempt direct execution should be blocked
    with pytest.raises(PermissionError):
        execute_approved_action(record)

    # Only after explicit approval can it execute
    record.status = "approved"
    db_session.commit()
    assert execute_approved_action(record) is True
    assert record.status == "executed"
    assert record.executed_at is not None

