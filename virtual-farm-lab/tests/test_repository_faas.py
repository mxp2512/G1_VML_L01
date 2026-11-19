import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from storage import Repository


def make_repo(tmp_path):
    return Repository(db_path=tmp_path / "test.db")


def test_add_and_get_faas_event(tmp_path):
    repo = make_repo(tmp_path)
    repo.add_faas_event({
        "timestamp": "2026-01-01T10:00:00",
        "sim_minute": 600,
        "zone_id": "Z-01",
        "trigger_reason": "LOW_SOIL_MOISTURE",
        "soil_moisture_pct": 15.0,
        "recommended_action": "TRIGGER_DRIP_IRRIGATION",
        "predicted_next_moisture_pct": 15.4,
        "faas_exec_ms": 3.2,
        "http_rtt_ms": 245.0,
        "success": True,
    })
    rows = repo.get_recent_faas_events()
    assert len(rows) == 1
    assert rows[0]["zone_id"] == "Z-01"
    assert rows[0]["recommended_action"] == "TRIGGER_DRIP_IRRIGATION"
    assert rows[0]["success"] == 1


def test_recent_events_newest_first_and_limit(tmp_path):
    repo = make_repo(tmp_path)
    for i in range(5):
        repo.add_faas_event({"sim_minute": i, "zone_id": f"Z-{i}"})
    rows = repo.get_recent_faas_events(limit=3)
    assert [r["sim_minute"] for r in rows] == [4, 3, 2]


def test_command_log(tmp_path):
    repo = make_repo(tmp_path)
    repo.add_command_log("irrigate", "Z-02", {"mm": 5}, timestamp="t1")
    rows = repo.get_recent_commands()
    assert rows[0]["action"] == "irrigate"
    assert '"mm": 5' in rows[0]["params_json"]


def test_clear_removes_new_tables(tmp_path):
    repo = make_repo(tmp_path)
    repo.add_faas_event({"zone_id": "Z-01"})
    repo.add_command_log("irrigate")
    repo.clear()
    assert repo.get_recent_faas_events() == []
    assert repo.get_recent_commands() == []
def test_memory_only_repo_does_not_crash():
    repo = Repository()  # không có db_path
    repo.add_faas_event({"zone_id": "Z-01"})
    assert repo.get_recent_faas_events() == []


if __name__ == "__main__":
    import gc
    import tempfile

    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            if fn.__code__.co_argcount == 0:
                fn()
            else:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
                    fn(Path(d))
                    gc.collect()
            print("PASSED", name)