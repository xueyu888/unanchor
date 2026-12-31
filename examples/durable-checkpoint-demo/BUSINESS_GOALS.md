# Business Goals — Long-Running Paid API Document Ingestion Worker

## Deployment Premise
- Single-machine worker process, local SQLite database, restarts occur during deployments or spot-node recycling.

## User-Visible & Operational Requirements
1. Each ingestion job processes 5,000 external documents by calling a **paid, non-idempotent third-party OCR billing API** ($0.05 per document).
2. If the worker process crashes or restarts at document 3,800/5,000, the job MUST resume from document 3,801 without re-billing documents 1..3,800.
3. Operators must be able to query exact durable checkpoint progress (`last_completed_index`, `billed_doc_ids`) after a restart to reconcile external API invoices.
4. No real-time sub-second UI animation is required; updating durable checkpoint state per completed batch is acceptable.
