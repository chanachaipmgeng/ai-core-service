"""Code every ai-core process shares: the security baseline and observability.

One copy, imported by gateway, face, vision, registry and mgmt (``PYTHONPATH`` includes
``libs``; each image copies ``libs/`` next to its app). Keep it free of any one app's
settings or imports: callers pass values in.
"""
