import os

# Private invoices pass through this process, so Agno's telemetry stays off
# even when someone forgets the environment variable.
os.environ["AGNO_TELEMETRY"] = "false"
