"""store：录入岗位时字段要完整落盘（曾经截止日被误写进注释，保存后丢失）。"""
import store


def test_add_job_keeps_deadline(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "JOBS", tmp_path / "jobs.csv")
    monkeypatch.setattr(store.demo, "DATA", tmp_path)
    jid = store.add_job("Acme", "Analyst", "Requirements: none.", deadline="2027-01-31")
    store.add_job("Beta", "Trainee", "Requirements: none.")
    df = store.load_jobs().set_index("id")
    assert df.loc[jid, "deadline"] == "2027-01-31"
    assert df.loc["my-002", "deadline"] == "not stated"
