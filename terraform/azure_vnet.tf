##############################################################################
# Azure VNET — Peering + ExpressRoute Gateway
# POC: hybrid-cloud-network-poc
# Engineer: Mourya Padmanabhuni
##############################################################################

terraform {
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 3.0"
    }
  }
}

variable "subscription_id" {
  description = "Azure subscription ID"
  type        = string
  default     = ""
}

variable "azure_location" {
  description = "Azure region"
  default     = "uksouth"
}

variable "resource_group_name" {
  description = "Resource group for network resources"
  default     = "rg-network-poc"
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

##############################################################################
# Resource Group
##############################################################################

resource "azurerm_resource_group" "network" {
  name     = var.resource_group_name
  location = var.azure_location

  tags = {
    Environment = var.environment
    ManagedBy   = "terraform"
    Project     = "hybrid-cloud-network-poc"
  }
}

##############################################################################
# Hub VNET — Production
##############################################################################

resource "azurerm_virtual_network" "hub" {
  name                = "vnet-hub-${var.environment}"
  location            = azurerm_resource_group.network.location
  resource_group_name = azurerm_resource_group.network.name
  address_space       = ["172.16.0.0/16"]

  tags = {
    Name        = "vnet-hub-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "azurerm_subnet" "hub_gateway" {
  name                 = "GatewaySubnet"
  resource_group_name  = azurerm_resource_group.network.name
  virtual_network_name = azurerm_virtual_network.hub.name
  address_prefixes     = ["172.16.0.0/27"]
}

resource "azurerm_subnet" "hub_firewall" {
  name                 = "AzureFirewallSubnet"
  resource_group_name  = azurerm_resource_group.network.name
  virtual_network_name = azurerm_virtual_network.hub.name
  address_prefixes     = ["172.16.1.0/26"]
}

resource "azurerm_subnet" "hub_management" {
  name                 = "snet-management"
  resource_group_name  = azurerm_resource_group.network.name
  virtual_network_name = azurerm_virtual_network.hub.name
  address_prefixes     = ["172.16.2.0/24"]
}

##############################################################################
# Spoke VNETs
##############################################################################

resource "azurerm_virtual_network" "spoke_prod" {
  name                = "vnet-spoke-prod-${var.environment}"
  location            = azurerm_resource_group.network.location
  resource_group_name = azurerm_resource_group.network.name
  address_space       = ["172.17.0.0/16"]

  tags = {
    Name        = "vnet-spoke-prod-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "azurerm_virtual_network" "spoke_dev" {
  name                = "vnet-spoke-dev-${var.environment}"
  location            = azurerm_resource_group.network.location
  resource_group_name = azurerm_resource_group.network.name
  address_space       = ["172.18.0.0/16"]

  tags = {
    Name        = "vnet-spoke-dev-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "azurerm_subnet" "spoke_prod_app" {
  name                 = "snet-app"
  resource_group_name  = azurerm_resource_group.network.name
  virtual_network_name = azurerm_virtual_network.spoke_prod.name
  address_prefixes     = ["172.17.1.0/24"]
}

resource "azurerm_subnet" "spoke_dev_app" {
  name                 = "snet-app"
  resource_group_name  = azurerm_resource_group.network.name
  virtual_network_name = azurerm_virtual_network.spoke_dev.name
  address_prefixes     = ["172.18.1.0/24"]
}

##############################################################################
# VNET Peering — Hub to Spokes
##############################################################################

resource "azurerm_virtual_network_peering" "hub_to_prod" {
  name                         = "peer-hub-to-prod"
  resource_group_name          = azurerm_resource_group.network.name
  virtual_network_name         = azurerm_virtual_network.hub.name
  remote_virtual_network_id    = azurerm_virtual_network.spoke_prod.id
  allow_virtual_network_access = true
  allow_forwarded_traffic      = true
  allow_gateway_transit        = true
  use_remote_gateways          = false
}

resource "azurerm_virtual_network_peering" "prod_to_hub" {
  name                         = "peer-prod-to-hub"
  resource_group_name          = azurerm_resource_group.network.name
  virtual_network_name         = azurerm_virtual_network.spoke_prod.name
  remote_virtual_network_id    = azurerm_virtual_network.hub.id
  allow_virtual_network_access = true
  allow_forwarded_traffic      = true
  allow_gateway_transit        = false
  use_remote_gateways          = true

  depends_on = [azurerm_virtual_network_gateway.expressroute]
}

resource "azurerm_virtual_network_peering" "hub_to_dev" {
  name                         = "peer-hub-to-dev"
  resource_group_name          = azurerm_resource_group.network.name
  virtual_network_name         = azurerm_virtual_network.hub.name
  remote_virtual_network_id    = azurerm_virtual_network.spoke_dev.id
  allow_virtual_network_access = true
  allow_forwarded_traffic      = true
  allow_gateway_transit        = true
  use_remote_gateways          = false
}

resource "azurerm_virtual_network_peering" "dev_to_hub" {
  name                         = "peer-dev-to-hub"
  resource_group_name          = azurerm_resource_group.network.name
  virtual_network_name         = azurerm_virtual_network.spoke_dev.name
  remote_virtual_network_id    = azurerm_virtual_network.hub.id
  allow_virtual_network_access = true
  allow_forwarded_traffic      = true
  allow_gateway_transit        = false
  use_remote_gateways          = true

  depends_on = [azurerm_virtual_network_gateway.expressroute]
}

##############################################################################
# ExpressRoute Gateway
##############################################################################

resource "azurerm_public_ip" "expressroute_gw" {
  name                = "pip-ergw-${var.environment}"
  location            = azurerm_resource_group.network.location
  resource_group_name = azurerm_resource_group.network.name
  allocation_method   = "Dynamic"
  sku                 = "Basic"

  tags = {
    Name        = "pip-ergw-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "azurerm_virtual_network_gateway" "expressroute" {
  name                = "ergw-hub-${var.environment}"
  location            = azurerm_resource_group.network.location
  resource_group_name = azurerm_resource_group.network.name
  type                = "ExpressRoute"
  sku                 = "Standard"

  ip_configuration {
    name                          = "ergw-ipconfig"
    public_ip_address_id          = azurerm_public_ip.expressroute_gw.id
    private_ip_address_allocation = "Dynamic"
    subnet_id                     = azurerm_subnet.hub_gateway.id
  }

  tags = {
    Name        = "ergw-hub-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

##############################################################################
# Network Security Groups
##############################################################################

resource "azurerm_network_security_group" "prod_app" {
  name                = "nsg-prod-app-${var.environment}"
  location            = azurerm_resource_group.network.location
  resource_group_name = azurerm_resource_group.network.name

  security_rule {
    name                       = "AllowInternalRFC1918"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "10.0.0.0/8"
    destination_address_prefix = "*"
  }

  security_rule {
    name                       = "AllowAzureVNET"
    priority                   = 110
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "172.16.0.0/12"
    destination_address_prefix = "*"
  }

  security_rule {
    name                       = "DenyAllInbound"
    priority                   = 4096
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }

  tags = {
    Name        = "nsg-prod-app-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "azurerm_subnet_network_security_group_association" "prod_app" {
  subnet_id                 = azurerm_subnet.spoke_prod_app.id
  network_security_group_id = azurerm_network_security_group.prod_app.id
}

##############################################################################
# Azure Private DNS Zone
##############################################################################

resource "azurerm_private_dns_zone" "internal" {
  name                = "rws-internal.${var.environment}.local"
  resource_group_name = azurerm_resource_group.network.name

  tags = {
    Name        = "pdns-rws-internal-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "azurerm_private_dns_zone_virtual_network_link" "hub" {
  name                  = "link-hub-${var.environment}"
  resource_group_name   = azurerm_resource_group.network.name
  private_dns_zone_name = azurerm_private_dns_zone.internal.name
  virtual_network_id    = azurerm_virtual_network.hub.id
  registration_enabled  = true

  tags = {
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "azurerm_private_dns_zone_virtual_network_link" "prod" {
  name                  = "link-prod-${var.environment}"
  resource_group_name   = azurerm_resource_group.network.name
  private_dns_zone_name = azurerm_private_dns_zone.internal.name
  virtual_network_id    = azurerm_virtual_network.spoke_prod.id
  registration_enabled  = false

  tags = {
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

##############################################################################
# Outputs
##############################################################################

output "hub_vnet_id" {
  description = "Hub VNET ID"
  value       = azurerm_virtual_network.hub.id
}

output "spoke_prod_vnet_id" {
  description = "Production spoke VNET ID"
  value       = azurerm_virtual_network.spoke_prod.id
}

output "spoke_dev_vnet_id" {
  description = "Development spoke VNET ID"
  value       = azurerm_virtual_network.spoke_dev.id
}

output "expressroute_gateway_id" {
  description = "ExpressRoute Gateway ID"
  value       = azurerm_virtual_network_gateway.expressroute.id
}

output "private_dns_zone_id" {
  description = "Azure Private DNS Zone ID"
  value       = azurerm_private_dns_zone.internal.id
}
