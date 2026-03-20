"""
Tests for DNS Automation — hybrid-cloud-network-poc
14 tests covering Route53Manager, AzureDnsManager, and HybridDnsManager.
"""

import pytest
from unittest.mock import MagicMock, patch, call

from src.dns_automation import (
    DnsRecord,
    DnsChangeResult,
    RecordType,
    DnsProvider,
    Route53Manager,
    AzureDnsManager,
    HybridDnsManager,
)


# ── Fixtures ─────────────────────────────────────────────────────────────────

def make_a_record(name: str = "app.example.com", zone_id: str = "Z1234", provider: DnsProvider = DnsProvider.ROUTE53) -> DnsRecord:
    return DnsRecord(
        name=name,
        record_type=RecordType.A,
        values=["10.10.1.5"],
        ttl=60,
        zone_id=zone_id,
        provider=provider,
    )


def make_r53_mock_success(change_id: str = "/change/C123") -> MagicMock:
    mock = MagicMock()
    mock.change_resource_record_sets.return_value = {
        "ChangeInfo": {"Id": change_id, "Status": "PENDING"}
    }
    return mock


# ── DnsRecord validation ──────────────────────────────────────────────────────

class TestDnsRecord:
    def test_valid_record_creation(self):
        r = make_a_record()
        assert r.name == "app.example.com"
        assert r.record_type == RecordType.A
        assert r.values == ["10.10.1.5"]

    def test_fqdn_adds_trailing_dot(self):
        r = make_a_record(name="app.example.com")
        assert r.fqdn == "app.example.com."

    def test_fqdn_doesnt_double_dot(self):
        r = DnsRecord(name="app.example.com.", record_type=RecordType.A, values=["1.2.3.4"])
        assert r.fqdn == "app.example.com."

    def test_empty_name_raises_value_error(self):
        with pytest.raises(ValueError, match="name cannot be empty"):
            DnsRecord(name="", record_type=RecordType.A, values=["1.2.3.4"])

    def test_empty_values_raises_value_error(self):
        with pytest.raises(ValueError, match="at least one value"):
            DnsRecord(name="app.example.com", record_type=RecordType.A, values=[])

    def test_negative_ttl_raises_value_error(self):
        with pytest.raises(ValueError, match="TTL must be non-negative"):
            DnsRecord(name="app.example.com", record_type=RecordType.A, values=["1.2.3.4"], ttl=-1)


# ── Route53Manager ────────────────────────────────────────────────────────────

class TestRoute53Manager:
    def test_upsert_record_success(self):
        mock_client = make_r53_mock_success()
        mgr = Route53Manager(boto3_client=mock_client)
        record = make_a_record()
        result = mgr.upsert_record(record)
        assert result.success is True
        assert result.change_id == "/change/C123"
        assert result.operation == "upsert"

    def test_upsert_fails_without_zone_id(self):
        mgr = Route53Manager(boto3_client=MagicMock())
        record = DnsRecord(name="app.example.com", record_type=RecordType.A, values=["1.2.3.4"])
        result = mgr.upsert_record(record)
        assert result.success is False
        assert "zone_id" in result.error

    def test_delete_record_success(self):
        mock_client = make_r53_mock_success("/change/D456")
        mgr = Route53Manager(boto3_client=mock_client)
        record = make_a_record()
        result = mgr.delete_record(record)
        assert result.success is True
        assert result.operation == "delete"

    def test_upsert_handles_api_exception(self):
        mock_client = MagicMock()
        mock_client.change_resource_record_sets.side_effect = Exception("Throttled")
        mgr = Route53Manager(boto3_client=mock_client)
        result = mgr.upsert_record(make_a_record())
        assert result.success is False
        assert "Throttled" in result.error

    def test_get_zone_id_by_name_returns_id(self):
        mock_client = MagicMock()
        mock_client.list_hosted_zones_by_name.return_value = {
            "HostedZones": [{"Id": "/hostedzone/Z9999", "Name": "example.com."}]
        }
        mgr = Route53Manager(boto3_client=mock_client)
        zone_id = mgr.get_zone_id_by_name("example.com")
        assert zone_id == "Z9999"

    def test_get_zone_id_returns_none_when_not_found(self):
        mock_client = MagicMock()
        mock_client.list_hosted_zones_by_name.return_value = {"HostedZones": []}
        mgr = Route53Manager(boto3_client=mock_client)
        result = mgr.get_zone_id_by_name("nonexistent.com")
        assert result is None


# ── HybridDnsManager ─────────────────────────────────────────────────────────

class TestHybridDnsManager:
    def test_upsert_routes_to_route53(self):
        mock_r53 = MagicMock()
        mock_r53.upsert_record.return_value = DnsChangeResult(
            success=True, record=make_a_record(), operation="upsert", change_id="C1"
        )
        mgr = HybridDnsManager(route53=mock_r53)
        result = mgr.upsert(make_a_record(provider=DnsProvider.ROUTE53))
        mock_r53.upsert_record.assert_called_once()
        assert result.success is True

    def test_upsert_routes_to_azure(self):
        mock_azure = MagicMock()
        mock_azure.upsert_record.return_value = DnsChangeResult(
            success=True,
            record=make_a_record(provider=DnsProvider.AZURE_DNS),
            operation="upsert",
        )
        mgr = HybridDnsManager(azure_dns=mock_azure)
        result = mgr.upsert(make_a_record(provider=DnsProvider.AZURE_DNS), zone_name="example.com")
        mock_azure.upsert_record.assert_called_once()
        assert result.success is True

    def test_sync_record_to_both_clouds(self):
        mock_r53 = MagicMock()
        mock_r53.upsert_record.return_value = DnsChangeResult(
            success=True, record=make_a_record(), operation="upsert"
        )
        mock_azure = MagicMock()
        mock_azure.upsert_record.return_value = DnsChangeResult(
            success=True, record=make_a_record(), operation="upsert"
        )
        mgr = HybridDnsManager(route53=mock_r53, azure_dns=mock_azure)
        results = mgr.sync_record_to_both_clouds(
            name="app.example.com",
            record_type=RecordType.A,
            values=["10.10.1.5"],
            route53_zone_id="Z1234",
            azure_zone_name="example.com",
        )
        assert "route53" in results
        assert "azure_dns" in results
        assert results["route53"].success is True
        assert results["azure_dns"].success is True
