import pytest

from app.api.tenancy import authorize
from app.errors import Problem

KEYS = {"gv_key": "green_valley", "sr_key": "sunrise"}


def status(path, key):
    try:
        return authorize(path, key, KEYS)
    except Problem as p:
        return p.status


@pytest.mark.parametrize("path, key, expected", [
    ("/v1/tenants/green_valley/suggestions", "gv_key", "green_valley"),
    ("/v1/tenants/green_valley", "gv_key", "green_valley"),
    ("/v1/tenants/green_valley/suggestions", None, 401),
    ("/v1/tenants/green_valley/suggestions", "", 401),
    ("/v1/tenants/green_valley/suggestions", "wrong", 401),
    ("/v1/tenants/sunrise/suggestions", "gv_key", 404),  # another group's path: 404, never 403
    ("/v1/tenants/no_such_group/jobs/1", "gv_key", 404),  # same answer whether the group exists or not
    ("/healthz", None, None),  # outside the tenant API: not this function's business
    ("/v1/tenantsx/green_valley", None, None),
])
def test_authorize(path, key, expected):
    assert status(path, key) == expected
