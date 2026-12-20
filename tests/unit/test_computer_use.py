"""Computer use: the agent may drive the desktop, but only through the gate.

Two rules are tested here, and they are the whole point of the feature:

* an **approval** - a desktop action does not run until a human says yes
  (unless the operator explicitly allow-listed that kind of action), and
* a **kill switch** - one brake refuses every action, immediately, and kills
  the approvals that were already waiting.

The tests drive the real application gate against a fake desktop, so the
safety rules are exercised without touching a screen.
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.computer_use.computer_use_service import (
    ComputerUseDenied,
    ComputerUseService,
)
from nexus.domain.ports.desktop_controller import DesktopController
from nexus.domain.value_objects.computer_use import (
    ApprovalDecision,
    ComputerAction,
    ComputerActionKind,
    ComputerUseError,
    ComputerUsePolicy,
    KillSwitch,
)


class FakeDesktop(DesktopController):
    """A desktop that records what it was asked to do."""

    def __init__(self) -> None:
        self.performed: list[ComputerAction] = []
        self.fail = False

    def screen_size(self) -> tuple[int, int]:
        return (1920, 1080)

    def list_windows(self) -> list[dict]:
        return [{"handle": 1, "title": "Fake"}]

    def capture_screen(self) -> dict:
        return {"width": 1920, "height": 1080, "png": b"\x89PNG", "size": 4}

    def perform(self, action: ComputerAction) -> dict:
        if self.fail:
            raise RuntimeError("the desktop exploded")
        self.performed.append(action)
        return {"ok": True}


def _service(
    desktop: FakeDesktop | None = None,
    *,
    enabled: bool = True,
    auto_approve: frozenset[ComputerActionKind] = frozenset(),
    timeout: float = 5.0,
) -> tuple[ComputerUseService, FakeDesktop]:
    fake = desktop or FakeDesktop()
    policy = ComputerUsePolicy(
        enabled=enabled,
        auto_approve_kinds=auto_approve,
        approval_timeout_seconds=timeout,
    )
    return ComputerUseService(fake, policy), fake


# --------------------------------------------------------------------------- #
# Domain: the rules are values
# --------------------------------------------------------------------------- #


def test_an_action_validates_its_own_shape():
    with pytest.raises(ComputerUseError):
        ComputerAction(kind=ComputerActionKind.TYPE)
    with pytest.raises(ComputerUseError):
        ComputerAction(kind=ComputerActionKind.KEY)
    with pytest.raises(ComputerUseError):
        ComputerAction(kind=ComputerActionKind.HOTKEY, keys=("ctrl",))
    with pytest.raises(ComputerUseError):
        ComputerAction(kind=ComputerActionKind.FOCUS_WINDOW)
    with pytest.raises(ComputerUseError):
        ComputerAction(kind=ComputerActionKind.CLICK, x=-1)
    with pytest.raises(ComputerUseError):
        ComputerAction(kind=ComputerActionKind.CLICK, button="thumb")
    with pytest.raises(ComputerUseError):
        ComputerAction(kind="teleport")


def test_the_policy_is_fail_closed():
    policy = ComputerUsePolicy(enabled=False)
    assert policy.needs_approval(ComputerAction(kind=ComputerActionKind.SCREENSHOT)) is True
    assert policy.needs_approval(ComputerAction(kind=ComputerActionKind.CLICK, x=1, y=1)) is True


def test_only_harmless_kinds_can_be_auto_approved():
    policy = ComputerUsePolicy(
        enabled=True,
        auto_approve_kinds=frozenset({ComputerActionKind.SCREENSHOT}),
    )
    assert policy.needs_approval(ComputerAction(kind=ComputerActionKind.SCREENSHOT)) is False
    assert policy.needs_approval(ComputerAction(kind=ComputerActionKind.CLICK, x=1, y=1)) is True


@pytest.mark.parametrize(
    "kind",
    [
        ComputerActionKind.CLICK,
        ComputerActionKind.DOUBLE_CLICK,
        ComputerActionKind.RIGHT_CLICK,
        ComputerActionKind.TYPE,
        ComputerActionKind.KEY,
        ComputerActionKind.HOTKEY,
    ],
)
def test_clicking_typing_and_keys_can_never_be_auto_approved(kind):
    """The dangerous kinds are not an operator preference - they are refused."""
    with pytest.raises(ComputerUseError):
        ComputerUsePolicy(enabled=True, auto_approve_kinds=frozenset({kind}))


def test_the_kill_switch_is_a_value_with_an_audit_trail():
    switch = KillSwitch.engage("something looked wrong", by="operator")
    assert switch.engaged is True
    assert switch.reason == "something looked wrong"
    assert switch.engaged_by == "operator"
    assert switch.engaged_at > 0


def test_an_action_summarises_itself_for_the_approval_card():
    assert "click" in ComputerAction(kind=ComputerActionKind.CLICK, x=10, y=20).summary()
    assert "type" in ComputerAction(kind=ComputerActionKind.TYPE, text="hello").summary()
    assert "ctrl+s" in ComputerAction(kind=ComputerActionKind.HOTKEY, keys=("ctrl", "s")).summary()


# --------------------------------------------------------------------------- #
# The gate: approval
# --------------------------------------------------------------------------- #


def test_a_disabled_gate_refuses_everything():
    service, desktop = _service(enabled=False)

    with pytest.raises(ComputerUseDenied) as excinfo:
        asyncio.run(service.perform(ComputerAction(kind=ComputerActionKind.LIST_WINDOWS)))

    assert "disabled" in str(excinfo.value)
    assert desktop.performed == []


def test_an_action_waits_for_a_human_and_then_runs():
    service, desktop = _service()
    request_box: list[str] = []

    async def scenario():
        task = asyncio.create_task(service.perform(ComputerAction(kind=ComputerActionKind.CLICK, x=5, y=6)))
        # Let the gate publish the request before we answer it.
        for _ in range(50):
            await asyncio.sleep(0.01)
            pending = service.pending_approvals()
            if pending:
                break
        assert pending, "the gate did not ask for approval"
        request_box.append(pending[0]["request_id"])
        service.decide(pending[0]["request_id"], ApprovalDecision.APPROVED, by="operator")
        return await task

    result = asyncio.run(scenario())

    assert result["ok"] is True
    assert len(desktop.performed) == 1
    assert desktop.performed[0].kind is ComputerActionKind.CLICK


def test_a_denied_action_never_touches_the_desktop():
    service, desktop = _service()

    async def scenario():
        task = asyncio.create_task(
            service.perform(ComputerAction(kind=ComputerActionKind.TYPE, text="secret"))
        )
        for _ in range(50):
            await asyncio.sleep(0.01)
            pending = service.pending_approvals()
            if pending:
                break
        service.decide(pending[0]["request_id"], ApprovalDecision.DENIED, by="operator")
        return await task

    with pytest.raises(ComputerUseDenied):
        asyncio.run(scenario())
    assert desktop.performed == []


def test_an_action_that_is_not_approved_in_time_expires():
    service, desktop = _service(timeout=0.05)

    with pytest.raises(ComputerUseDenied) as excinfo:
        asyncio.run(service.perform(ComputerAction(kind=ComputerActionKind.LIST_WINDOWS)))

    assert "expired" in str(excinfo.value)
    assert desktop.performed == []


def test_an_allow_listed_kind_runs_without_a_human():
    service, desktop = _service(
        auto_approve=frozenset({ComputerActionKind.LIST_WINDOWS}),
    )

    result = asyncio.run(service.perform(ComputerAction(kind=ComputerActionKind.LIST_WINDOWS)))

    assert result["ok"] is True
    assert desktop.performed[0].kind is ComputerActionKind.LIST_WINDOWS


# --------------------------------------------------------------------------- #
# The gate: the kill switch
# --------------------------------------------------------------------------- #


def test_the_kill_switch_refuses_before_any_approval_is_asked_for():
    service, desktop = _service()
    service.engage_kill_switch("operator pulled the brake")

    with pytest.raises(ComputerUseDenied) as excinfo:
        asyncio.run(service.perform(ComputerAction(kind=ComputerActionKind.LIST_WINDOWS)))

    assert "kill switch" in str(excinfo.value)
    assert service.pending_approvals() == []
    assert desktop.performed == []


def test_the_kill_switch_kills_the_approvals_already_waiting():
    service, desktop = _service()

    async def scenario():
        task = asyncio.create_task(service.perform(ComputerAction(kind=ComputerActionKind.CLICK, x=1, y=2)))
        for _ in range(50):
            await asyncio.sleep(0.01)
            pending = service.pending_approvals()
            if pending:
                break
        assert pending
        service.engage_kill_switch("pulled while the agent was waiting")
        return await task

    with pytest.raises(ComputerUseDenied):
        asyncio.run(scenario())
    assert desktop.performed == []


def test_the_kill_switch_is_checked_again_right_before_the_action_runs():
    """An approval that arrives after the brake was pulled must not be honoured."""
    service, desktop = _service()

    async def approve_then_brake(action):
        service.engage_kill_switch("pulled after the approval")
        return ApprovalDecision.APPROVED

    service._request_approval = approve_then_brake  # noqa: SLF001 - deterministic race

    with pytest.raises(ComputerUseDenied) as excinfo:
        asyncio.run(service.perform(ComputerAction(kind=ComputerActionKind.CLICK, x=3, y=4)))

    assert "kill switch" in str(excinfo.value)
    assert desktop.performed == []


def test_releasing_the_kill_switch_restores_the_gate():
    service, desktop = _service(auto_approve=frozenset({ComputerActionKind.LIST_WINDOWS}))
    service.engage_kill_switch("stop")
    service.release_kill_switch()

    result = asyncio.run(service.perform(ComputerAction(kind=ComputerActionKind.LIST_WINDOWS)))
    assert result["ok"] is True
    assert len(desktop.performed) == 1


def test_a_failing_desktop_is_reported_not_raised():
    service, desktop = _service(auto_approve=frozenset({ComputerActionKind.LIST_WINDOWS}))
    desktop.fail = True

    result = asyncio.run(service.perform(ComputerAction(kind=ComputerActionKind.LIST_WINDOWS)))

    assert result["ok"] is False
    assert "exploded" in result["error"]


# --------------------------------------------------------------------------- #
# The tool
# --------------------------------------------------------------------------- #


def test_the_computer_use_tool_refuses_when_the_gate_is_off():
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_computer_use_service,
    )

    service, desktop = _service(enabled=False)
    set_computer_use_service(service)
    try:
        result = asyncio.run(EXTENDED_HANDLERS["computer_use"]({"action": "list_windows"}))
    finally:
        set_computer_use_service(None)

    assert result["ok"] is False
    assert "disabled" in result["error"]
    assert desktop.performed == []


def test_the_computer_use_tool_builds_the_action_from_the_arguments():
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_computer_use_service,
    )

    service, desktop = _service(auto_approve=frozenset({ComputerActionKind.LIST_WINDOWS}))
    set_computer_use_service(service)
    try:
        result = asyncio.run(EXTENDED_HANDLERS["computer_use"]({"action": "list_windows"}))
    finally:
        set_computer_use_service(None)

    assert result["ok"] is True
    assert desktop.performed[0].kind is ComputerActionKind.LIST_WINDOWS


def test_the_computer_use_tool_rejects_an_unknown_action():
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_computer_use_service,
    )

    service, _ = _service()
    set_computer_use_service(service)
    try:
        result = asyncio.run(EXTENDED_HANDLERS["computer_use"]({"action": "teleport"}))
    finally:
        set_computer_use_service(None)

    assert result["ok"] is False
    assert "unknown computer action" in result["error"]


def test_the_legacy_mouse_tool_cannot_escape_the_gate():
    """A tool that could drive the screen without the gate would make it a suggestion."""
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_computer_use_service,
    )

    service, desktop = _service(enabled=False)
    set_computer_use_service(service)
    try:
        result = asyncio.run(EXTENDED_HANDLERS["mouse_click"]({"x": 10, "y": 10}))
    finally:
        set_computer_use_service(None)

    assert result["ok"] is False
    assert desktop.performed == []


def test_the_legacy_screenshot_tool_cannot_escape_the_gate():
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_computer_use_service,
    )

    service, desktop = _service(enabled=False)
    set_computer_use_service(service)
    try:
        result = asyncio.run(EXTENDED_HANDLERS["screenshot"]({}))
    finally:
        set_computer_use_service(None)

    assert result["ok"] is False
    assert desktop.performed == []


# --------------------------------------------------------------------------- #
# The Windows adapter
# --------------------------------------------------------------------------- #


def test_the_windows_adapter_encodes_a_real_png():
    from nexus.infrastructure.adapters.desktop.windows_desktop_controller import (
        _encode_png,
    )

    png = _encode_png(1, 1, b"\x00\xff\x00")
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"IHDR" in png
    assert png.endswith(b"IEND\xae\x42\x60\x82")


def test_the_windows_adapter_refuses_when_there_is_no_desktop():
    import nexus.infrastructure.adapters.desktop.windows_desktop_controller as adapter
    from nexus.domain.ports.desktop_controller import DesktopUnavailableError

    controller = adapter.WindowsDesktopController()
    if controller._available:  # noqa: SLF001 - the point of the check
        pytest.skip("this host has an interactive desktop session")
    with pytest.raises(DesktopUnavailableError):
        controller.list_windows()


def test_the_windows_adapter_reports_the_screen_size_when_it_can():
    from nexus.infrastructure.adapters.desktop.windows_desktop_controller import (
        WindowsDesktopController,
    )

    controller = WindowsDesktopController()
    if not controller._available:  # noqa: SLF001
        pytest.skip("this host has no interactive desktop session")
    try:
        width, height = controller.screen_size()
    except Exception:
        pytest.skip("this session has no desktop to measure")
    assert width > 0 and height > 0


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def _client(container):
    from fastapi.testclient import TestClient

    from nexus.infrastructure.api.main import create_app

    app = create_app()
    app.state.container = container
    return TestClient(app)


def test_the_computer_use_routes_expose_the_gate():
    from tests.fakes.container import TEST_API_KEY_1, FakeContainer

    container = FakeContainer()
    service, _ = _service()
    container.computer_use = service
    client = _client(container)
    headers = {"Authorization": f"Bearer {TEST_API_KEY_1}"}

    state = client.get("/v1/computer-use/state", headers=headers)
    assert state.status_code == 200
    assert state.json()["enabled"] is True
    assert state.json()["kill_switch"]["engaged"] is False

    approvals = client.get("/v1/computer-use/approvals", headers=headers)
    assert approvals.status_code == 200
    assert approvals.json()["approvals"] == []


def test_the_kill_switch_route_engages_and_releases():
    from tests.fakes.container import TEST_API_KEY_1, FakeContainer

    container = FakeContainer()
    service, _ = _service()
    container.computer_use = service
    client = _client(container)
    headers = {"Authorization": f"Bearer {TEST_API_KEY_1}"}

    engaged = client.post(
        "/v1/computer-use/kill-switch",
        json={"engaged": True, "reason": "test"},
        headers=headers,
    )
    assert engaged.status_code == 200
    assert engaged.json()["engaged"] is True

    released = client.post(
        "/v1/computer-use/kill-switch",
        json={"engaged": False},
        headers=headers,
    )
    assert released.status_code == 200
    assert released.json()["engaged"] is False


def test_the_approval_route_records_a_decision():
    import httpx

    from nexus.infrastructure.api.main import create_app
    from tests.fakes.container import TEST_API_KEY_1, FakeContainer

    container = FakeContainer()
    service, desktop = _service()
    container.computer_use = service
    app = create_app()
    app.state.container = container
    headers = {"Authorization": f"Bearer {TEST_API_KEY_1}"}

    async def scenario():
        task = asyncio.create_task(service.perform(ComputerAction(kind=ComputerActionKind.CLICK, x=1, y=1)))
        request_id = ""
        for _ in range(100):
            await asyncio.sleep(0.01)
            pending = service.pending_approvals()
            if pending:
                request_id = pending[0]["request_id"]
                break
        assert request_id, "the gate did not ask for approval"

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://nexus") as client:
            response = await client.post(
                f"/v1/computer-use/approvals/{request_id}",
                json={"decision": "denied"},
                headers=headers,
            )
            unknown = await client.post(
                "/v1/computer-use/approvals/nope",
                json={"decision": "denied"},
                headers=headers,
            )
        with pytest.raises(ComputerUseDenied):
            await task
        return response, unknown

    response, unknown = asyncio.run(scenario())

    assert response.status_code == 200
    assert response.json()["decision"] == "denied"
    assert unknown.status_code == 404
    assert desktop.performed == []


def test_the_computer_use_routes_require_authentication():
    from tests.fakes.container import FakeContainer

    container = FakeContainer()
    service, _ = _service()
    container.computer_use = service
    client = _client(container)

    assert client.get("/v1/computer-use/state").status_code == 401
    assert client.get("/v1/computer-use/approvals").status_code == 401
