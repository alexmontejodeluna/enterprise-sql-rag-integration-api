"""Deterministic SQLite B2B ERP/Operations Database & Role-Based Access Control Matrix."""

from __future__ import annotations

import sqlite3
from pathlib import Path

VALID_ROLES = ("support", "operations", "finance", "admin")

# Explicit table-level RBAC allowlist per role
ROLE_TABLE_ALLOWLIST: dict[str, set[str]] = {
    "support": {"support_tickets", "orders", "customers"},
    "operations": {"orders", "inventory_items", "support_tickets", "customers"},
    "finance": {"invoices", "orders", "customers", "inventory_items"},
    "admin": {"customers", "orders", "invoices", "inventory_items", "support_tickets"},
}

# Restricted sensitive columns on partially-shared tables (`customers`)
RESTRICTED_CUSTOMER_COLUMNS = {"credit_limit_eur", "billing_iban_masked", "payment_terms_days"}
ROLE_ALLOWED_CUSTOMER_COLUMNS: dict[str, set[str]] = {
    "support": {"customer_id", "company_name", "tier", "region"},
    "operations": {"customer_id", "company_name", "tier", "region"},
    "finance": {"customer_id", "company_name", "tier", "region", "credit_limit_eur", "billing_iban_masked", "payment_terms_days"},
    "admin": {"customer_id", "company_name", "tier", "region", "credit_limit_eur", "billing_iban_masked", "payment_terms_days"},
}

ALL_TABLES = {"customers", "orders", "invoices", "inventory_items", "support_tickets"}


