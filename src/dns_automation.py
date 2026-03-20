"""
DNS Automation — Hybrid Cloud Network POC
Route 53 and Azure DNS record lifecycle management with CI/CD integration.
Engineer: Mourya Padmanabhuni
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class RecordType(Enum):
    A = "A"
    AAAA = "AAAA"
    CNAME = "CNAME"
    TXT = "TXT"
    MX = "MX"
    NS = "NS"
    PTR = "PTR"
    SRV = "SRV"


class DnsProvider(Enum):
    ROUTE53 = "route53"
    AZURE_DNS = "azure_dns"


@dataclass
class DnsRecord:
    """Represents a DNS record across Route 53 or Azure DNS."""
    name: str
    record_type: RecordType
    values: List[str]
    ttl: int = 300
    zone_id: str = ""
    provider: DnsProvider = DnsProvider.ROUTE53
    comment: str = ""

    def __post_init__(self):
        if not self.name:
            raise ValueError("DNS record name cannot be empty")
        if not self.values:
            raise ValueError("DNS record must have at least one value")
        if self.ttl < 0:
            raise ValueError(f"TTL must be non-negative, got {self.ttl}")

    @property
    def fqdn(self) -> str:
        """Return the fully qualified domain name."""
        if not self.name.endswith("."):
            return self.name + "."
        return self.name


@dataclass
class DnsChangeResult:
    """Result of a DNS record operation."""
    success: bool
    record: DnsRecord
    operation: str  # "upsert" | "delete" | "get"
    change_id: Optional[str] = None
    error: Optional[str] = None
    provider_response: Dict[str, Any] = field(default_factory=dict)


class Route53Manager:
    """
    Manages Route 53 hosted zone records with upsert/delete operations.
    Supports both public and private hosted zones.
    """

    def __init__(self, boto3_client=None, region: str = "eu-west-2"):
        self._client = boto3_client
        self.region = region

    @property
    def client(self):
        if self._client is None:
            import boto3
            self._client = boto3.client("route53", region_name=self.region)
        return self._client

    def upsert_record(self, record: DnsRecord) -> DnsChangeResult:
        """Create or update a DNS record in Route 53."""
        if not record.zone_id:
            return DnsChangeResult(
                success=False,
                record=record,
                operation="upsert",
                error="zone_id is required for Route 53 operations",
            )

        change_batch = self._build_change_batch("UPSERT", record)
        try:
            response = self.client.change_resource_record_sets(
                HostedZoneId=record.zone_id,
                ChangeBatch=change_batch,
            )
            change_info = response.get("ChangeInfo", {})
            return DnsChangeResult(
                success=True,
                record=record,
                operation="upsert",
                change_id=change_info.get("Id"),
                provider_response=change_info,
            )
        except Exception as e:
            logger.error(f"Route53 upsert failed for {record.name}: {e}")
            return DnsChangeResult(
                success=False, record=record, operation="upsert", error=str(e)
            )

    def delete_record(self, record: DnsRecord) -> DnsChangeResult:
        """Delete a DNS record from Route 53."""
        if not record.zone_id:
            return DnsChangeResult(
                success=False,
                record=record,
                operation="delete",
                error="zone_id is required",
            )

        change_batch = self._build_change_batch("DELETE", record)
        try:
            response = self.client.change_resource_record_sets(
                HostedZoneId=record.zone_id,
                ChangeBatch=change_batch,
            )
            change_info = response.get("ChangeInfo", {})
            return DnsChangeResult(
                success=True,
                record=record,
                operation="delete",
                change_id=change_info.get("Id"),
                provider_response=change_info,
            )
        except Exception as e:
            logger.error(f"Route53 delete failed for {record.name}: {e}")
            return DnsChangeResult(
                success=False, record=record, operation="delete", error=str(e)
            )

    def list_records(self, zone_id: str, record_type: Optional[RecordType] = None) -> List[DnsRecord]:
        """List all records in a hosted zone, optionally filtered by type."""
        records: List[DnsRecord] = []
        try:
            paginator = self.client.get_paginator("list_resource_record_sets")
            kwargs: Dict[str, Any] = {"HostedZoneId": zone_id}
            for page in paginator.paginate(**kwargs):
                for rrs in page.get("ResourceRecordSets", []):
                    try:
                        rt = RecordType(rrs["Type"])
                    except ValueError:
                        continue
                    if record_type and rt != record_type:
                        continue
                    values = [r["Value"] for r in rrs.get("ResourceRecords", [])]
                    records.append(
                        DnsRecord(
                            name=rrs["Name"].rstrip("."),
                            record_type=rt,
                            values=values,
                            ttl=rrs.get("TTL", 300),
                            zone_id=zone_id,
                            provider=DnsProvider.ROUTE53,
                        )
                    )
        except Exception as e:
            logger.error(f"Failed to list Route53 records for zone {zone_id}: {e}")
        return records

    def get_zone_id_by_name(self, zone_name: str) -> Optional[str]:
        """Look up a hosted zone ID by its domain name."""
        try:
            response = self.client.list_hosted_zones_by_name(DNSName=zone_name)
            zones = response.get("HostedZones", [])
            for zone in zones:
                if zone["Name"].rstrip(".") == zone_name.rstrip("."):
                    # Extract just the ID portion
                    return zone["Id"].split("/")[-1]
            return None
        except Exception as e:
            logger.error(f"Failed to look up zone {zone_name}: {e}")
            return None

    def wait_for_change(self, change_id: str, max_wait_seconds: int = 60) -> bool:
        """Poll until a change batch reaches INSYNC status."""
        import time
        deadline = time.time() + max_wait_seconds
        while time.time() < deadline:
            try:
                response = self.client.get_change(Id=change_id)
                status = response.get("ChangeInfo", {}).get("Status", "")
                if status == "INSYNC":
                    return True
                time.sleep(5)
            except Exception as e:
                logger.warning(f"Change status check failed: {e}")
                break
        return False

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _build_change_batch(self, action: str, record: DnsRecord) -> Dict[str, Any]:
        return {
            "Comment": record.comment or f"{action} {record.name} {record.record_type.value}",
            "Changes": [
                {
                    "Action": action,
                    "ResourceRecordSet": {
                        "Name": record.fqdn,
                        "Type": record.record_type.value,
                        "TTL": record.ttl,
                        "ResourceRecords": [{"Value": v} for v in record.values],
                    },
                }
            ],
        }


class AzureDnsManager:
    """
    Manages Azure DNS zones and record sets.
    Supports public and private DNS zones via azure-mgmt-dns.
    """

    def __init__(
        self,
        subscription_id: str = "",
        resource_group: str = "",
        dns_client=None,
    ):
        self.subscription_id = subscription_id
        self.resource_group = resource_group
        self._client = dns_client

    @property
    def client(self):
        if self._client is None:
            from azure.mgmt.dns import DnsManagementClient
            from azure.identity import DefaultAzureCredential
            credential = DefaultAzureCredential()
            self._client = DnsManagementClient(credential, self.subscription_id)
        return self._client

    def upsert_record(self, record: DnsRecord, zone_name: str) -> DnsChangeResult:
        """Create or update a record set in an Azure DNS zone."""
        try:
            record_set_params = self._build_record_set(record)
            response = self.client.record_sets.create_or_update(
                resource_group_name=self.resource_group,
                zone_name=zone_name,
                relative_record_set_name=record.name,
                record_type=record.record_type.value,
                parameters=record_set_params,
            )
            return DnsChangeResult(
                success=True,
                record=record,
                operation="upsert",
                change_id=response.id,
                provider_response={"id": response.id, "etag": response.etag},
            )
        except Exception as e:
            logger.error(f"Azure DNS upsert failed for {record.name}: {e}")
            return DnsChangeResult(
                success=False, record=record, operation="upsert", error=str(e)
            )

    def delete_record(self, record: DnsRecord, zone_name: str) -> DnsChangeResult:
        """Delete a record set from an Azure DNS zone."""
        try:
            self.client.record_sets.delete(
                resource_group_name=self.resource_group,
                zone_name=zone_name,
                relative_record_set_name=record.name,
                record_type=record.record_type.value,
            )
            return DnsChangeResult(
                success=True, record=record, operation="delete"
            )
        except Exception as e:
            logger.error(f"Azure DNS delete failed for {record.name}: {e}")
            return DnsChangeResult(
                success=False, record=record, operation="delete", error=str(e)
            )

    def list_records(self, zone_name: str, record_type: Optional[RecordType] = None) -> List[DnsRecord]:
        """List all record sets in an Azure DNS zone."""
        records: List[DnsRecord] = []
        try:
            record_sets = self.client.record_sets.list_by_dns_zone(
                resource_group_name=self.resource_group,
                zone_name=zone_name,
            )
            for rs in record_sets:
                try:
                    rt = RecordType(rs.type.split("/")[-1])
                except ValueError:
                    continue
                if record_type and rt != record_type:
                    continue
                values = self._extract_values(rs, rt)
                records.append(
                    DnsRecord(
                        name=rs.name,
                        record_type=rt,
                        values=values,
                        ttl=rs.ttl or 300,
                        zone_id=zone_name,
                        provider=DnsProvider.AZURE_DNS,
                    )
                )
        except Exception as e:
            logger.error(f"Failed to list Azure DNS records for zone {zone_name}: {e}")
        return records

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _build_record_set(self, record: DnsRecord) -> Dict[str, Any]:
        """Build Azure DNS RecordSet parameters dict."""
        params: Dict[str, Any] = {"ttl": record.ttl}
        if record.record_type == RecordType.A:
            params["a_records"] = [{"ipv4_address": v} for v in record.values]
        elif record.record_type == RecordType.CNAME:
            params["cname_record"] = {"cname": record.values[0]}
        elif record.record_type == RecordType.TXT:
            params["txt_records"] = [{"value": [v]} for v in record.values]
        elif record.record_type == RecordType.MX:
            params["mx_records"] = [
                {"preference": 10, "exchange": v} for v in record.values
            ]
        return params

    def _extract_values(self, record_set: Any, record_type: RecordType) -> List[str]:
        """Extract string values from an Azure record set object."""
        if record_type == RecordType.A and record_set.a_records:
            return [r.ipv4_address for r in record_set.a_records]
        if record_type == RecordType.CNAME and record_set.cname_record:
            return [record_set.cname_record.cname]
        if record_type == RecordType.TXT and record_set.txt_records:
            return [" ".join(r.value) for r in record_set.txt_records]
        return []


class HybridDnsManager:
    """
    Unified manager for both Route 53 and Azure DNS.
    Enables cross-cloud DNS synchronisation and CI/CD-driven record updates.
    """

    def __init__(
        self,
        route53: Optional[Route53Manager] = None,
        azure_dns: Optional[AzureDnsManager] = None,
    ):
        self.route53 = route53 or Route53Manager()
        self.azure_dns = azure_dns or AzureDnsManager()

    def upsert(self, record: DnsRecord, **kwargs) -> DnsChangeResult:
        """Route upsert to the correct provider based on record.provider."""
        if record.provider == DnsProvider.ROUTE53:
            return self.route53.upsert_record(record)
        elif record.provider == DnsProvider.AZURE_DNS:
            zone_name = kwargs.get("zone_name", record.zone_id)
            return self.azure_dns.upsert_record(record, zone_name)
        return DnsChangeResult(
            success=False,
            record=record,
            operation="upsert",
            error=f"Unknown provider: {record.provider}",
        )

    def delete(self, record: DnsRecord, **kwargs) -> DnsChangeResult:
        """Route delete to the correct provider based on record.provider."""
        if record.provider == DnsProvider.ROUTE53:
            return self.route53.delete_record(record)
        elif record.provider == DnsProvider.AZURE_DNS:
            zone_name = kwargs.get("zone_name", record.zone_id)
            return self.azure_dns.delete_record(record, zone_name)
        return DnsChangeResult(
            success=False,
            record=record,
            operation="delete",
            error=f"Unknown provider: {record.provider}",
        )

    def sync_record_to_both_clouds(
        self,
        name: str,
        record_type: RecordType,
        values: List[str],
        route53_zone_id: str,
        azure_zone_name: str,
        ttl: int = 300,
    ) -> Dict[str, DnsChangeResult]:
        """
        Synchronise a record to both Route 53 and Azure DNS.
        Returns results keyed by provider name.
        """
        r53_record = DnsRecord(
            name=name,
            record_type=record_type,
            values=values,
            ttl=ttl,
            zone_id=route53_zone_id,
            provider=DnsProvider.ROUTE53,
            comment=f"Synced by HybridDnsManager",
        )
        azure_record = DnsRecord(
            name=name,
            record_type=record_type,
            values=values,
            ttl=ttl,
            zone_id=azure_zone_name,
            provider=DnsProvider.AZURE_DNS,
        )
        return {
            "route53": self.route53.upsert_record(r53_record),
            "azure_dns": self.azure_dns.upsert_record(azure_record, azure_zone_name),
        }
