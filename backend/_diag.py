import pathlib
p = pathlib.Path(r'd:\project\mp-stroban\backend\app\reads_router.py')
s = p.read_text(encoding='utf-8')
start = s.find('@router.get("/api/v1/dashboard/summary")')
end = s.find("    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()")
print(start, end)
print(repr(s[start:end+90]))