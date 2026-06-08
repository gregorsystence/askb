---
name: zeitabrechnung-markeranalyse
overview: Analyze the 4 real files in `datastore/vorlagen/Zeitabrechnung` (with local OCR where needed), derive deterministic non-generic classification markers per subtype, and produce an integration-ready specification for Emailimporter recognition, forms, storage, DB rules, and Stage-1 list behavior without changing code or data.
todos:
  - id: scan-4-files
    content: Technically ingest and profile the 4 corpus files with direct-text vs OCR evidence
    status: pending
  - id: run-ocr-where-needed
    content: Execute local OCR for non-extractable scanned files and capture table/header evidence
    status: pending
  - id: derive-subtype-clusters
    content: Cluster into real subtypes from structural markers and document regions
    status: pending
  - id: define-deterministic-markers
    content: Produce hard/supporting/structure/exclusion markers per subtype from corpus evidence
    status: pending
  - id: collision-audit-existing-types
    content: Audit marker collisions against existing document type system and define separation rules
    status: pending
  - id: spec-extraction-storage-db
    content: Draft extraction profiles, storage templates, and DB/rule object proposals (no implementation)
    status: pending
  - id: integration-detailplan-emailimporter
    content: Produce integration detail plan for Emailimporter recognition flow, per-type forms, DB/storage changes, and Stage-1 list adjustments
    status: pending
  - id: output-final-spec-order
    content: Deliver final report in strict 13-step output order requested by user
    status: pending
isProject: false
---

# Dokumentbasierte Markeranalyse Zeitabrechnung (4 Dateien)

## Scope Declaration
- **In scope (analysis/spec only):**
  - Real files in [datastore/vorlagen/Zeitabrechnung](/root/askb/datastore/vorlagen/Zeitabrechnung)
  - Read-only inspection of existing classification/type infrastructure in backend/frontend
  - Local OCR execution for scanned PDFs during analysis
  - Integration detail plan for Emailimporter (no code changes yet)
- **Out of scope (explicitly blocked):**
  - No code changes
  - No DB writes/migrations
  - No persistence/form/prefill/matching refactors in implementation
  - No invoice-flow changes
  - No entity-matching behavior changes
  - No file moving/renaming

## Working Assumptions Locked By User
- Corpus is intentionally the 4 files in `Zeitabrechnung`.
- Goal is subtype-safe classification standard derived from those files only.
- Local OCR should be run where text is not directly extractable.
- SharePoint path is not analyzed now; only profile proposals are produced.

## Execution Plan
1. **Inventory + technical ingest map (Aufgabe 1)**
   - Enumerate all 4 files with:
     - filename, type, size
     - page count/sheet count
     - direct text extractability
     - OCR-needed flag
     - extracted text snapshot
     - table/header detection
     - recurring document regions
   - Keep strict per-file evidence, no guessing.

2. **Variable-vs-marker separation (Aufgabe 2)**
   - Build two explicit sets per file:
     - stable classification markers
     - variable business data (never hard markers)
   - Add rationale per candidate marker (why stable vs variable).

3. **Subtype clustering from real structure (Aufgabe 3)**
   - Cluster into expected family from evidence only:
     - `StundenErfassung` (customer timesheet export / tisoware-like)
     - `StundenzettelStandardA`
     - `StundenzettelStandardB`
     - `Stundenabrechnung` (internal xlsx)
   - For each cluster output:
     - `cluster_key`, proposed doc type, count
     - format profile, headers, recurring markers
     - structure signatures
     - variable fields observed
     - uncertain assignments + reason

4. **Deterministic marker spec per subtype (Aufgabe 4)**
   - For each subtype define:
     - `hard_marker`
     - `supporting_marker`
     - `structure_marker`
     - `filename_marker` (if truly stable)
     - `exclusion_marker`
     - `collision_risk` matrix
   - Ensure markers are non-generic and corpus-backed.

5. **Collision audit against existing types/rules (Aufgabe 5)**
   - Compare against existing project doc types/rules:
     - invoice families, invoice_attachment, order, contract, project, protocol, other
   - For each collision provide:
     - conflicting marker
     - relevance
     - separation strategy
     - hard vs supporting suitability decision

6. **Extraction field contract per subtype (Aufgabe 6)**
   - For each subtype map requested fields into:
     - realistic extractable
     - required vs optional
     - OCR-risk/uncertain fields
   - Keep separation between classification markers and extracted business values.

7. **Storage profile proposals (Aufgabe 7)**
   - Propose only (no writes):
     - `local_path_template`
     - `sharepoint_path_template`
     - `filename_template`
   - Decide and justify grouping strategy:
     - subcontractor-first vs mandant-first
     - project optionality
     - separate internal vs external hours
     - dedicated `StundenErfassung` branch

8. **DB/rule design proposal (Aufgabe 8)**
   - Propose concrete entries for:
     - `document_types`
     - `document_type_markers`
     - `extraction_profiles`
     - `storage_profiles`
   - Include example values tied to discovered subtypes only.

9. **Existing short-code check (requested side-check)**
   - Show whether existing mandant/entity/subunternehmer short codes exist, where defined, and current usage.
   - If absent, provide non-invasive proposal (`mandant_short_code`/`entity_short_code`) without implementation.

10. **Integration Detail Plan (requested extension)**
   - Add a concrete implementation blueprint for later execution:
     - **Emailimporter integration:** entry points and decision order for new subtype markers
     - **Collision-free recognition:** precedence/guard rules against invoice/order/etc.
     - **Classification forms per type:** field sets for `StundenErfassung`, `StundenzettelStandardA`, `StundenzettelStandardB`, `Stundenabrechnung`
     - **DB/storage adaptations:** additive schema/rule additions (no writes now)
     - **Stage-1 list adjustments:** which columns/badges/actions must expose subtype and extraction quality
   - Keep this as a detailed plan section only (no implementation yet).

11. **Deliverable format (Aufgabe 9) – fixed output order**
   - Final report strictly in user-required sequence:
     1) input files
     2) direct-text files
     3) OCR-needed files
     4) clusters/subtypes
     5) subtype markers/collisions/variable exclusions
     6) mapping against existing types
     7) extraction fields
     8) local storage proposal
     9) sharepoint storage proposal
     10) filename convention proposal
     11) DB/rule proposal
     12) open questions
     13) minimal next implementation step

## Stop Condition
- Stop after analysis + specification output.
- No implementation, no schema changes, no data writes.
