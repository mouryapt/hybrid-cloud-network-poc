# hybrid-cloud-network-poc

**Proof of Concept: Hybrid Cloud Network Engineering**
Built for RWS Group Senior Cloud Network Engineer application.

## Overview

This POC demonstrates enterprise-grade hybrid cloud networking across AWS and Azure:

- **AWS Transit Gateway** hub-spoke topology connecting multiple VPCs and on-premises sites
- **Azure VNET** peering and ExpressRoute gateway provisioning
- **Python VPN Manager** for tunnel health monitoring and automated failover
- **DNS Automation** for Route 53 and Azure DNS lifecycle management
- **28+ pytest tests** covering all components

## Architecture

```
On-Premises Site(s)
       │
       │  Site-to-Site VPN / BGP
       │
┌──────▼──────────────────────────┐
│    AWS Transit Gateway           │
│    (Hub)                         │
│                                  │
│  ┌──────────┐  ┌──────────┐     │
│  │  VPC-A   │  │  VPC-B   │     │
│  │ (App)    │  │ (Data)   │     │
│  └──────────┘  └──────────┘     │
└─────────────────────────────────┘
       │
       │  VPN / ExpressRoute
       │
┌──────▼──────────────────────────┐
│    Azure Virtual WAN / VNET      │
│                                  │
│  ┌──────────┐  ┌──────────┐     │
│  │  VNET-1  │  │  VNET-2  │     │
│  │ (Prod)   │  │ (Dev)    │     │
│  └──────────┘  └──────────┘     │
└─────────────────────────────────┘
```

## Components

| Component | Description |
|-----------|-------------|
| `terraform/transit_gateway.tf` | AWS Transit Gateway + VPC attachments + route tables |
| `terraform/azure_vnet.tf` | Azure VNET + peering + ExpressRoute gateway |
| `src/vpn_manager.py` | VPN tunnel health monitoring and automated failover |
| `src/dns_automation.py` | DNS record lifecycle for Route 53 + Azure DNS |
| `tests/test_vpn_manager.py` | 14 tests for VPN manager |
| `tests/test_dns_automation.py` | 14 tests for DNS automation |

## Setup

```bash
pip install -r requirements.txt
```

## Running Tests

```bash
pytest tests/ -v
```

## Terraform Usage

```bash
cd terraform
terraform init
terraform plan -var="aws_account_id=<account>" -var="subscription_id=<sub>"
terraform apply
```

## Key Capabilities Demonstrated

1. **Transit Gateway Hub-Spoke**: Multi-VPC and VPN attachment management
2. **Azure VNET Peering**: Cross-VNET routing with ExpressRoute gateway
3. **VPN Health Monitoring**: Tunnel status checks with BGP session validation
4. **Automated Failover**: VPN tunnel failover with notification hooks
5. **DNS Lifecycle Management**: Upsert/delete for Route 53 and Azure DNS
6. **CI/CD Integration**: Network changes validated in GitHub Actions pipeline

## Author

Mourya Padmanabhuni — [GitHub](https://github.com/mouryapt) | [LinkedIn](https://www.linkedin.com/in/mourya-padmanabhuni/)
