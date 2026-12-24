from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

class SpecialistOutputSchema(BaseModel):
    agent_name: str = Field(..., description='Name of the specialist agent')
    severity: str = Field(..., description='Severity level: LOW, MEDIUM, HIGH, CRITICAL')
    health_score: int = Field(..., ge=0, le=100, description='Health score from 0 to 100')
    findings: List[str] = Field(default_factory=list, description='Key findings or issues identified')
    recommended_actions: List[str] = Field(default_factory=list, description='Recommended actions')
    dependencies: List[str] = Field(default_factory=list, description='Dependencies or blocking flags')
    blocking: bool = Field(False, description='Whether this agent blocks specific actions')

class OrchestratorOutputSchema(BaseModel):
    execution_plan: List[str] = Field(default_factory=list, description='Ordered list of specialist agents to execute')
    priority_focus: List[str] = Field(default_factory=list, description='Areas of priority focus')
    estimated_duration_ms: int = Field(1500, description='Estimated execution time in ms')

class ActionPlanItem(BaseModel):
    title: str = Field(..., description='Action title')
    description: str = Field(..., description='Detailed description')
    sku: Optional[str] = Field(None, description='Related SKU if applicable')
    impact: str = Field(..., description='Estimated impact')
    action_type: str = Field(..., description='Type of action for approval queue')
    payload: Dict[str, Any] = Field(default_factory=dict, description='Payload to submit to approval queue')

class ActionSynthesizerOutputSchema(BaseModel):
    overall_health_score: int = Field(..., ge=0, le=100, description='Overall health score')
    overall_status: str = Field(..., description='Status: EXCELLENT, STABLE, NEEDS_ATTENTION, CRITICAL')
    executive_summary: str = Field(..., description='Executive summary of findings')
    conflicts_resolved: List[str] = Field(default_factory=list, description='Conflicts resolved by the deterministic guardrail')
    prioritized_action_plan: Dict[str, List[ActionPlanItem]] = Field(
        default_factory=lambda: {'P0_immediate': [], 'P1_short_term': [], 'P2_optimization': []},
        description='Prioritized action plans into P0, P1, P2'
    )
    missing_data_requests: List[str] = Field(default_factory=list, description='Missing data needed for deeper analysis')

class DiagnosticRunRequest(BaseModel):
    platform_aktif: str = Field('Keduanya', description='Shopee / TikTok Shop / Keduanya')
    target_roas: float = Field(3.0, description='Target ROAS threshold')
    batas_hero_sku: int = Field(10, description='Threshold count for hero SKUs')
    notes: Optional[str] = Field(None, description='Optional store notes or metrics')

class DiagnosticRunResponse(BaseModel):
    run_id: str
    workspace_id: str
    overall_health_score: int
    overall_status: str
    executive_summary: str
    conflicts_resolved: List[str]
    specialist_outputs: Dict[str, Any]
    synthesized_output: Dict[str, Any]
    created_at: str
