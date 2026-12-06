"""agentbar: coding-agent session state on a BUSY Bar and beside the MacBook notch."""

from importlib import metadata as _metadata

try:
    # Set at build or install time from the git tag (hatch-vcs): 0.2.0 on a tag,
    # 0.2.1.dev3+gabc1234 between tags. An editable install keeps the version it was
    # installed with; source_version() says what the checkout is at now.
    __version__ = _metadata.version("agentbar")
except _metadata.PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0+unknown"
