##############################################################################
# AWS Transit Gateway — Hub-Spoke Topology
# POC: hybrid-cloud-network-poc
# Engineer: Mourya Padmanabhuni
##############################################################################

terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

variable "aws_region" {
  description = "AWS region"
  default     = "eu-west-2"
}

variable "environment" {
  description = "Environment name"
  default     = "poc"
}

variable "on_premises_cidr" {
  description = "On-premises network CIDR for VPN routing"
  default     = "10.0.0.0/8"
}

provider "aws" {
  region = var.aws_region
}

##############################################################################
# Transit Gateway
##############################################################################

resource "aws_ec2_transit_gateway" "main" {
  description                     = "RWS Hub Transit Gateway — ${var.environment}"
  amazon_side_asn                 = 64512
  auto_accept_shared_attachments  = "disable"
  default_route_table_association = "disable"
  default_route_table_propagation = "disable"
  dns_support                     = "enable"
  vpn_ecmp_support                = "enable"

  tags = {
    Name        = "tgw-rws-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
    Project     = "hybrid-cloud-network-poc"
  }
}

##############################################################################
# VPCs — App, Data, Shared Services
##############################################################################

resource "aws_vpc" "app" {
  cidr_block           = "10.10.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name        = "vpc-app-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "aws_vpc" "data" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name        = "vpc-data-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "aws_vpc" "shared" {
  cidr_block           = "10.30.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name        = "vpc-shared-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

##############################################################################
# Subnets
##############################################################################

resource "aws_subnet" "app_private_a" {
  vpc_id            = aws_vpc.app.id
  cidr_block        = "10.10.1.0/24"
  availability_zone = "${var.aws_region}a"

  tags = { Name = "subnet-app-private-a", Environment = var.environment }
}

resource "aws_subnet" "app_private_b" {
  vpc_id            = aws_vpc.app.id
  cidr_block        = "10.10.2.0/24"
  availability_zone = "${var.aws_region}b"

  tags = { Name = "subnet-app-private-b", Environment = var.environment }
}

resource "aws_subnet" "data_private_a" {
  vpc_id            = aws_vpc.data.id
  cidr_block        = "10.20.1.0/24"
  availability_zone = "${var.aws_region}a"

  tags = { Name = "subnet-data-private-a", Environment = var.environment }
}

resource "aws_subnet" "shared_private_a" {
  vpc_id            = aws_vpc.shared.id
  cidr_block        = "10.30.1.0/24"
  availability_zone = "${var.aws_region}a"

  tags = { Name = "subnet-shared-private-a", Environment = var.environment }
}

##############################################################################
# Transit Gateway Route Tables
##############################################################################

resource "aws_ec2_transit_gateway_route_table" "spokes" {
  transit_gateway_id = aws_ec2_transit_gateway.main.id

  tags = {
    Name      = "tgw-rt-spokes-${var.environment}"
    ManagedBy = "terraform"
  }
}

resource "aws_ec2_transit_gateway_route_table" "vpn" {
  transit_gateway_id = aws_ec2_transit_gateway.main.id

  tags = {
    Name      = "tgw-rt-vpn-${var.environment}"
    ManagedBy = "terraform"
  }
}

##############################################################################
# Transit Gateway VPC Attachments
##############################################################################

resource "aws_ec2_transit_gateway_vpc_attachment" "app" {
  transit_gateway_id = aws_ec2_transit_gateway.main.id
  vpc_id             = aws_vpc.app.id
  subnet_ids         = [aws_subnet.app_private_a.id, aws_subnet.app_private_b.id]

  transit_gateway_default_route_table_association = false
  transit_gateway_default_route_table_propagation = false

  tags = {
    Name        = "tgw-att-app-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "aws_ec2_transit_gateway_vpc_attachment" "data" {
  transit_gateway_id = aws_ec2_transit_gateway.main.id
  vpc_id             = aws_vpc.data.id
  subnet_ids         = [aws_subnet.data_private_a.id]

  transit_gateway_default_route_table_association = false
  transit_gateway_default_route_table_propagation = false

  tags = {
    Name        = "tgw-att-data-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "aws_ec2_transit_gateway_vpc_attachment" "shared" {
  transit_gateway_id = aws_ec2_transit_gateway.main.id
  vpc_id             = aws_vpc.shared.id
  subnet_ids         = [aws_subnet.shared_private_a.id]

  transit_gateway_default_route_table_association = false
  transit_gateway_default_route_table_propagation = false

  tags = {
    Name        = "tgw-att-shared-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

##############################################################################
# Route Table Associations — Spokes
##############################################################################

resource "aws_ec2_transit_gateway_route_table_association" "app" {
  transit_gateway_attachment_id  = aws_ec2_transit_gateway_vpc_attachment.app.id
  transit_gateway_route_table_id = aws_ec2_transit_gateway_route_table.spokes.id
}

resource "aws_ec2_transit_gateway_route_table_association" "data" {
  transit_gateway_attachment_id  = aws_ec2_transit_gateway_vpc_attachment.data.id
  transit_gateway_route_table_id = aws_ec2_transit_gateway_route_table.spokes.id
}

resource "aws_ec2_transit_gateway_route_table_association" "shared" {
  transit_gateway_attachment_id  = aws_ec2_transit_gateway_vpc_attachment.shared.id
  transit_gateway_route_table_id = aws_ec2_transit_gateway_route_table.spokes.id
}

##############################################################################
# Propagations — VPCs propagate routes into spokes route table
##############################################################################

resource "aws_ec2_transit_gateway_route_table_propagation" "app_to_spokes" {
  transit_gateway_attachment_id  = aws_ec2_transit_gateway_vpc_attachment.app.id
  transit_gateway_route_table_id = aws_ec2_transit_gateway_route_table.spokes.id
}

resource "aws_ec2_transit_gateway_route_table_propagation" "data_to_spokes" {
  transit_gateway_attachment_id  = aws_ec2_transit_gateway_vpc_attachment.data.id
  transit_gateway_route_table_id = aws_ec2_transit_gateway_route_table.spokes.id
}

resource "aws_ec2_transit_gateway_route_table_propagation" "shared_to_spokes" {
  transit_gateway_attachment_id  = aws_ec2_transit_gateway_vpc_attachment.shared.id
  transit_gateway_route_table_id = aws_ec2_transit_gateway_route_table.spokes.id
}

##############################################################################
# Static routes — on-premises via VPN route table
##############################################################################

resource "aws_ec2_transit_gateway_route" "on_premises_default" {
  destination_cidr_block         = var.on_premises_cidr
  transit_gateway_route_table_id = aws_ec2_transit_gateway_route_table.spokes.id
  blackhole                      = false

  # Note: In production, this would reference a VPN attachment ID
  # Left as a placeholder — requires a VPN attachment to reference
  lifecycle {
    ignore_changes = all
  }
}

##############################################################################
# Security Groups
##############################################################################

resource "aws_security_group" "app_internal" {
  name        = "sg-app-internal-${var.environment}"
  description = "Internal traffic for app VPC"
  vpc_id      = aws_vpc.app.id

  ingress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["10.0.0.0/8"]
    description = "Allow all internal RFC1918"
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound"
  }

  tags = {
    Name        = "sg-app-internal-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

resource "aws_security_group" "data_internal" {
  name        = "sg-data-internal-${var.environment}"
  description = "Internal traffic for data VPC"
  vpc_id      = aws_vpc.data.id

  ingress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["10.0.0.0/8"]
    description = "Allow all internal RFC1918"
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound"
  }

  tags = {
    Name        = "sg-data-internal-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

##############################################################################
# Route 53 Private Hosted Zone
##############################################################################

resource "aws_route53_zone" "private" {
  name = "rws-internal.${var.environment}.local"

  vpc {
    vpc_id = aws_vpc.app.id
  }

  vpc {
    vpc_id = aws_vpc.shared.id
  }

  tags = {
    Name        = "rws-internal-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

##############################################################################
# Outputs
##############################################################################

output "transit_gateway_id" {
  description = "Transit Gateway ID"
  value       = aws_ec2_transit_gateway.main.id
}

output "transit_gateway_arn" {
  description = "Transit Gateway ARN"
  value       = aws_ec2_transit_gateway.main.arn
}

output "vpc_app_id" {
  description = "App VPC ID"
  value       = aws_vpc.app.id
}

output "vpc_data_id" {
  description = "Data VPC ID"
  value       = aws_vpc.data.id
}

output "vpc_shared_id" {
  description = "Shared Services VPC ID"
  value       = aws_vpc.shared.id
}

output "route53_zone_id" {
  description = "Private Route 53 hosted zone ID"
  value       = aws_route53_zone.private.zone_id
}
