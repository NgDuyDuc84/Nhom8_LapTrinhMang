"""Read demo evidence from the selected temporary store, without changing it."""
from db import database, repository


def read_simulation_summary(start=None, end=None, *, connection=None):
    connection = connection or database.get_connection()
    marker = connection.execute("SELECT value FROM Meta WHERE key='simulation_started'").fetchone()
    if marker is None:
        return None
    clauses, args = [], []
    if start is not None:
        clauses.append("ts>=?")
        args.append(repository._to_iso(start))
    if end is not None:
        clauses.append("ts<=?")
        args.append(repository._to_iso(end))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    events = [dict(row) for row in connection.execute(
        "SELECT * FROM SimulationEvents" + where + " ORDER BY ts,id", args)]
    latest = connection.execute("SELECT scenario,label FROM SimulationEvents WHERE kind IN ('scenario','recovery','start') ORDER BY id DESC LIMIT 1").fetchone()
    paused = connection.execute("SELECT value FROM Meta WHERE key='simulation_paused'").fetchone()
    return {
        "started": marker[0], "paused": bool(paused and paused[0] == "1"),
        "scenario": "Mạng ổn" if not latest or latest["scenario"] == "stable" else latest["label"],
        "events": events,
        "scenario_count": sum(event["kind"] == "scenario" for event in events),
        "recoveries": sum(event["kind"] == "recovery" for event in events),
        "alert_count": connection.execute("SELECT count(*) FROM Alerts" + where, args).fetchone()[0],
        "sample_count": connection.execute("SELECT count(*) FROM PingLog" + where, args).fetchone()[0],
    }
