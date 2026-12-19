"""Background upkeep (bin/agent-spec-upkeep.py) is off for the suite: a detached pass would race the
removal of a test's temporary project. tests/test_upkeep.py turns it back on where it is the subject."""
import os

os.environ["AGENT_SPEC_UPKEEP"] = "0"
