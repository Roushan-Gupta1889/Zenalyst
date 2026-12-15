import json
import logging

from app.logging_setup import JsonFormatter, request_id_var, tenant_var


def test_log_lines_are_json_with_request_id_and_tenant():
    rid, tenant = request_id_var.set("req-1"), tenant_var.set("green_valley")
    try:
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "build %s", ("done",), None)
        record.fields = {"rows": 3}
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(rid)
        tenant_var.reset(tenant)
    assert line["message"] == "build done" and line["request_id"] == "req-1"
    assert line["tenant"] == "green_valley" and line["rows"] == 3 and line["level"] == "INFO"
