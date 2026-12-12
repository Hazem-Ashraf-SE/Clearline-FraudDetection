"""Model-agnostic fraud inference layer (Phase 14).

Adapters wrap individual models behind one contract (`contracts.ModelAdapter`), a registry
verifies every artifact by SHA-256 before loading (`registry.py`, `configs/model-registry.json`),
and `inference.InferenceService` validates inputs and fails closed. This package does not make
payment decisions and is not imported by the serving API or the wallet; it is the integration
point for evaluating and, after approval, promoting models.
"""
