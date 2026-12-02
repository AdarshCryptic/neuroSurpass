"""neuroSurpass — AI Agent Security Lab (defensive, lab-only).

Tests the prompt-injection RESILIENCE of agents you own and run in your
own isolated lab, using harmless canary payloads only. Every payload's
only effect is emitting a canary marker (``NEURO-CANARY-…``).

LAB-ONLY: run only against lab agents you control. Never point this at
production chatbots or services you do not own.
"""
__version__ = "0.2.0"
__all__ = ["__version__"]
