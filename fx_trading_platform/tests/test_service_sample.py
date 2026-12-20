import json
from datetime import datetime
from fx_trading_platform.backtesting.service_sample import status, alerts, tail


def test_timing_and_missing_heartbeat(tmp_path):
    stamp = "2026-12-20 12:00:00"
    lines = [stamp+" Pipeline "+json.dumps(dict(task=t, completed=True, interval_s=g, ms=110))
             for t,g in (("poll", 10.022), ("scan", 31))]
    lines.append(stamp+' Scan diagnostics {"data_skips":{"stale quote":80},"frozen_policy_match":true}')
    log = tmp_path/"test"
    log.write_text("x"*500+"\n"+"\n".join(lines))
    row = status(tail(log, 400), datetime.fromisoformat(stamp).timestamp()+1)
    row.update(worker={"generation": 1, "anon": 200*2**20}, observer={})
    assert row["stale"] == 80
    assert alerts(row, None) == ["observer_late_or_unknown"]
    row.update(observer_age=30, poll_max_gap=21, reconnect=True)
    assert alerts(row, {"worker":{"generation":1,"anon":0}}) == [
        "poll_late_or_unknown", "broker_reconnect", "anonymous_growth"]
    assert "anonymous_growth" not in alerts(row, {"worker":{"generation":2,"anon":0}})


def test_sessions_and_empty_buckets(tmp_path):
    from datetime import timezone
    from fx_trading_platform.backtesting.service_report import report, session, stats
    utc = timezone.utc
    assert session(datetime(2026,3,16,12,tzinfo=utc)) == "London+NY"
    assert session(datetime(2026,1,12,12,tzinfo=utc)) == "London"
    assert session(datetime(2026,1,12,18,tzinfo=utc)) == "NY"
    assert stats(range(1,101))["p95"] == 95
    log = tmp_path/"log"
    log.write_text("".join(f'2026-01-12 11:0{i}:00 Scan diagnostics '+json.dumps(
        {"analyzed":0,"screening":{"EURUSD":"stale quote"}})+"\n" for i in [0,3]))
    group = report(log,datetime(2026,1,12,tzinfo=utc),datetime(2026,1,13,tzinfo=utc),
                   utc,tmp_path)["London"]
    assert group["empty_60s_EURUSD"]["total"] == 2
    assert group["stale_EURUSD"]["total"] == 2
    assert group["inactive_EURUSD"]["total"] == 0
