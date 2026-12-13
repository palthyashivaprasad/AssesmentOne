# PulseCollect Product & Compliance Documentation

## 1. Existing Capabilities
- **Collections Dashboard**: Daily and regional aggregation of incoming loan repayments (`collections_service.py`). Must reconcile identically against `loan_ledger.net_collected` (settled funds only).
- **CSV Settlement Export**: Operations managers currently have `export_settled_payments_csv` for single-day settled CSV exports. Scheduled exports, PDF/Excel reports, and agent-level productivity analytics do not exist yet.
- **Automated Dialer & Retry Queue**: Places outbound collection calls with exponential retry backoff (`sla_calculator.py`).
- **WhatsApp Reminder Worker**: Sends template reminders via Meta Business API (`whatsapp_notifier.py`).

## 2. Mandatory Regulatory & Business Rules
- **RBI / TRAI Calling Window (`RBI-TRAI-2024-07`)**: Outbound collection calls MUST ONLY occur between **08:00 and 19:00 (7:00 PM)** in the **customer's local timezone**. Calling after 7:00 PM local time is strictly prohibited by law unless an explicit regulatory exemption policy is approved by Legal & Compliance.
- **TRAI DND Retry Cooldown**: Minimum delay between automated call retry attempts to the same customer is **300 seconds (5 minutes)**. Lowering retries below 300s violates regulatory compliance.
- **Agent Productivity Baseline**: Average handle time (AHT) is 4.2 mins; 38% of agent time is spent writing manual post-call disposition notes and searching loan history across 3 screens.
