"""
Tests for VpnHealthMonitor — hybrid-cloud-network-poc
14 tests covering tunnel parsing, health checks, failover, and notifications.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, call

from src.vpn_manager import (
    VpnHealthMonitor,
    TunnelState,
    TunnelStatus,
    VpnConnection,
    FailoverAction,
    FailoverEvent,
)


# ── Fixtures ─────────────────────────────────────────────────────────────────

def make_tunnel_telemetry(outside_ip: str, status: str, inside_cidr: str = "169.254.0.0/30") -> dict:
    return {
        "OutsideIpAddress": outside_ip,
        "Status": status,
        "StatusMessage": f"Tunnel {status}",
        "InsideCidrBlocks": [inside_cidr],
        "AcceptedRouteCount": 5,
    }


def make_vpn_response(vpn_id: str, tunnel_statuses: list, tgw_id: str = None) -> dict:
    telemetry = [
        make_tunnel_telemetry(f"203.0.113.{i+1}", status)
        for i, status in enumerate(tunnel_statuses)
    ]
    resp = {
        "VpnConnectionId": vpn_id,
        "CustomerGatewayId": "cgw-abc123",
        "VpnGatewayId": "vgw-def456",
        "State": "available",
        "VgwTelemetry": telemetry,
        "Tags": [{"Key": "Name", "Value": "test-vpn"}],
    }
    if tgw_id:
        resp["TransitGatewayId"] = tgw_id
    return resp


def make_mock_ec2(vpn_responses: list) -> MagicMock:
    mock = MagicMock()
    mock.describe_vpn_connections.return_value = {
        "VpnConnections": vpn_responses
    }
    return mock


# ── Tests ─────────────────────────────────────────────────────────────────────

class TestTunnelStatus:
    def test_healthy_tunnel_is_up_with_bgp(self):
        t = TunnelStatus(
            tunnel_id="t1", vpn_connection_id="vpn-1",
            outside_ip="203.0.113.1", inside_cidr="169.254.0.0/30",
            state=TunnelState.UP, last_checked=datetime.now(timezone.utc),
            bgp_session_up=True,
        )
        assert t.is_healthy is True

    def test_tunnel_down_is_not_healthy(self):
        t = TunnelStatus(
            tunnel_id="t1", vpn_connection_id="vpn-1",
            outside_ip="203.0.113.1", inside_cidr="169.254.0.0/30",
            state=TunnelState.DOWN, last_checked=datetime.now(timezone.utc),
            bgp_session_up=False,
        )
        assert t.is_healthy is False

    def test_tunnel_up_without_bgp_is_not_healthy(self):
        t = TunnelStatus(
            tunnel_id="t1", vpn_connection_id="vpn-1",
            outside_ip="203.0.113.1", inside_cidr="169.254.0.0/30",
            state=TunnelState.UP, last_checked=datetime.now(timezone.utc),
            bgp_session_up=False,
        )
        assert t.is_healthy is False


class TestVpnConnection:
    def test_connection_healthy_if_one_tunnel_up(self):
        tunnels = [
            TunnelStatus("t1", "vpn-1", "1.1.1.1", "", TunnelState.UP, datetime.now(timezone.utc), bgp_session_up=True),
            TunnelStatus("t2", "vpn-1", "2.2.2.2", "", TunnelState.DOWN, datetime.now(timezone.utc), bgp_session_up=False),
        ]
        conn = VpnConnection("vpn-1", "cgw-1", "vgw-1", None, tunnels=tunnels)
        assert conn.is_healthy is True
        assert conn.active_tunnel.tunnel_id == "t1"

    def test_connection_unhealthy_if_all_tunnels_down(self):
        tunnels = [
            TunnelStatus("t1", "vpn-1", "1.1.1.1", "", TunnelState.DOWN, datetime.now(timezone.utc), bgp_session_up=False),
            TunnelStatus("t2", "vpn-1", "2.2.2.2", "", TunnelState.DOWN, datetime.now(timezone.utc), bgp_session_up=False),
        ]
        conn = VpnConnection("vpn-1", "cgw-1", "vgw-1", None, tunnels=tunnels)
        assert conn.is_healthy is False
        assert conn.active_tunnel is None


class TestVpnHealthMonitor:
    def test_get_vpn_connection_status_parses_response(self):
        mock_ec2 = make_mock_ec2([make_vpn_response("vpn-123", ["UP", "DOWN"])])
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        conn = monitor.get_vpn_connection_status("vpn-123")
        assert conn is not None
        assert conn.vpn_connection_id == "vpn-123"
        assert len(conn.tunnels) == 2

    def test_get_vpn_connection_returns_none_if_not_found(self):
        mock_ec2 = MagicMock()
        mock_ec2.describe_vpn_connections.return_value = {"VpnConnections": []}
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        result = monitor.get_vpn_connection_status("vpn-nonexistent")
        assert result is None

    def test_list_vpn_connections_excludes_deleted(self):
        responses = [
            make_vpn_response("vpn-1", ["UP", "UP"]),
            {**make_vpn_response("vpn-2", ["DOWN", "DOWN"]), "State": "deleted"},
        ]
        mock_ec2 = make_mock_ec2(responses)
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        connections = monitor.list_vpn_connections()
        assert len(connections) == 1
        assert connections[0].vpn_connection_id == "vpn-1"

    def test_perform_failover_no_action_when_all_healthy(self):
        mock_ec2 = make_mock_ec2([make_vpn_response("vpn-1", ["UP", "UP"])])
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        event = monitor.perform_failover("vpn-1")
        assert event.action == FailoverAction.NONE
        assert event.success is True

    def test_perform_failover_succeeds_with_secondary_tunnel(self):
        mock_ec2 = make_mock_ec2([make_vpn_response("vpn-1", ["DOWN", "UP"])])
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        event = monitor.perform_failover("vpn-1")
        assert event.action == FailoverAction.FAILOVER_COMPLETE
        assert event.success is True
        assert event.failover_tunnel_id is not None

    def test_perform_failover_alerts_when_both_tunnels_down(self):
        mock_ec2 = make_mock_ec2([make_vpn_response("vpn-1", ["DOWN", "DOWN"])])
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        event = monitor.perform_failover("vpn-1")
        assert event.action == FailoverAction.ALERT
        assert event.success is False
        assert event.failover_tunnel_id is None

    def test_failover_triggers_notification_hook(self):
        mock_ec2 = make_mock_ec2([make_vpn_response("vpn-1", ["DOWN", "DOWN"])])
        notifications = []
        monitor = VpnHealthMonitor(
            boto3_client=mock_ec2,
            notification_hook=lambda e: notifications.append(e)
        )
        monitor.perform_failover("vpn-1")
        assert len(notifications) == 1
        assert notifications[0].action == FailoverAction.ALERT

    def test_failover_history_is_recorded(self):
        mock_ec2 = make_mock_ec2([make_vpn_response("vpn-1", ["UP", "UP"])])
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        monitor.perform_failover("vpn-1")
        history = monitor.get_failover_history()
        assert len(history) == 1

    def test_clear_failover_history(self):
        mock_ec2 = make_mock_ec2([make_vpn_response("vpn-1", ["UP", "UP"])])
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        monitor.perform_failover("vpn-1")
        monitor.clear_failover_history()
        assert monitor.get_failover_history() == []

    def test_parse_transit_gateway_id(self):
        mock_ec2 = make_mock_ec2([make_vpn_response("vpn-1", ["UP", "UP"], tgw_id="tgw-abc123")])
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        conn = monitor.get_vpn_connection_status("vpn-1")
        assert conn.transit_gateway_id == "tgw-abc123"

    def test_api_error_returns_none(self):
        mock_ec2 = MagicMock()
        mock_ec2.describe_vpn_connections.side_effect = Exception("API error")
        monitor = VpnHealthMonitor(boto3_client=mock_ec2)
        result = monitor.get_vpn_connection_status("vpn-1")
        assert result is None
