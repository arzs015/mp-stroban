import io, sys

path = r'd:\project\mp-stroban\backend\app\reads_router.py'
s = io.open(path, encoding='utf-8').read()

# 1) dashboard_summary: add current_user dependency and guard
old_sig = '''def dashboard_summary(
    workspace_id: str = Query(..., description="ID workspace wajib"),
    store_id: Optional[str] = Query(None, description="Filter store ID tunggal (backward-compatible)"),
    store_ids: Optional[List[str]] = Query(
        None, description="Multi-select toko: comma-separated (id1,id2) atau repeated param"
    ),
    period: str = Query("month", description="today|day|week|last7|last30|month|year|custom"),
    year: Optional[int] = Query(None, description="Tahun pilihan jika period=year"),
    granularity: Optional[str] = Query(None, description="day|month"),
    start_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Endpoint agregasi dashboard: GMV, total orders, total qty sold, series, by_store (Decimal NUMERIC(18,2)).

    Filter toko: ``store_ids`` (multi) digabung dengan ``store_id`` (tunggal).
    Tanpa keduanya -> semua toko dalam workspace. Semua ``store_ids`` wajib
    milik workspace aktif; ID asing -> 404 (tanpa membocorkan toko tenant lain).
    """
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()'''

new_sig = '''def dashboard_summary(
    workspace_id: Optional[str] = Query(None, description="ID workspace wajib (harus sama dengan workspace user login)"),
    store_id: Optional[str] = Query(None, description="Filter store ID tunggal (backward-compatible)"),
    store_ids: Optional[List[str]] = Query(
        None, description="Multi-select toko: comma-separated (id1,id2) atau repeated param"
    ),
    period: str = Query("month", description="today|day|week|last7|last30|month|year|custom"),
    year: Optional[int] = Query(None, description="Tahun pilihan jika period=year"),
    granularity: Optional[str] = Query(None, description="day|month"),
    start_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Endpoint agregasi dashboard: GMV, total orders, total qty sold, series, by_store (Decimal NUMERIC(18,2)).

    workspace_id harus sama dengan workspace milik user yang login
    (403 jika berbeda). Tanpa keduanya -> semua toko dalam workspace.
    """
    if workspace_id != str(current_user.workspace_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="workspace_id tidak boleh berbeda dari workspace user login")
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()'''

assert old_sig in s, "old_sig not found"
s = s.replace(old_sig, new_sig)

# 2) burning_ads: add current_user dependency
old_burn = '''@router.get("/api/v1/ads/burn")
def burning_ads(
    workspace_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Kampanye dengan CIR>40% atau ROAS<2 (ambang burn UI), terurut spend tertinggi."""
    stores = _stores_query(db, workspace_id, store_id)'''

new_burn = '''@router.get("/api/v1/ads/burn")
def burning_ads(
    workspace_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Kampanye dengan CIR>40% atau ROAS<2 (ambang burn UI), terurut spend tertinggi."""
    ws_id = workspace_id or str(current_user.workspace_id)
    if ws_id != str(current_user.workspace_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="workspace_id tidak boleh berbeda dari workspace user login")
    stores = _stores_query(db, ws_id, store_id)'''

assert old_burn in s, "old_burn not found"
s = s.replace(old_burn, new_burn)

io.open(path, 'w', encoding='utf-8').write(s)
print("patched reads_router.py")
