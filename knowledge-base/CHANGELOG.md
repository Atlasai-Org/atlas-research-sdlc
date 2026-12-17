# Knowledge base changelog

All changes to documents in `knowledge-base/` are recorded here, newest first.

## KB-ARCH-001 ATLAS-AI architecture

| Version | Date | Change | Approved by |
|---|---|---|---|
| 1.1.0 | 2026-12-17 | Split the event store port into four small ports (run registry, event log, snapshot store, run lock) in the ports table. | Primesh |
| 1.0.1 | 2026-12-17 | Renamed ports to match their modules: SearchEnginePort, TracerPort, RepositoryPort, SecretStorePort (wording only). | Primesh |
| 1.0.0 | 2026-12-16 | First import of the approved design (source doc revision 81), including safety and consistency rules S1-S17. | Primesh |

## Decisions (ADRs)

| Document | Version | Date | Change |
|---|---|---|---|
| ADR-0001, ADR-0002, ADR-0003 | 1.0.0 | 2026-12-16 | Recorded decisions already made in KB-ARCH-001. |
