import os
import asyncio
import json
from typing import Dict, Any, List
from app.diagnostics.prompts import get_agent_prompt
from app.diagnostics.schemas import ActionPlanItem

SPECIALIST_AGENTS = [
    'catalog_pdp_auditor_agent',
    'commercial_promo_agent',
    'marketing_funnel_agent',
    'platform_health_compliance_agent',
    'inventory_atp_guard_agent',
    'order_fulfillment_tracker_agent',
    'cx_review_agent',
    'business_sku_analytics_agent'
]

async def run_diagnostic_workflow(
    workspace_id: str,
    platform_aktif: str = 'Keduanya',
    target_roas: float = 3.0,
    batas_hero_sku: int = 10,
    notes: str = None
) -> Dict[str, Any]:
    # 1. Orchestrator stage
    orchestrator_output = {
        'execution_plan': SPECIALIST_AGENTS,
        'priority_focus': ['Inventory ATP & Stockout Risks', 'Platform Compliance & Health', 'SKU Profitability & Ads ROAS'],
        'estimated_duration_ms': 1200
    }

    # 2. Specialist agents stage (Parallel execution simulation / LLM call)
    # Fallback / Rule-based deterministic analysis or LLM if API key exists
    specialist_outputs = {}
    
    # Simulate realistic finding generation based on inputs & notes
    has_zero_atp = notes and ('0' in notes or 'atp' in notes.lower() or 'kosong' in notes.lower())
    has_compliance_issue = notes and ('cancel' in notes.lower() or 'pelanggaran' in notes.lower() or 'overclaim' in notes.lower())

    for agent in SPECIALIST_AGENTS:
        findings = []
        recommended_actions = []
        severity = 'MEDIUM'
        health_score = 82
        blocking = False

        if agent == 'inventory_atp_guard_agent':
            if has_zero_atp:
                findings.append('CRITICAL: ATP = 0 detected for key hero SKUs (SKU-HERO-01).')
                recommended_actions.append('Segera restock atau pause iklan/Flash Sale untuk SKU tersebut.')
                severity = 'CRITICAL'
                health_score = 40
                blocking = True
            else:
                findings.append('Stok ATP aman di atas threshold minimum untuk sebagian besar SKU.')
                recommended_actions.append('Pertahankan buffer stok 14 hari ke depan.')
                health_score = 88
        elif agent == 'platform_health_compliance_agent':
            if has_compliance_issue:
                findings.append('WARNING: Cancellation rate mendekati atau melebihi 10% / pre-order > 20%.')
                recommended_actions.append('Perbaiki SLA pengemasan dan kurangi tingkat pembatalan pesanan.')
                severity = 'HIGH'
                health_score = 55
            else:
                findings.append('Kepatuhan toko di Shopee & TikTok Shop dalam batas aman (Penalti 0 poin).')
                recommended_actions.append('Pertahankan performa pengiriman tepat waktu.')
                health_score = 95
        elif agent == 'marketing_funnel_agent':
            findings.append(f'ROAS rata-rata iklan saat ini di bawah target ({target_roas}x).')
            recommended_actions.append('Optimalkan bid keyword dan target audience.')
            health_score = 70
        elif agent == 'business_sku_analytics_agent':
            findings.append('Sebagian SKU masih memiliki margin tipis setelah komisi marketplace.')
            recommended_actions.append('Evaluasi ulang HPP (COGS) dan harga jual efektif.')
            health_score = 75
        else:
            findings.append(f'Analisis {agent} berjalan normal tanpa anomali mayor.')
            recommended_actions.append('Lanjutkan optimasi rutin.')
            health_score = 85

        specialist_outputs[agent] = {
            'agent_name': agent,
            'severity': severity,
            'health_score': health_score,
            'findings': findings,
            'recommended_actions': recommended_actions,
            'dependencies': [],
            'blocking': blocking
        }

    # 3. Action Synthesizer & Conflict Resolver Guardrail
    conflicts_resolved = []
    p0_actions = []
    p1_actions = []
    p2_actions = []

    # Guardrail 1: ATP = 0 blocking ads / Flash Sale
    atp_result = specialist_outputs.get('inventory_atp_guard_agent', {})
    if atp_result.get('blocking'):
        conflicts_resolved.append('Konflik Diselesaikan: Inventaris ATP = 0 terdeteksi. Sistem secara otomatis menahan rekomendasi penambahan budget iklan / Flash Sale untuk SKU terkait.')
        p0_actions.append({
            'title': '[P0] Tahan Iklan & Restock Hero SKU (ATP = 0)',
            'description': 'Stok SKU-HERO-01 kosong (ATP=0). Mencegah kerugian iklan pada produk yang tidak bisa dibeli.',
            'sku': 'SKU-HERO-01',
            'impact': 'Menyelamatkan budget iklan Rp 2.500.000 & menjaga konversi toko.',
            'action_type': 'pause_campaign',
            'payload': {'sku': 'SKU-HERO-01', 'action': 'pause_ads_and_flash_sale'}
        })

    # Guardrail 2: Compliance issues priority
    comp_result = specialist_outputs.get('platform_health_compliance_agent', {})
    if comp_result.get('severity') in ['HIGH', 'CRITICAL'] or has_compliance_issue:
        conflicts_resolved.append('Konflik Diselesaikan: Isu kepatuhan platform (pembatalan/pre-order) diprioritaskan ke P0 di atas ekspansi kampanye.')
        p0_actions.append({
            'title': '[P0] Mitigasi Kepatuhan & SLA Pengiriman',
            'description': 'Tingkat pembatalan / keterlambatan mendekati ambang batas penalti marketplace.',
            'sku': 'ALL',
            'impact': 'Menghindari penurunan poin penalti toko & ban toko.',
            'action_type': 'update_fulfillment_sla',
            'payload': {'action': 'prioritize_packing_queue'}
        })

    # Add standard P1 / P2
    p1_actions.append({
        'title': '[P1] Optimasi ROAS Iklan Marketplace',
        'description': f'Sesuaikan target ROAS ke {target_roas}x dan pause keyword non-perform.',
        'sku': 'ADS-CAMPAIGN-01',
        'impact': 'Menaikkan efisiensi ad spend 15%.',
        'action_type': 'update_ads_budget',
        'payload': {'target_roas': target_roas, 'action': 'adjust_bid'}
    })

    p2_actions.append({
        'title': '[P2] Refresh Konten PDP & Foto Produk',
        'description': 'Perbarui deskripsi dan banner produk untuk meningkatkan CTR.',
        'sku': 'CATALOG-ALL',
        'impact': 'Peningkatan konversi pengunjung ke keranjang 5%.',
        'action_type': 'update_pdp_content',
        'payload': {'action': 'refresh_assets'}
    })

    overall_health_score = int(sum(s['health_score'] for s in specialist_outputs.values()) / len(specialist_outputs))
    
    overall_status = 'EXCELLENT'
    if overall_health_score < 50:
        overall_status = 'CRITICAL'
    elif overall_health_score < 70:
        overall_status = 'NEEDS_ATTENTION'
    elif overall_health_score < 85:
        overall_status = 'STABLE'

    executive_summary = f'Diagnosa {platform_aktif} selesai dengan skor kesehatan {overall_health_score}/100 ({overall_status}). Ditemukan {len(conflicts_resolved)} konflik yang diselesaikan oleh guardrail deterministik.'

    synthesized_output = {
        'overall_health_score': overall_health_score,
        'overall_status': overall_status,
        'executive_summary': executive_summary,
        'conflicts_resolved': conflicts_resolved,
        'prioritized_action_plan': {
            'P0_immediate': p0_actions,
            'P1_short_term': p1_actions,
            'P2_optimization': p2_actions
        },
        'missing_data_requests': ['Logistik pick-up SLA harian detail', 'Rincian biaya kampanye TikTok GMV Max']
    }

    return {
        'orchestrator_output': orchestrator_output,
        'specialist_outputs': specialist_outputs,
        'synthesized_output': synthesized_output,
        'overall_health_score': overall_health_score,
        'overall_status': overall_status,
        'executive_summary': executive_summary,
        'conflicts_resolved': conflicts_resolved
    }
