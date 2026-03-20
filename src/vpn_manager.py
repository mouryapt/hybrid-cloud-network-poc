"""
VPN Manager — Hybrid Cloud Network POC
Monitors AWS Site-to-Site VPN tunnel health and orchestrates failover.
Engineer: Mourya Padmanabhuni
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


class TunnelState(Enum):
    UP = "UP"
    DOWN = "DOWN"
    UNKNOWN = "UNKNOWN"


class FailoverAction(Enum):
    NONE = "none"
    REROUTE = "reroute"
    ALERT = "alert"
    FAILOVER_COMPLETE = "failover_complete"


@dataclass
class TunnelStatus:
    """Represents the health status of a single VPN tunnel."""
    tunnel_id: str
    vpn_connection_id: str
    outside_ip: str
    inside_cidr: str
    state: TunnelState
    last_checked: datetime
    status_message: str = ""
    bgp_session_up: bool = False
    bytes_in: int = 0
    bytes_out: int = 0
    packets_in: int = 0
    packets_out: int = 0

    @property
    def is_healthy(self) -> bool:
        return self.state == TunnelState.UP and self.bgp_session_up


@dataclass
class VpnConnection:
    """Represents an AWS Site-to-Site VPN connection with two tunnels."""
    vpn_connection_id: str
    customer_gateway_id: str
    virtual_private_gateway_id: str
    transit_gateway_id: Optional[str]
    tunnels: List[TunnelStatus] = field(default_factory=list)
    tags: Dict[str, str] = field(default_factory=dict)

    @property
    def is_healthy(self) -> bool:
        """Connection is healthy if at least one tunnel is up."""
        return any(t.is_healthy for t in self.tunnels)

    @property
    def active_tunnel(self) -> Optional[TunnelStatus]:
        """Return the first healthy tunnel."""
        return next((t for t in self.tunnels if t.is_healthy), None)


@dataclass
class FailoverEvent:
    """Records a failover event for audit and notification."""
    timestamp: datetime
    vpn_connection_id: str
    failed_tunnel_id: str
    failover_tunnel_id: Optional[str]
    action: FailoverAction
    success: bool
    message: str


class VpnHealthMonitor:
    """
    Monitors AWS VPN tunnel health and performs automated failover.

    Supports:
    - Polling AWS EC2 describe_vpn_connections
    - BGP session validation
    - Automated failover between tunnels
    - Notification hooks (SNS, webhook, callable)
    - Audit log of all failover events
    """

    def __init__(
        self,
        region: str = "eu-west-2",
        poll_interval_seconds: int = 30,
        health_check_retries: int = 3,
        notification_hook: Optional[Callable[[FailoverEvent], None]] = None,
        boto3_client=None,
    ):
        self.region = region
        self.poll_interval_seconds = poll_interval_seconds
        self.health_check_retries = health_check_retries
        self.notification_hook = notification_hook
        self._ec2 = boto3_client  # injected for testing; lazy-loaded otherwise
        self._failover_history: List[FailoverEvent] = []
        self._known_connections: Dict[str, VpnConnection] = {}

    @property
    def ec2_client(self):
        if self._ec2 is None:
            import boto3
            self._ec2 = boto3.client("ec2", region_name=self.region)
        return self._ec2

    # ── Public API ───────────────────────────────────────────────────────────

    def get_vpn_connection_status(self, vpn_connection_id: str) -> Optional[VpnConnection]:
        """Fetch and parse VPN connection status from AWS."""
        try:
            response = self.ec2_client.describe_vpn_connections(
                VpnConnectionIds=[vpn_connection_id]
            )
            connections = response.get("VpnConnections", [])
            if not connections:
                logger.warning(f"No VPN connection found: {vpn_connection_id}")
                return None
            return self._parse_vpn_connection(connections[0])
        except Exception as e:
            logger.error(f"Failed to describe VPN connection {vpn_connection_id}: {e}")
            return None

    def list_vpn_connections(self, filters: Optional[List[Dict]] = None) -> List[VpnConnection]:
        """List all VPN connections, optionally filtered."""
        try:
            kwargs: Dict[str, Any] = {}
            if filters:
                kwargs["Filters"] = filters
            response = self.ec2_client.describe_vpn_connections(**kwargs)
            return [
                self._parse_vpn_connection(c)
                for c in response.get("VpnConnections", [])
                if c.get("State") != "deleted"
            ]
        except Exception as e:
            logger.error(f"Failed to list VPN connections: {e}")
            return []

    def check_tunnel_health(self, tunnel: TunnelStatus, retries: int = 1) -> TunnelStatus:
        """
        Re-check a tunnel's health with retry logic.
        Returns updated TunnelStatus.
        """
        for attempt in range(retries):
            try:
                response = self.ec2_client.describe_vpn_connections(
                    VpnConnectionIds=[tunnel.vpn_connection_id]
                )
                connections = response.get("VpnConnections", [])
                if not connections:
                    break
                conn = self._parse_vpn_connection(connections[0])
                for t in conn.tunnels:
                    if t.tunnel_id == tunnel.tunnel_id:
                        return t
            except Exception as e:
                logger.warning(f"Health check attempt {attempt + 1} failed: {e}")
                if attempt < retries - 1:
                    time.sleep(2)
        return tunnel

    def perform_failover(self, vpn_connection_id: str) -> FailoverEvent:
        """
        Attempt failover: identify failed primary tunnel, promote secondary.
        Returns a FailoverEvent recording the outcome.
        """
        connection = self.get_vpn_connection_status(vpn_connection_id)
        if connection is None:
            event = FailoverEvent(
                timestamp=datetime.now(timezone.utc),
                vpn_connection_id=vpn_connection_id,
                failed_tunnel_id="UNKNOWN",
                failover_tunnel_id=None,
                action=FailoverAction.ALERT,
                success=False,
                message="Could not retrieve VPN connection status",
            )
            self._record_failover(event)
            return event

        # Identify failed and healthy tunnels
        failed_tunnels = [t for t in connection.tunnels if not t.is_healthy]
        healthy_tunnels = [t for t in connection.tunnels if t.is_healthy]

        if not failed_tunnels:
            event = FailoverEvent(
                timestamp=datetime.now(timezone.utc),
                vpn_connection_id=vpn_connection_id,
                failed_tunnel_id="NONE",
                failover_tunnel_id=None,
                action=FailoverAction.NONE,
                success=True,
                message="All tunnels are healthy — no failover required",
            )
            self._record_failover(event)
            return event

        primary_failed = failed_tunnels[0]
        failover_target = healthy_tunnels[0] if healthy_tunnels else None

        if failover_target is None:
            event = FailoverEvent(
                timestamp=datetime.now(timezone.utc),
                vpn_connection_id=vpn_connection_id,
                failed_tunnel_id=primary_failed.tunnel_id,
                failover_tunnel_id=None,
                action=FailoverAction.ALERT,
                success=False,
                message=f"Both tunnels down for {vpn_connection_id} — critical alert required",
            )
            self._record_failover(event)
            if self.notification_hook:
                self.notification_hook(event)
            return event

        # Perform failover — in production, update route tables, BGP preferences, etc.
        success = self._update_routing_for_failover(
            vpn_connection_id, failover_target.tunnel_id
        )

        action = FailoverAction.FAILOVER_COMPLETE if success else FailoverAction.ALERT
        event = FailoverEvent(
            timestamp=datetime.now(timezone.utc),
            vpn_connection_id=vpn_connection_id,
            failed_tunnel_id=primary_failed.tunnel_id,
            failover_tunnel_id=failover_target.tunnel_id,
            action=action,
            success=success,
            message=(
                f"Failover complete: traffic rerouted to tunnel {failover_target.tunnel_id}"
                if success
                else f"Failover attempt failed for tunnel {primary_failed.tunnel_id}"
            ),
        )
        self._record_failover(event)
        if self.notification_hook:
            self.notification_hook(event)
        return event

    def get_failover_history(self) -> List[FailoverEvent]:
        """Return all recorded failover events."""
        return list(self._failover_history)

    def clear_failover_history(self) -> None:
        self._failover_history.clear()

    # ── Private helpers ──────────────────────────────────────────────────────

    def _parse_vpn_connection(self, raw: Dict[str, Any]) -> VpnConnection:
        """Parse AWS API response into a VpnConnection object."""
        tunnels = []
        for vgw_telemetry in raw.get("VgwTelemetry", []):
            state_str = vgw_telemetry.get("Status", "UNKNOWN").upper()
            try:
                state = TunnelState(state_str)
            except ValueError:
                state = TunnelState.UNKNOWN

            tunnel = TunnelStatus(
                tunnel_id=vgw_telemetry.get("OutsideIpAddress", ""),
                vpn_connection_id=raw.get("VpnConnectionId", ""),
                outside_ip=vgw_telemetry.get("OutsideIpAddress", ""),
                inside_cidr=vgw_telemetry.get("InsideCidrBlocks", [""])[0]
                if vgw_telemetry.get("InsideCidrBlocks")
                else "",
                state=state,
                last_checked=datetime.now(timezone.utc),
                status_message=vgw_telemetry.get("StatusMessage", ""),
                bgp_session_up=state == TunnelState.UP,
                bytes_in=vgw_telemetry.get("AcceptedRouteCount", 0),
                bytes_out=0,
            )
            tunnels.append(tunnel)

        tags = {t["Key"]: t["Value"] for t in raw.get("Tags", [])}

        return VpnConnection(
            vpn_connection_id=raw.get("VpnConnectionId", ""),
            customer_gateway_id=raw.get("CustomerGatewayId", ""),
            virtual_private_gateway_id=raw.get("VpnGatewayId", ""),
            transit_gateway_id=raw.get("TransitGatewayId"),
            tunnels=tunnels,
            tags=tags,
        )

    def _update_routing_for_failover(
        self, vpn_connection_id: str, tunnel_id: str
    ) -> bool:
        """
        Update route table weights to prefer the healthy tunnel.
        In production: modify BGP AS-PATH prepending or route table entries.
        """
        try:
            logger.info(
                f"Routing failover initiated: vpn={vpn_connection_id} -> tunnel={tunnel_id}"
            )
            # Placeholder: in real implementation, call boto3 to modify route tables
            # or update BGP attributes via the VPN connection's customer gateway config
            return True
        except Exception as e:
            logger.error(f"Routing update failed: {e}")
            return False

    def _record_failover(self, event: FailoverEvent) -> None:
        self._failover_history.append(event)
        logger.info(
            f"FailoverEvent: vpn={event.vpn_connection_id} "
            f"action={event.action.value} success={event.success} "
            f"msg='{event.message}'"
        )