def init_erp_database(db_path: str | Path = ":memory:") -> sqlite3.Connection:
    """Create and populate a synthetic 5-table B2B ERP/Operations SQLite database."""
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE customers (
            customer_id TEXT PRIMARY KEY,
            company_name TEXT NOT NULL,
            tier TEXT NOT NULL,
            region TEXT NOT NULL,
            credit_limit_eur REAL NOT NULL,
            billing_iban_masked TEXT NOT NULL,
            payment_terms_days INTEGER NOT NULL
        );

        CREATE TABLE orders (
            order_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            sku TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            total_eur REAL NOT NULL,
            status TEXT NOT NULL,
            warehouse TEXT NOT NULL,
            promised_date TEXT NOT NULL,
            FOREIGN KEY(customer_id) REFERENCES customers(customer_id)
        );

        CREATE TABLE invoices (
            invoice_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            amount_eur REAL NOT NULL,
            tax_eur REAL NOT NULL,
            payment_status TEXT NOT NULL,
            due_date TEXT NOT NULL,
            FOREIGN KEY(order_id) REFERENCES orders(order_id)
        );

        CREATE TABLE inventory_items (
            sku TEXT PRIMARY KEY,
            item_name TEXT NOT NULL,
            warehouse TEXT NOT NULL,
            stock_on_hand INTEGER NOT NULL,
            reorder_point INTEGER NOT NULL,
            unit_cost_eur REAL NOT NULL
        );

        CREATE TABLE support_tickets (
            ticket_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            order_id TEXT,
            priority TEXT NOT NULL,
            status TEXT NOT NULL,
            category TEXT NOT NULL,
            sla_hours_remaining INTEGER NOT NULL,
            summary TEXT NOT NULL,
            FOREIGN KEY(customer_id) REFERENCES customers(customer_id)
        );
        """
    )

    customers = [
        ("CUST-101", "Northwind Packaging SL", "Enterprise", "North", 85000.0, "ES91****1332", 60),
        ("CUST-102", "Vega ColdChain SA", "Enterprise", "South", 120000.0, "ES44****8821", 45),
        ("CUST-103", "Delta AgriTech Coop", "MidMarket", "Center", 40000.0, "ES18****4410", 30),
        ("CUST-104", "Solaria Retail Group", "Enterprise", "East", 95000.0, "ES72****9104", 60),
        ("CUST-105", "Alba Components SL", "MidMarket", "North", 30000.0, "ES33****2209", 30),
        ("CUST-106", "Meridian Food Logistics", "SMB", "South", 15000.0, "ES55****7741", 15),
        ("CUST-107", "Orion Precision Labs", "Enterprise", "West", 75000.0, "ES61****5582", 45),
        ("CUST-108", "Boreal Pharma Supply", "MidMarket", "Center", 50000.0, "ES80****3317", 30),
    ]
    cur.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?)", customers)

    inventory = [
        ("SKU-IND-01", "Industrial Thermal Sensor V2", "WH-NORTH", 142, 40, 84.50),
        ("SKU-IND-02", "Cold-Chain Telemetry Gateway", "WH-SOUTH", 18, 25, 210.00),
        ("SKU-PKG-03", "RFID Smart Pallet Label Roll (500u)", "WH-CENTER", 410, 100, 32.00),
        ("SKU-VAL-04", "Stainless Flow Valve DN50", "WH-NORTH", 9, 15, 165.00),
        ("SKU-PWR-05", "Backup Industrial UPS Module 3kVA", "WH-SOUTH", 27, 12, 490.00),
        ("SKU-FIL-06", "HEPA Cleanroom Filter Cartridge", "WH-EAST", 64, 30, 58.00),
        ("SKU-CON-07", "PLC Modbus Interface Cable 5m", "WH-WEST", 5, 20, 29.00),
        ("SKU-BOX-08", "Insulated Returnable Tote 60L", "WH-SOUTH", 230, 60, 44.00),
    ]
    cur.executemany("INSERT INTO inventory_items VALUES (?, ?, ?, ?, ?, ?)", inventory)

    orders = [
        ("ORD-5001", "CUST-101", "SKU-IND-01", 25, 2950.0, "IN_TRANSIT", "WH-NORTH", "2026-12-14"),
        ("ORD-5002", "CUST-102", "SKU-IND-02", 12, 3480.0, "DELAYED", "WH-SOUTH", "2026-12-10"),
        ("ORD-5003", "CUST-103", "SKU-PKG-03", 40, 1920.0, "DELIVERED", "WH-CENTER", "2026-12-05"),
        ("ORD-5004", "CUST-104", "SKU-FIL-06", 30, 2460.0, "PROCESSING", "WH-EAST", "2026-12-16"),
        ("ORD-5005", "CUST-105", "SKU-VAL-04", 8, 1840.0, "DELAYED", "WH-NORTH", "2026-12-09"),
        ("ORD-5006", "CUST-106", "SKU-BOX-08", 50, 3100.0, "DELIVERED", "WH-SOUTH", "2026-12-03"),
        ("ORD-5007", "CUST-107", "SKU-PWR-05", 6, 4140.0, "IN_TRANSIT", "WH-SOUTH", "2026-12-15"),
        ("ORD-5008", "CUST-108", "SKU-CON-07", 15, 675.0, "BACKORDERED", "WH-WEST", "2026-12-18"),
        ("ORD-5009", "CUST-102", "SKU-BOX-08", 80, 4960.0, "PROCESSING", "WH-SOUTH", "2026-12-17"),
        ("ORD-5010", "CUST-101", "SKU-PKG-03", 60, 2880.0, "DELIVERED", "WH-CENTER", "2026-12-02"),
    ]
    cur.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)", orders)

    invoices = [
        ("INV-9001", "ORD-5001", "CUST-101", 2950.0, 619.5, "PENDING", "2027-01-15"),
        ("INV-9002", "ORD-5002", "CUST-102", 3480.0, 730.8, "OVERDUE", "2026-12-01"),
        ("INV-9003", "ORD-5003", "CUST-103", 1920.0, 403.2, "PAID", "2026-12-20"),
        ("INV-9004", "ORD-5004", "CUST-104", 2460.0, 516.6, "PENDING", "2027-01-25"),
        ("INV-9005", "ORD-5005", "CUST-105", 1840.0, 386.4, "OVERDUE", "2026-12-04"),
        ("INV-9006", "ORD-5006", "CUST-106", 3100.0, 651.0, "PAID", "2026-12-12"),
        ("INV-9007", "ORD-5007", "CUST-107", 4140.0, 869.4, "PENDING", "2027-01-10"),
        ("INV-9008", "ORD-5009", "CUST-102", 4960.0, 1041.6, "DISPUTED", "2026-12-28"),
    ]
    cur.executemany("INSERT INTO invoices VALUES (?, ?, ?, ?, ?, ?, ?)", invoices)

    tickets = [
        ("TKT-301", "CUST-102", "ORD-5002", "P1", "OPEN", "Delivery_Delay", 4, "Cold-chain gateway shipment delayed past cold storage cut-off."),
        ("TKT-302", "CUST-105", "ORD-5005", "P2", "OPEN", "Stock_Shortage", 14, "Flow valve DN50 partial backorder needs ETA confirmation."),
        ("TKT-303", "CUST-104", "ORD-5004", "P3", "IN_PROGRESS", "Customs_Docs", 26, "Requested cleanroom ISO batch certificate prior to dispatch."),
        ("TKT-304", "CUST-108", "ORD-5008", "P2", "OPEN", "Backorder", 10, "PLC Modbus cables out of stock in WH-WEST; check transfer."),
        ("TKT-305", "CUST-101", "ORD-5001", "P3", "RESOLVED", "Tracking_Link", 0, "Carrier tracking webhook synced to customer portal."),
        ("TKT-306", "CUST-102", "ORD-5009", "P1", "OPEN", "Billing_Dispute", 6, "Invoice discrepancy raised alongside urgent tote shipment."),
    ]
    cur.executemany("INSERT INTO support_tickets VALUES (?, ?, ?, ?, ?, ?, ?, ?)", tickets)
    conn.commit()
    return conn
