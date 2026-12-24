from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List, Optional
import uuid

from app.database import get_db
from app.auth_router import get_current_user
from app.diagnostics.schemas import (
    DiagnosticRunRequest,
    DiagnosticRunResponse,
    ActionPlanItem
)
from app.diagnostics.models import DiagnosticRun
from app.diagnostics.runner import run_diagnostic_workflow
from app.models import ApprovalAction

router = APIRouter(prefix='/api/v1/diagnostics', tags=['Diagnostics AI Agents'])

@router.post('/run', response_model=DiagnosticRunResponse)
async def run_diagnostics(
    req: DiagnosticRunRequest,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    workspace_id = getattr(current_user, 'workspace_id', 'default_workspace')
    
    result = await run_diagnostic_workflow(
        workspace_id=workspace_id,
        platform_aktif=req.platform_aktif,
        target_roas=req.target_roas,
        batas_hero_sku=req.batas_hero_sku,
        notes=req.notes
    )

    db_run = DiagnosticRun(
        workspace_id=workspace_id,
        created_by=getattr(current_user, 'email', 'system'),
        input_payload=req.model_dump(),
        orchestrator_output=result['orchestrator_output'],
        specialist_outputs=result['specialist_outputs'],
        synthesized_output=result['synthesized_output'],
        overall_health_score=result['overall_health_score'],
        overall_status=result['overall_status']
    )
    db.add(db_run)
    db.commit()
    db.refresh(db_run)

    return DiagnosticRunResponse(
        run_id=db_run.run_id,
        workspace_id=db_run.workspace_id,
        overall_health_score=db_run.overall_health_score,
        overall_status=db_run.overall_status,
        executive_summary=db_run.synthesized_output['executive_summary'],
        conflicts_resolved=db_run.synthesized_output['conflicts_resolved'],
        specialist_outputs=db_run.specialist_outputs,
        synthesized_output=db_run.synthesized_output,
        created_at=db_run.created_at.isoformat()
    )

@router.get('', response_model=List[DiagnosticRunResponse])
async def list_diagnostics(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    workspace_id = getattr(current_user, 'workspace_id', 'default_workspace')
    runs = db.query(DiagnosticRun).filter(DiagnosticRun.workspace_id == workspace_id).order_by(DiagnosticRun.created_at.desc()).all()
    
    results = []
    for r in runs:
        results.append(DiagnosticRunResponse(
            run_id=r.run_id,
            workspace_id=r.workspace_id,
            overall_health_score=r.overall_health_score,
            overall_status=r.overall_status,
            executive_summary=r.synthesized_output.get('executive_summary', ''),
            conflicts_resolved=r.synthesized_output.get('conflicts_resolved', []),
            specialist_outputs=r.specialist_outputs or {},
            synthesized_output=r.synthesized_output or {},
            created_at=r.created_at.isoformat() if r.created_at else ''
        ))
    return results

@router.get('/{run_id}', response_model=DiagnosticRunResponse)
async def get_diagnostic_run(
    run_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    workspace_id = getattr(current_user, 'workspace_id', 'default_workspace')
    r = db.query(DiagnosticRun).filter(DiagnosticRun.run_id == run_id).first()
    if not r:
        raise HTTPException(status_code=404, detail='Diagnostic run not found')
    
    if r.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail='Access forbidden: cross-workspace access denied')

    return DiagnosticRunResponse(
        run_id=r.run_id,
        workspace_id=r.workspace_id,
        overall_health_score=r.overall_health_score,
        overall_status=r.overall_status,
        executive_summary=r.synthesized_output.get('executive_summary', ''),
        conflicts_resolved=r.synthesized_output.get('conflicts_resolved', []),
        specialist_outputs=r.specialist_outputs or {},
        synthesized_output=r.synthesized_output or {},
        created_at=r.created_at.isoformat() if r.created_at else ''
    )

@router.post('/{run_id}/queue-approval')
async def queue_approval_from_diagnostic(
    run_id: str,
    action_item: ActionPlanItem,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    workspace_id = getattr(current_user, 'workspace_id', 'default_workspace')
    r = db.query(DiagnosticRun).filter(DiagnosticRun.run_id == run_id).first()
    if not r:
        raise HTTPException(status_code=404, detail='Diagnostic run not found')
    if r.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail='Access forbidden: cross-workspace access denied')

    approval = ApprovalAction(
        workspace_id=workspace_id,
        store_id=workspace_id,
        action_type=action_item.action_type,
        status='pending_approval',
        payload_before={},
        payload_after={**action_item.payload, 'title': action_item.title, 'description': action_item.description},
        idempotency_key=str(uuid.uuid4())
    )
    db.add(approval)
    db.commit()
    db.refresh(approval)

    return {
        'status': 'success',
        'message': 'Action successfully sent to human approval queue',
        'approval_id': approval.id,
        'action_type': approval.action_type
    }
